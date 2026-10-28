"""Read Kenjoy GAP v2 vector drawings without starting Kenjoy.

Verified against the supplied .gap: gzip, big-endian int32 version, three
Java UTF strings, two zero header bytes, int32 record count. Each record holds
int32 float count, float32 coordinates, int32 command count, byte commands:
0 = move (two floats), 1 = line (two), 2 = cubic Bezier (six).
The zero header variant is supported; other headers/versions are explicit errors.
"""
from __future__ import annotations

import gzip
import io
import math
import struct
import zlib

from .poetry import IMPORTED_SCENE_SCHEMA, MAX_PATHS, MAX_COMMANDS


def gap_scene(data, poem):
    from .image_import import fit_frame

    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as source:
            blob = source.read(32_000_001)
    except (OSError, EOFError, zlib.error) as exc:
        raise ValueError('GAP 压缩数据损坏或文件格式不正确') from exc
    if len(blob) > 32_000_000:
        raise ValueError('GAP 解压数据超过32MB，请先简化画稿')
    offset = 0

    def take(size):
        nonlocal offset
        if size < 0 or offset + size > len(blob):
            raise ValueError('GAP 数据不完整，坐标或命令数组越界')
        result = blob[offset:offset + size]
        offset += size
        return result

    def integer():
        return struct.unpack('>i', take(4))[0]

    def text():
        # Java modified UTF-8 differs for NUL and surrogate pairs.
        raw = take(struct.unpack('>H', take(2))[0]).replace(b'\xc0\x80', b'\x00')
        try:
            value = raw.decode('utf-8', errors='surrogatepass')
            return value.encode('utf-16', errors='surrogatepass').decode('utf-16')
        except UnicodeError:
            raise ValueError('GAP 文件头文字编码无效') from None

    version = integer()
    if version != 2:
        raise ValueError(f'不支持的 GAP 版本 {version}；当前支持奎享 GAP v2 矢量画稿')
    identifier, name, category = text(), text(), text()
    if take(2) != b'\x00\x00':
        raise ValueError('GAP 文件头含尚未支持的数据，请在奎享另存为普通矢量画稿')
    records = integer()
    if not 1 <= records <= MAX_PATHS:
        raise ValueError('GAP 图形数量须为1–600，请先简化画稿')
    paths = []
    command_count = 0
    original_commands = 0
    moves = 0
    curves = 0

    def append(commands, record):
        nonlocal command_count
        if len(commands) < 2:
            return
        if all(c[-2:] == commands[0][-2:] and c[0] == 'L' for c in commands[1:]):
            return
        # Split only at existing endpoints, matching SVG import's per-path cap.
        for index in range(1, len(commands), 199):
            start = commands[0] if index == 1 else ['M', *commands[index - 1][-2:]]
            part = [start, *commands[index:index + 199]]
            paths.append({'label': f'GAP图形{record + 1}/路径{len(paths) + 1}', 'commands': part})
            command_count += len(part)
            if len(paths) > MAX_PATHS or command_count > MAX_COMMANDS:
                raise ValueError('GAP 路径过密（最多600笔、8000命令），请先简化画稿')

    for record in range(records):
        count = integer()
        if count <= 0 or count % 2 or count > MAX_COMMANDS * 6:
            raise ValueError('GAP 坐标数量无效或画稿过密')
        coords = struct.unpack(f'>{count}f', take(count * 4))
        if not all(math.isfinite(v) for v in coords):
            raise ValueError('GAP 坐标包含非有限数值')
        size = integer()
        if not 1 <= size <= MAX_COMMANDS:
            raise ValueError('GAP 命令数量无效或画稿过密')
        flags = take(size)
        if flags[0] != 0 or any(flag not in (0, 1, 2) for flag in flags):
            raise ValueError('GAP 包含不支持的路径命令；当前支持移动、直线、三次贝塞尔曲线')
        if sum(6 if flag == 2 else 2 for flag in flags) != count:
            raise ValueError('GAP 坐标与路径命令数量不匹配')
        original_commands += size
        if original_commands > MAX_COMMANDS:
            raise ValueError('GAP 路径过密，超过8000命令')
        cursor = 0
        commands = []
        for flag in flags:
            width = 6 if flag == 2 else 2
            values = list(coords[cursor:cursor + width])
            cursor += width
            if flag == 0:
                append(commands, record)
                commands = [['M', *values]]
                moves += 1
            else:
                commands.append(['C' if flag == 2 else 'L', *values])
                curves += flag == 2
        append(commands, record)
    if offset != len(blob):
        raise ValueError('GAP 含尚未支持的附加数据，未导入，请先在奎享导出 SVG')
    if not paths:
        raise ValueError('GAP 没有可转换的有效路径')
    scene = {'schema': IMPORTED_SCENE_SCHEMA, 'poem': poem,
             'description': '本地 GAP 矢量路径：保留原始路径顺序、独立起笔和贝塞尔曲线，等比适配纸面；不导入设备参数。',
             'paths': paths}
    x, y, scale = fit_frame(scene, [25, 25, 975, 575])
    for path in paths:
        for command in path['commands']:
            for i in range(1, len(command), 2):
                command[i] = round(x + command[i] * scale, 6)
                command[i + 1] = round(y + command[i + 1] * scale, 6)
    return scene, {'algorithm': 'kenjoy-gap-v2/1', 'gap_version': version,
                   'drawing_id': identifier, 'drawing_name': name, 'category': category,
                   'original_records': records, 'original_commands': original_commands,
                   'original_subpaths': moves, 'cubic_curves': curves,
                   'path_order_preserved': True, 'joined_gaps': 0}
