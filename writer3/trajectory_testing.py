"""Exercise the real Tk workspace against a temporary HTTP material server."""
import copy
import json
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch


def self_test(report_path, resources):
    import tkinter as tk
    from .material_server import MaterialHandler, make_server
    from .manual_layout_testing import capture_window
    from .poetry_app import PoetryWorkbench
    from .poetry import save_bundle
    from .trajectory import empty_scene, loads

    target = Path(report_path).resolve(); target.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk(); errors = []; checks = []; app = None; server = None
    root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
    def no_serial(**kwargs):
        raise AssertionError('Unexpected hardware access')
    def pump(predicate=lambda: True):
        deadline = time.monotonic()+30
        while time.monotonic()<deadline:
            root.update()
            assert not errors, errors
            if predicate():
                return
            time.sleep(.005)
        raise AssertionError('Trajectory workspace timeout')
    with tempfile.TemporaryDirectory(dir=target.parent, prefix='trajectory_') as folder, \
            patch('writer3.codex_provider.list_models', return_value={'models': []}), \
            patch.object(MaterialHandler, 'log_message'):
        folder = Path(folder)
        try:
            server = make_server('127.0.0.1', 0, folder/'materials.sqlite3', 'ui-test-token')
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            app = PoetryWorkbench(root, resources/'writer_data/artwork.json', folder/'records',
                                   resources/'data/graphics.txt', serial_factory=no_serial)
            app.last_poll = time.monotonic()+3600; root.geometry('1280x800'); pump()
            installed = copy.deepcopy(app.work)
            app.trajectory_button.invoke(); pump(); workspace = app.trajectory_workspace
            assert workspace.line_model.scene == empty_scene()
            checks.append('the creation workspace opens a separate trajectory editor without changing the current work')
            paths = []
            for name, commands in (('飞鸟', 'M100 200 C200 80 300 80 400 200'),
                                    ('山岸', 'M100 250 L300 80 L500 250')):
                path = folder/(name+'.svg')
                path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg"><path d="{commands}" fill="none" stroke="black"/></svg>', 'utf-8')
                paths.append(path)
            workspace.import_files(paths); pump(lambda: not workspace.working)
            assert len(workspace.line_model.scene['paths']) == 2, workspace.status.get()
            assert workspace.canvas.winfo_ismapped() and workspace.canvas.winfo_width() >= 100
            assert len(workspace.canvas.find_all()) >= 3
            before = copy.deepcopy(workspace.line_model.scene)
            bad = folder/'broken.json'; bad.write_text('{', 'utf-8')
            workspace.import_files([paths[0], bad]); pump(lambda: not workspace.working)
            assert workspace.line_model.scene == before
            checks.append('multiple files import together; an invalid file leaves the entire combination unchanged')
            workspace.path_list.selection_clear(0, 'end'); workspace.path_list.selection_set(1)
            workspace.path_list.event_generate('<<ListboxSelect>>'); pump()
            assert workspace.line_model.selection == {1}
            next(button for button in workspace.actions if button.cget('text') == '缩小').invoke(); pump()
            assert workspace.line_model.scene != before
            assert workspace.line_model.scene['paths'][0] == before['paths'][0]
            model = workspace.line_model
            point = model.scene['paths'][1]['commands'][0][-2:]
            scale, x, y = workspace.mapping
            a, b = round(x+point[0]*scale), round(y+point[1]*scale)
            workspace.line_mode.set('编辑节点'); workspace._line_mode_changed(); pump()
            workspace.canvas.event_generate('<ButtonPress-1>', x=a, y=b); pump()
            workspace.canvas.event_generate('<B1-Motion>', x=a+10, y=b+8, state=256); pump()
            workspace.canvas.event_generate('<ButtonRelease-1>', x=a+10, y=b+8); pump()
            assert model.scene['paths'][1]['commands'][0][-2:] != point
            workspace.line_mode.set('选择 / 移动'); workspace._line_mode_changed()
            model.selection = {0, 1}; workspace.draw(); pump()
            capture_window(workspace.window, target.parent/'素材与轨迹组合.png')
            next(button for button in workspace.actions if button.cget('text') == '按笔序拼接').invoke(); pump()
            assert len(model.scene['paths']) == 1
            joined = copy.deepcopy(model.scene)
            workspace.line_undo_button.invoke(); pump(); assert len(model.scene['paths']) == 2
            workspace.line_redo_button.invoke(); pump(); assert model.scene == joined
            checks.append('real widgets select, scale, edit a node, join ordered paths, undo and redo')
            json_path = folder/'组合.trajectory.json'; svg_path = folder/'组合.svg'
            workspace.save_json(json_path); workspace.save_svg(svg_path)
            assert loads(json_path.read_bytes()) == joined and svg_path.is_file()
            checks.append('edited geometry saves as reusable JSON and SVG without altering the installed work')
            workspace.url.set(f'http://127.0.0.1:{server.server_port}'); workspace.token.set('ui-test-token')
            for key, value in {'name': '山岸飞鸟', 'category': '山水', 'tags': '秋景，飞鸟', 'description': '落霞与孤鹜齐飞'}.items():
                workspace.fields[key].set(value)
            workspace.upload_material(); pump(lambda: not workspace.working)
            workspace.query.set('孤鹜'); workspace.category_filter.set('山水')
            workspace.search_library(); pump(lambda: not workspace.working)
            assert len(workspace.library_items) == 1, workspace.status.get()
            workspace._line_commit(lambda: model.commit(empty_scene()))
            workspace.material_list.selection_set(0); workspace.material_list.event_generate('<<ListboxSelect>>'); pump()
            workspace.add_material(); pump(lambda: not workspace.working)
            assert model.scene['paths'] == joined['paths']
            checks.append('desktop uploads, searches by theme/category and reuses the saved server trajectory')
            assert app.work == installed
            workspace.keep_text.set(False); workspace.stage(); pump()
            assert app.work == installed and app.candidate['scene']['paths'] == joined['paths']
            app.adopt_candidate(); pump()
            assert app.work['drawing_only'] and len(app.paths()) == 1
            save_bundle(app.work, target.parent/'轨迹组合导出')
            exported = json.loads((target.parent/'轨迹组合导出/artwork.json').read_text('utf-8'))
            assert exported['scene']['paths'] == joined['paths'] and exported['strokes'] == app.work['strokes']
            app.poem_input.delete('1.0', 'end'); app.poem_input.insert('1.0', '春江')
            workspace.keep_text.set(True); workspace.stage(); pump()
            assert app.candidate['scene']['poem'] == '春江' and app.work['drawing_only']
            workspace.close(); pump()
            capture_window(root, target.parent/'组合轨迹纸面候选.png')
            checks.append('combination stages a separate pure-art or lettering candidate; adoption and export use the edited paths')
        finally:
            if app:
                app.close(); pump(lambda: app.control.closed)
            else:
                root.destroy()
            if server:
                server.shutdown(); server.server_close(); thread.join()
    result = {'ok': True, 'checks': checks, 'hardware_executed': False, 'external_network_used': False,
              'paper_output_verified': False}
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)
