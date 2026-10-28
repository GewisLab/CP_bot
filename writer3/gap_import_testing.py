"""Run the GAP file through the real dialog, worker, adoption and exports."""
import copy
import json
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def self_test(report_path, resources):
    import tkinter as tk
    from .poetry_app import PoetryWorkbench
    from .manual_layout_testing import capture_window
    from .poetry import save_bundle

    target = Path(report_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    errors, checks = [], []
    root = tk.Tk()
    root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
    app = None

    def no_serial(**kwargs):
        raise AssertionError('Unexpected hardware access')

    def pump(predicate=lambda: True):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            root.update()
            assert not errors, errors
            if predicate():
                return
            time.sleep(.01)
        raise AssertionError('GAP import UI timeout: ' + app.ai_status.get())

    with tempfile.TemporaryDirectory(dir=target.parent, prefix='gap_records_') as folder, \
            patch('writer3.codex_provider.list_models', return_value={'models': []}):
        try:
            sample = resources / 'examples/poetry/GAP导入样例.gap'
            app = PoetryWorkbench(root, resources / 'writer_data/artwork.json', Path(folder),
                                 resources / 'data/graphics.txt', serial_factory=no_serial)
            app.last_poll = time.monotonic() + 3600
            root.geometry('1280x800')
            pump()
            initial = copy.deepcopy(app.work)
            assert 'GAP' in app.import_image_button.cget('text')
            app.poem_input.delete('1.0', 'end')
            with patch('writer3.image_import_ui.filedialog.askopenfilename', return_value=str(sample)) as dialog:
                app.import_image_button.invoke()
                pump()
                assert any('*.gap' in types for _, types in dialog.call_args.kwargs['filetypes'])
            capture_window(app.image_import_window, target.parent / 'GAP导入选项.png')
            app.image_import_start_button.invoke()
            pump(lambda: not app.generating)
            assert app.candidate, app.ai_status.get()
            assert app.work == initial
            report = app.candidate['report']
            assert report['source_format'] == 'gap'
            assert report['conversion']['original_records'] == 45
            assert report['conversion']['original_subpaths'] == 62
            assert report['conversion']['cubic_curves'] == 1207
            assert report['quality']['adoptable']
            checks.append('GAP file picker and vector dialog create an isolated adoptable candidate with all curves')
            expected = copy.deepcopy(app.candidate_work())
            capture_window(root, target.parent / 'GAP候选预览.png')
            app.reconvert_candidate()
            pump()
            assert app.image_import_window.winfo_exists()
            app.image_import_start_button.invoke()
            pump(lambda: not app.generating)
            assert app.candidate_work()['strokes'] == expected['strokes']
            checks.append('retained GAP source reopens and converts to identical trajectories')
            app.adopt_candidate()
            pump()
            assert app.candidate is None and app.work['strokes'] == expected['strokes']
            assert not app.work['glyphs'] and app.work['drawing_only']
            assert app.paths() == [s['points'] for s in expected['strokes']]
            original = Path(app.work['generation']['assets']['original_gap'])
            assert original.read_bytes() == sample.read_bytes()
            checks.append('explicit adoption preserves every paper path and original GAP bytes')
            export = target.parent / 'GAP样例导出'
            save_bundle(app.work, export)
            assert (export / '导入原图.gap').read_bytes() == sample.read_bytes()
            assert json.loads((export / 'artwork.json').read_text('utf-8'))['strokes'] == expected['strokes']
            assert (export / '作品预览.png').is_file()
            capture_window(root, target.parent / 'GAP采用后预览.png')
            checks.append('export saves original GAP, editable artwork and SVG/PNG previews')
            installed = copy.deepcopy(app.work)
            bad = Path(folder) / '损坏.gap'
            bad.write_bytes(sample.read_bytes()[:-5])
            app.start_image_import(bad, '')
            pump(lambda: not app.generating)
            assert app.work == installed and app.candidate is None
            assert '损坏' in app.ai_status.get()
            checks.append('damaged GAP fails without changing the adopted work')
        finally:
            if app:
                app.close()
                pump(lambda: app.control.closed)
            else:
                root.destroy()
    result = {'ok': True, 'frozen': bool(getattr(sys, 'frozen', False)), 'checks': checks,
              'hardware_executed': False, 'network_used': False, 'paper_output_verified': False}
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False), flush=True)
