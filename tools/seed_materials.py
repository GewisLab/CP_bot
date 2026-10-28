"""Upload the six original example line drawings; existing names are retained."""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from writer3.material_client import MaterialClient

EXAMPLES = (
    ('远山', '山水', ['山', '远山', '山水', '秋景']),
    ('水纹', '山水', ['水', '江水', '湖水', '秋景']),
    ('飞鸟', '鸟兽', ['鸟', '飞鸟', '孤鹜', '秋景']),
    ('圆月', '天象', ['月', '明月', '圆月', '夜景']),
    ('荷叶', '花木', ['荷', '荷叶', '荷塘', '夏景']),
    ('柳枝', '花木', ['柳', '柳枝', '垂柳', '春景']),
)


def main():
    parser = argparse.ArgumentParser(description='导入诗词意象示例素材')
    parser.add_argument('--url', default=os.environ.get('CP_BOT_LIBRARY_URL', 'http://127.0.0.1:8765'))
    args = parser.parse_args()
    client = MaterialClient(args.url, os.environ.get('CP_BOT_LIBRARY_TOKEN', ''))
    for name, category, tags in EXAMPLES:
        existing = client.search(name, category)['items']
        if any(item['name'] == name for item in existing):
            print('保留已有素材：' + name)
            continue
        source = ROOT/'examples/materials'/(name+'.svg')
        client.upload({'name': name, 'category': category, 'tags': tags,
                       'description': 'CP_bot 原创简笔线描示例；可在轨迹工作台移动、缩放和组合。'}, source.name, source.read_bytes())
        print('已导入：' + name)


if __name__ == '__main__':
    main()
