import base64
import copy
import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw

from writer3.line_editor import LineEditor, display_points
from writer3.material_client import MaterialClient
from writer3.material_library import MaterialLibrary
from writer3.material_server import MaterialHandler, make_server
from writer3.poetry import compose, paths_for, poetry_setup, save_bundle
from writer3.trajectory import document, dumps, empty_scene, loads, load_source, save, svg_bytes

ROOT = Path(__file__).resolve().parents[1]


def drawing():
    value = empty_scene()
    value['paths'] = [
        {'label': '江岸', 'commands': [['M', 50, 300], ['C', 100, 100, 300, 100, 350, 300]]},
        {'label': '飞鸟', 'commands': [['M', 500, 300], ['L', 600, 220], ['L', 700, 300]]}]
    return value


def raster():
    image = Image.new('RGB', (256, 192), 'white')
    draw = ImageDraw.Draw(image)
    draw.line((25, 120, 100, 50, 180, 120), fill='black', width=4)
    data = io.BytesIO(); image.save(data, 'PNG')
    return data.getvalue()


class TrajectoryTests(unittest.TestCase):
    def test_json_save_reload_retains_commands_and_pen_lifts(self):
        original = drawing()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / '意象.trajectory.json'
            save(original, target)
            restored = loads(target.read_bytes())
            self.assertEqual(restored, original)
            model = LineEditor(restored); model.selection = {1}; model.reverse()
            self.assertEqual(loads(target.read_bytes()), original)
            self.assertFalse(list(Path(folder).glob('*.tmp')))

    def test_svg_keeps_cubic_geometry_and_escapes_text(self):
        scene = drawing(); scene['description'] = '<script>&"'
        scene['paths'][0]['label'] = '<>&'
        svg = svg_bytes(scene)
        self.assertIn(b'C 100 100 300 100 350 300', svg)
        self.assertNotIn(b'<script>', svg)
        restored = load_source(svg, 'source.svg')
        self.assertEqual(len(restored['paths']), 2)
        self.assertEqual(restored['paths'][0]['commands'][1][0], 'C')

    def test_bad_or_empty_interchange_is_rejected(self):
        values = [b'{', b'[]', b'null', json.dumps({'schema': 'unknown'}).encode(),
                  json.dumps({'schema': 'poetry-trajectory/1', 'scene': drawing(), 'extra': True}).encode()]
        for value in values:
            with self.subTest(value=value), self.assertRaises(ValueError):
                loads(value)
        with self.assertRaises(ValueError):
            dumps(empty_scene())
        with self.assertRaises(ValueError):
            load_source(b'', 'empty.png')
        with self.assertRaises(ValueError):
            load_source(b'abc', 'source.exe')

    def test_raster_converts_to_reusable_ordered_trajectories(self):
        scene = load_source(raster(), '飞鸟.png', resolution=512, smoothing=0)
        self.assertTrue(scene['paths'])
        self.assertEqual(loads(dumps(scene)), scene)
        self.assertTrue(all(p['commands'][0][0] == 'M' for p in scene['paths']))

    def test_curves_are_hit_and_box_selected_where_they_are_drawn(self):
        model = LineEditor(drawing())
        self.assertEqual(model.hit([200, 150], 1), 0)
        self.assertEqual(model.select_box([180, 140, 220, 160]), {0})
        self.assertGreater(len(display_points(model.scene['paths'][0])), 3)

    def test_moving_curves_preserves_control_points_and_node_structure(self):
        model = LineEditor(drawing())
        moved = model.translated(model.scene, {0}, 100, -200)
        self.assertEqual(moved['paths'][0]['commands'][1], ['C', 200, 0, 400, 0, 450, 200])
        node = model.moved_node(model.scene, (0, 1), [360, 310])
        self.assertEqual(node['paths'][0]['commands'][1], ['C', 100, 100, 300, 100, 360, 310])

    def test_reverse_cubic_twice_recovers_original(self):
        model = LineEditor(drawing()); model.selection = {0, 1}
        model.reverse()
        self.assertEqual(model.scene['paths'][0]['commands'][1], ['C', 300, 100, 100, 100, 50, 300])
        model.reverse(); self.assertEqual(model.scene, drawing())

    def test_multiple_imports_are_atomic_and_undoable(self):
        model = LineEditor(empty_scene())
        broken = drawing(); broken['paths'][0]['commands'][0][1] = -1
        with self.assertRaises(ValueError):
            model.append([drawing(), broken])
        self.assertEqual(model.scene, empty_scene()); self.assertFalse(model.undo_stack)
        model.append([drawing(), drawing()])
        self.assertEqual(len(model.scene['paths']), 4); self.assertEqual(model.selection, {0, 1, 2, 3})
        model.undo(); self.assertEqual(model.scene, empty_scene())
        model.redo(); self.assertEqual(len(model.scene['paths']), 4)

    def test_scale_rotate_and_failed_boundary_transform_are_atomic(self):
        model = LineEditor(drawing()); model.selection = {0, 1}
        model.transform(.5, 90)
        self.assertNotEqual(model.scene, drawing())
        before = copy.deepcopy(model.scene)
        with self.assertRaises(ValueError):
            model.transform(100)
        self.assertEqual(model.scene, before)
        model.undo(); self.assertEqual(model.scene, drawing())

    def test_reorder_and_join_preserve_explicit_order_and_connect_gap(self):
        model = LineEditor(drawing()); model.selection = {1}; model.reorder(-1)
        self.assertEqual(model.selection, {0})
        self.assertEqual(model.scene['paths'][0]['label'], '飞鸟')
        self.assertEqual(model.selected_scene()['paths'], [model.scene['paths'][0]])
        model.selection = {0, 1}; model.join()
        self.assertEqual(len(model.scene['paths']), 1)
        self.assertIn(['L', 50, 300], model.scene['paths'][0]['commands'])
        self.assertEqual(model.scene['paths'][0]['commands'][-1][0], 'C')
        model.undo(); self.assertEqual(len(model.scene['paths']), 2)

    def test_join_long_paths_keeps_every_command_and_can_be_reloaded(self):
        scene = drawing()
        scene['paths'] = [{'label': str(i), 'commands': [['M', i, 10]] +
                          [['L', j+i, j+10] for j in range(1, 120)]} for i in (0, 1)]
        model = LineEditor(scene); model.selection = {0, 1}
        model.join()
        self.assertEqual(len(model.scene['paths']), 1)
        self.assertEqual(len(model.scene['paths'][0]['commands']), 240)
        self.assertEqual(model.scene['paths'][0]['commands'][-1], ['L', 120, 129])
        self.assertEqual(loads(dumps(model.scene)), model.scene)
        model.undo(); self.assertEqual(model.scene, scene)

    def test_reloaded_combination_is_used_by_paper_export(self):
        model = LineEditor(drawing()); model.selection = {0, 1}; model.join()
        restored = loads(dumps(model.scene)); setup = poetry_setup()
        work = compose('', restored, setup, ROOT/'data/graphics.txt')
        self.assertEqual(len(paths_for(work, setup, ROOT/'data/graphics.txt')), 1)
        with tempfile.TemporaryDirectory() as folder:
            save_bundle(work, folder)
            exported = json.loads((Path(folder)/'artwork.json').read_text('utf-8'))
            self.assertEqual(exported['scene']['paths'], model.scene['paths'])
            self.assertEqual(exported['strokes'], work['strokes'])

    def test_long_import_retains_total_budget_and_ai_per_path_limit(self):
        scene = empty_scene()
        scene['paths'] = [{'label': 'long', 'commands': [['M', 0, 0]] +
                           [['L', i % 2, 10] for i in range(1, 8000)]}]
        model = LineEditor(scene)
        with self.assertRaisesRegex(ValueError, '8000'):
            model.append([drawing()])
        self.assertEqual(model.scene, scene)
        ai = copy.deepcopy(scene); ai['schema'] = 'poetry-scene/1'; ai['paths'] *= 3
        with self.assertRaisesRegex(ValueError, '200'):
            LineEditor(ai)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.database = Path(self.temp.name)/'library.sqlite3'
        self.library = MaterialLibrary(self.database)
        self.fields = {'name': '江岸飞鸟', 'category': '山水', 'tags': ['飞鸟', '秋景'], 'description': '落霞与孤鹜齐飞'}

    def tearDown(self):
        self.temp.cleanup()

    def create(self, **kwargs):
        return self.library.create({**self.fields, **kwargs}, '组合.trajectory.json', dumps(drawing()))

    def test_persistent_classified_search_and_retrieval(self):
        item = self.create()
        library = MaterialLibrary(self.database)
        result = library.search('秋景 孤鹜', '山水')
        self.assertEqual([r['id'] for r in result['items']], [item['id']])
        self.assertEqual(result['categories'], ['山水'])
        self.assertEqual(library.search('秋景', '花鸟')['total'], 0)
        self.assertEqual(library.get(item['id'])['trajectory'], document(drawing()))
        self.assertEqual(library.source(item['id']), ('组合.trajectory.json', dumps(drawing())))

    def test_metadata_updates_and_deletion(self):
        item = self.create()
        updated = self.library.update(item['id'], {'category': '花鸟', 'tags': ['秋景', '秋景']})
        self.assertEqual(updated['tags'], ['秋景']); self.assertEqual(updated['name'], item['name'])
        self.assertEqual(self.library.search(category='山水')['total'], 0)
        self.assertEqual(self.library.search(category='花鸟')['total'], 1)
        self.library.delete(item['id']); self.assertEqual(self.library.search()['total'], 0)
        with self.assertRaises(KeyError):
            self.library.get(item['id'])

    def test_failed_upload_or_metadata_does_not_leave_partial_rows(self):
        for fields, data in (({'name': ''}, dumps(drawing())), ({'tags': 'bad'}, dumps(drawing())), ({}, b'broken')):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.library.create({**self.fields, **fields}, 'x.json', data)
        self.assertEqual(self.library.search()['total'], 0)

    def test_search_is_literal_and_upload_filename_cannot_choose_disk_path(self):
        item = self.library.create({**self.fields, 'name': '100% 山水'}, '../../elsewhere.json', dumps(drawing()))
        self.assertEqual(item['source_name'], 'elsewhere.json')
        self.assertEqual(self.library.search('%')['total'], 1)
        self.assertEqual(self.library.search("' OR 1=1 --")['total'], 0)
        self.assertEqual(list(Path(self.temp.name).iterdir()), [self.database])


class MaterialHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.server = make_server('127.0.0.1', 0, Path(self.temp.name)/'materials.sqlite3', 'test-token')
        self.quiet = patch.object(MaterialHandler, 'log_message'); self.quiet.start()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.client = MaterialClient(self.base, 'test-token')

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()
        self.quiet.stop(); self.temp.cleanup()

    def test_real_http_image_upload_search_call_and_management(self):
        source = raster()
        item = self.client.upload({'name': '飞鸟', 'category': '花鸟', 'tags': ['秋景']}, 'bird.png', source)
        result = self.client.search('秋景', '花鸟'); self.assertEqual(result['total'], 1)
        fetched = self.client.get(item['id'])
        model = LineEditor(empty_scene()); model.append([loads(json.dumps(fetched['trajectory']))])
        self.assertTrue(model.scene['paths'])
        self.client.update(item['id'], {'description': '用于诗词意象组合'})
        self.assertEqual(self.client.search('诗词')['total'], 1)
        request = Request(self.base+'/api/materials/'+item['id']+'/source', headers={'Authorization': 'Bearer test-token'})
        with urlopen(request) as response:
            self.assertEqual(response.read(), source)
        request = Request(self.base+'/api/materials/'+item['id']+'/preview.svg', headers={'Authorization': 'Bearer test-token'})
        with urlopen(request) as response:
            self.assertIn(b'<svg', response.read())
        self.client.delete(item['id']); self.assertEqual(self.client.search()['total'], 0)

    def test_authentication_covers_search_details_and_downloads(self):
        for path in ('/api/materials', '/api/materials/id', '/api/materials/id/source', '/api/materials/id/preview.svg'):
            with self.subTest(path=path), self.assertRaises(HTTPError) as raised:
                urlopen(self.base+path)
            self.assertEqual(raised.exception.code, 401)
            raised.exception.close()
        with self.assertRaisesRegex(ValueError, '令牌'):
            MaterialClient(self.base, 'wrong').search()
        with urlopen(self.base+'/') as response:
            page = response.read().decode()
            self.assertIn('诗词意象素材库', page)
            self.assertIn('data-token-required="true"', page)

    def test_public_mode_allows_upload_and_retrieval_without_a_token(self):
        self.server.library_token = ''
        public = MaterialClient(self.base)
        item = public.upload({'name': '公共飞鸟', 'category': '鸟兽'}, 'bird.png', raster())
        self.assertEqual(public.search('公共飞鸟')['total'], 1)
        self.assertTrue(public.get(item['id'])['trajectory']['scene']['paths'])
        with urlopen(self.base+'/') as response:
            page = response.read().decode()
            self.assertIn('data-token-required="false"', page)
            self.assertNotIn('__TOKEN_REQUIRED__', page)
        public.delete(item['id'])
        self.assertEqual(public.search()['total'], 0)

    def test_malformed_uploads_and_missing_ids_return_actionable_errors(self):
        headers = {'Authorization': 'Bearer test-token', 'Content-Type': 'application/json'}
        for body in (b'[]', b'{', b'{"filename":"x.json","data_base64":"!"}'):
            with self.subTest(body=body), self.assertRaises(HTTPError) as raised:
                urlopen(Request(self.base+'/api/materials', data=body, headers=headers))
            self.assertEqual(raised.exception.code, 400)
            raised.exception.close()
        with self.assertRaisesRegex(ValueError, '不存在'):
            self.client.get('missing')
        self.assertEqual(self.client.search()['total'], 0)

    def test_public_binding_requires_token_and_proxy_prefix_is_supported(self):
        with self.assertRaisesRegex(ValueError, 'TOKEN'):
            make_server('0.0.0.0', 0, Path(self.temp.name)/'public.sqlite3')
        self.assertEqual(MaterialClient('https://example.com/imagery/').base_url, 'https://example.com/imagery')
        for value in ('file:///tmp/db', 'https://user:password@example.com', 'https://example.com?token=x'):
            with self.assertRaises(ValueError):
                MaterialClient(value)


if __name__ == '__main__':
    unittest.main()
