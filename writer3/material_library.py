"""Transactional SQLite storage for reusable poetry imagery and its sources."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .trajectory import document, load_source


def metadata(value):
    result = {}
    for key, default, limit in (('name', '', 120), ('category', '未分类', 80), ('description', '', 1200)):
        text = value.get(key, default)
        if not isinstance(text, str) or len(text.strip()) > limit:
            raise ValueError(f'{key} 须为不超过{limit}字的文本')
        result[key] = text.strip()
    if not result['name'] or not result['category']:
        raise ValueError('素材名称和分类不能为空')
    tags = value.get('tags', [])
    if not isinstance(tags, list) or len(tags) > 30 or any(
            not isinstance(tag, str) or not 1 <= len(tag.strip()) <= 40 for tag in tags):
        raise ValueError('标签须为最多30项、每项1–40字的文本数组')
    result['tags'] = list(dict.fromkeys(tag.strip() for tag in tags))
    return result


class MaterialLibrary:
    def __init__(self, database):
        self.database = Path(database)
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection, connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS materials (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                tags TEXT NOT NULL, description TEXT NOT NULL, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, source_name TEXT NOT NULL, source BLOB NOT NULL,
                trajectory TEXT NOT NULL, path_count INTEGER NOT NULL)''')
            connection.execute('CREATE INDEX IF NOT EXISTS materials_category ON materials(category)')

    def connect(self):
        connection = sqlite3.connect(self.database, timeout=15)
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def summary(row):
        result = {key: row[key] for key in ('id', 'name', 'category', 'description', 'created_at',
                                           'updated_at', 'source_name', 'path_count')}
        result['tags'] = json.loads(row['tags'])
        return result

    def create(self, fields, filename, data, options=None):
        fields = metadata(fields)
        if not isinstance(filename, str) or not 1 <= len(filename) <= 240:
            raise ValueError('素材文件名无效')
        # Only a display name is retained; uploads never supply a filesystem path.
        filename = filename.replace('\\', '/').split('/')[-1]
        if not isinstance(options or {}, dict):
            raise ValueError('转换参数须为对象')
        scene = load_source(data, filename, **(options or {}))
        now = datetime.now(timezone.utc).isoformat(timespec='microseconds')
        identifier = uuid.uuid4().hex
        with closing(self.connect()) as connection, connection:
            connection.execute('INSERT INTO materials VALUES (?,?,?,?,?,?,?,?,?,?,?)', (
                identifier, fields['name'], fields['category'], json.dumps(fields['tags'], ensure_ascii=False),
                fields['description'], now, now, filename, data,
                json.dumps(document(scene), ensure_ascii=False), len(scene['paths'])))
        return self.get(identifier)

    def search(self, query='', category=''):
        if not isinstance(query, str) or not isinstance(category, str) or len(query) > 500 or len(category) > 80:
            raise ValueError('检索条件过长或格式错误')
        conditions, arguments = [], []
        if category:
            conditions.append('category = ?')
            arguments.append(category)
        for term in query.split():
            conditions.append("instr(lower(name || ' ' || category || ' ' || tags || ' ' || description), lower(?)) > 0")
            arguments.append(term)
        where = ' WHERE ' + ' AND '.join(conditions) if conditions else ''
        with closing(self.connect()) as connection:
            total = connection.execute('SELECT count(*) FROM materials' + where, arguments).fetchone()[0]
            rows = connection.execute('SELECT id,name,category,tags,description,created_at,updated_at,source_name,path_count FROM materials' + where +
                                      ' ORDER BY updated_at DESC, id LIMIT 200', arguments).fetchall()
            categories = [row[0] for row in connection.execute('SELECT DISTINCT category FROM materials ORDER BY category')]
        return {'items': [self.summary(row) for row in rows], 'total': total, 'categories': categories}

    def get(self, identifier):
        with closing(self.connect()) as connection:
            row = connection.execute('''SELECT id,name,category,tags,description,created_at,updated_at,source_name,
                                       path_count,trajectory FROM materials WHERE id = ?''', (identifier,)).fetchone()
        if row is None:
            raise KeyError('素材不存在')
        result = self.summary(row)
        result['trajectory'] = json.loads(row['trajectory'])
        return result

    def source(self, identifier):
        with closing(self.connect()) as connection:
            row = connection.execute('SELECT source_name, source FROM materials WHERE id = ?', (identifier,)).fetchone()
        if row is None:
            raise KeyError('素材不存在')
        return row['source_name'], row['source']

    def update(self, identifier, fields):
        current = self.get(identifier)
        fields = metadata({**current, **fields})
        with closing(self.connect()) as connection, connection:
            cursor = connection.execute('''UPDATE materials SET name=?,category=?,tags=?,description=?,updated_at=?
                                           WHERE id=?''', (fields['name'], fields['category'],
                json.dumps(fields['tags'], ensure_ascii=False), fields['description'],
                datetime.now(timezone.utc).isoformat(timespec='microseconds'), identifier))
            if not cursor.rowcount:
                raise KeyError('素材不存在')
        return self.get(identifier)

    def delete(self, identifier):
        with closing(self.connect()) as connection, connection:
            if not connection.execute('DELETE FROM materials WHERE id=?', (identifier,)).rowcount:
                raise KeyError('素材不存在')
