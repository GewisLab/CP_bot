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
    from writer3.material_server import MaterialHandler, make_server
    from writer3.manual_layout_testing import capture_window
    from writer3.poetry_app import PoetryWorkbench
    from writer3.poetry import save_bundle
    from writer3.trajectory import empty_scene, loads

    target = Path(report_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    errors = []
    checks = []
    app = None
    server = None
    root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))

    def no_serial(**kwargs):
        raise AssertionError("Unexpected hardware access")

    def pump(predicate=lambda: True):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            root.update()
            assert not errors, errors
            if predicate():
                return
            time.sleep(0.005)
        raise AssertionError("Trajectory workspace timeout")

    with (
        tempfile.TemporaryDirectory(dir=target.parent, prefix="trajectory_") as folder,
        patch("writer3.codex_provider.list_models", return_value={"models": []}),
        patch.object(MaterialHandler, "log_message"),
    ):
        folder = Path(folder)
        try:
            server = make_server("127.0.0.1", 0, folder / "materials.sqlite3", "")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            app = PoetryWorkbench(
                root,
                resources / "writer_data/artwork.json",
                folder / "records",
                resources / "data/graphics.txt",
                serial_factory=no_serial,
            )
            app.last_poll = time.monotonic() + 3600
            root.geometry("1280x800")
            pump()
            installed = copy.deepcopy(app.work)
            app.trajectory_button.invoke()
            pump()
            workspace = app.trajectory_workspace
            assert workspace.line_model.scene["paper_mm"] == [280.0, 500.0]
            workspace.select_all()
            workspace.delete_lines()
            assert not workspace.line_model.scene["paths"]
            checks.append(
                "the creation workspace opens a separate trajectory editor without changing the current work"
            )
            from writer3.material_settings import DEFAULT_LIBRARY_URL, library_url, settings_path
            from writer3.trajectory import dumps
            from PIL import Image, ImageDraw

            assert library_url(app) == DEFAULT_LIBRARY_URL
            assert (
                not hasattr(workspace, "url")
                and not hasattr(workspace, "token")
                and not hasattr(workspace, "fields")
            )
            assert not hasattr(workspace, "keep_text") and not hasattr(workspace, "upload_material")
            app.open_settings("model")
            pump()

            def descendants(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from descendants(child)

            service = next(
                w
                for w in descendants(app.settings_window)
                if w.winfo_class() == "TLabelframe" and w.cget("text") == "意象素材库服务"
            )
            entry = next(w for w in service.winfo_children() if w.winfo_class() == "TEntry")
            entry.delete(0, "end")
            entry.insert(0, f"http://127.0.0.1:{server.server_port}")
            next(w for w in service.winfo_children() if w.winfo_class() == "TButton").invoke()
            pump()
            assert settings_path(app).is_file()
            assert workspace.client().base_url.endswith(str(server.server_port))
            app.close_settings()
            checks.append(
                "default public endpoint; persisted service settings; no token, desktop upload or keep-text controls"
            )
            paths = []
            for name, commands in (
                ("飞鸟", "M100 200 C200 80 300 80 400 200"),
                ("山岸", "M100 250 L300 80 L500 250"),
            ):
                path = folder / (name + ".svg")
                path.write_text(
                    f'<svg xmlns="http://www.w3.org/2000/svg"><path d="{commands}" fill="none" stroke="black"/></svg>',
                    "utf-8",
                )
                paths.append(path)
            workspace.import_files(paths)
            pump(lambda: not workspace.working)
            assert len(workspace.line_model.scene["paths"]) == 2, workspace.status.get()
            workspace.group_choice.set("飞鸟")
            workspace.group_box.event_generate("<<ComboboxSelected>>")
            pump()
            assert workspace.line_model.selection == {0}
            unselected = copy.deepcopy(workspace.line_model.scene["paths"][1])
            workspace.angle.set("12.5")
            next(b for b in workspace.actions if b.cget("text") == "应用旋转").invoke()
            pump()
            scene = copy.deepcopy(workspace.line_model.scene)
            assert scene["paths"][1] == unselected
            point_before = workspace._point(type("Point", (), {"x": 200, "y": 180})())
            workspace.canvas.event_generate("<MouseWheel>", x=200, y=180, delta=120)
            pump()
            assert workspace.zoom > 1
            assert all(
                abs(a - b) < 1e-6
                for a, b in zip(
                    point_before, workspace._point(type("Point", (), {"x": 200, "y": 180})())
                )
            )
            assert workspace.line_model.scene == scene
            workspace.reset_view()
            pump()
            checks.append(
                "imagery group selection, custom rotation and mouse-anchored wheel zoom preserve unselected geometry"
            )

            png = folder / "preview.png"
            image = Image.new("RGB", (160, 120), "white")
            draw = ImageDraw.Draw(image)
            draw.line((10, 80, 70, 20, 140, 80), fill="black", width=4)
            draw.line((15, 95, 140, 95), fill=(160, 160, 160), width=3)
            image.save(png)
            before = copy.deepcopy(workspace.line_model.scene)
            workspace.import_files([png])
            dialog = workspace.import_dialog
            pump(lambda: dialog.preview.ready)
            assert workspace.line_model.scene == before
            dialog.variables["threshold"].set("210")
            pump(lambda: dialog.preview.ready_for(dialog.preview.get_options()))
            assert workspace.line_model.scene == before
            capture_window(dialog.window, target.parent / "图片确认前阈值预览.png")
            dialog.cancel.invoke()
            pump()
            assert workspace.line_model.scene == before
            workspace.import_files([png])
            dialog = workspace.import_dialog
            pump(lambda: dialog.preview.ready)
            expected = len(dialog.preview.line_model.scene["paths"])
            dialog.confirm.invoke()
            pump()
            assert len(workspace.line_model.scene["paths"]) == len(before["paths"]) + expected
            workspace.line_undo_button.invoke()
            pump()
            assert workspace.line_model.scene == before
            checks.append(
                "raster threshold preview changes before import; cancellation keeps scene; confirmation imports and undo restores"
            )

            model = workspace.line_model
            simple = empty_scene()
            simple["paper_mm"] = [280.0, 500.0]
            simple["paths"] = [{"label": "山/1", "commands": [["M", 20, 250], ["L", 260, 250]]}]
            workspace._line_commit(lambda: model.commit(simple))
            workspace.line_mode.set("截断线条")
            scale, x, y = workspace.mapping
            workspace.canvas.event_generate(
                "<ButtonPress-1>", x=round(x + 140 * scale), y=round(y + 250 * scale)
            )
            pump()
            assert len(model.scene["paths"]) == 2
            workspace.line_mode.set("局部擦除")
            model.selection.clear()
            workspace.canvas.event_generate(
                "<ButtonPress-1>", x=round(x + 100 * scale), y=round(y + 230 * scale)
            )
            workspace.canvas.event_generate(
                "<B1-Motion>", x=round(x + 180 * scale), y=round(y + 270 * scale), state=256
            )
            workspace.canvas.event_generate(
                "<ButtonRelease-1>", x=round(x + 180 * scale), y=round(y + 270 * scale)
            )
            pump()
            assert len(model.scene["paths"]) == 2
            assert model.scene["paths"][0]["commands"][-1][1] < 120
            assert model.scene["paths"][1]["commands"][0][1] > 160
            workspace.line_undo_button.invoke()
            workspace.select_all()
            next(b for b in workspace.actions if b.cget("text") == "整合精简").invoke()
            pump()
            assert len(model.scene["paths"]) == 1
            capture_window(workspace.window, target.parent / "素材与轨迹组合.png")
            checks.append(
                "real canvas cuts, locally erases, undoes and consolidates endpoints without deleting outside portions"
            )
            joined = copy.deepcopy(model.scene)
            json_path = folder / "组合.trajectory.json"
            svg_path = folder / "组合.svg"
            workspace.save_json(json_path)
            workspace.save_svg(svg_path)
            assert loads(json_path.read_bytes()) == joined and svg_path.is_file()
            workspace.import_files([json_path])
            pump(lambda: not workspace.working)
            assert len(workspace.group_box["values"]) == 2
            workspace.line_undo_button.invoke()
            pump()
            server.library.create(
                {"name": "山岸飞鸟", "category": "山水", "tags": ["秋景"], "description": "孤鹜"},
                "组合.json",
                dumps(joined),
            )
            workspace.query.set("孤鹜")
            workspace.search_library()
            pump(lambda: not workspace.working)
            assert len(workspace.library_items) == 1, workspace.status.get()
            workspace.material_list.selection_set(0)
            workspace.add_material()
            pump(lambda: not workspace.working)
            assert len(model.scene["paths"]) == 2
            checks.append(
                "JSON/SVG export, group-preserving reload and token-free library search/add use saved geometry"
            )
            assert app.work == installed
            workspace.stage()
            pump()
            assert app.work == installed and app.candidate
            app.adopt_candidate()
            pump()
            assert app.work.get("input", "") == installed.get("input", "")
            capture_window(root, target.parent / "组合轨迹纸面候选.png")
            # Real text widget events and timer callbacks; no explicit apply.
            app.poem_input.delete("1.0", "end")
            app.poem_input.insert("1.0", "春江")
            app.poem_input.mark_set("insert", "1.1")
            pump(lambda: app.work.get("input") == "春江")
            assert app.poem_input.index("insert") == "1.1"
            painting = [p["points"] for p in app.work["strokes"] if p["phase"] == "painting"]
            controls = app.text_flow_controls
            controls.orientation.set("横排")
            controls.count.set("2")
            controls.frame_center_x.set(True)
            pump(
                lambda: app.work.get("manual_layout", {}).get("text_flow", {}).get("orientation")
                == "horizontal"
            )
            assert not controls.apply_button.winfo_viewable()
            capture_window(root, target.parent / "正文即时更新.png")
            before = copy.deepcopy(app.work)
            app.poem_input.insert("end", "abc")
            pump(lambda: getattr(app, "live_text_timer", None) is None)
            assert app.work == before and "正文尚未更新" in app.status.get()
            app.select_glyph_source("")
            pump()
            assert app.editor_text().endswith("abc") and app.work["input"] == before["input"]
            before = copy.deepcopy(app.work)
            app.poem_input.delete("1.0", "end")
            app.poem_input.insert("1.0", before["input"])
            pump()
            checks.append(
                "body edits apply automatically with cursor preserved; flow settings auto-apply; invalid text retains valid work"
            )
            # Candidate editing remains independent until adoption.
            workspace.stage()
            pump()
            app.show_candidate()
            pump()
            candidate_text = app.candidate.get("input", "")
            app.poem_input.insert("1.0", "春")
            pump(lambda: app.candidate.get("input") == "春" + candidate_text)
            assert app.work == before
            app.discard_candidate()
            app.switch_preview("current")
            pump()
            checks.append(
                "live body edits persist in the visible candidate without replacing installed work"
            )
            # Exercise the real dispatch/filtering while replacing only the hardware boundary.
            painting = [p["points"] for p in app.work["strokes"] if p["phase"] == "painting"]
            app.brush_enabled.set(True)
            for action in ("dry", "write"):
                with patch.object(app.control, "run") as run:
                    app.trial("仅画图", action)
                    pump()
                    assert run.call_args.args[0] == painting
                    assert run.call_args.args[1] == action
                    assert all(p['phase'] == 'painting' and 'heights_mm' not in p for p in run.call_args.args[2])
                    assert app.kind.get() == "仅画图"
            checks.append(
                "painting-only dry and write dispatch exact painting paths with no text pressure profiles"
            )
            workspace.close()
            pump()
            # Reproduce the edge-rounding failure through actual text events.
            from writer3.poetry import compose, paths_for
            from writer3.manual_layout import (
                apply_layout,
                group_bounds,
                layout_state,
                frame_bounds,
            )

            setup = app.control.setup
            scene = empty_scene()
            scene["poem"] = "春江水暖鸭先"
            scene["paths"] = [{"label": "边缘", "commands": [["M", 0, 0], ["L", 1000, 599.04]]}]
            base = compose(scene["poem"], scene, setup, app.graphics)
            box = group_bounds(base, "painting")
            factor = setup.area_width / (box[2] - box[0])
            state = layout_state()
            state["painting"] = {
                "scale": factor,
                "offset_mm": [-box[0], setup.area_height - (box[3] - box[1]) * factor - box[1]],
            }
            app.install_work(apply_layout(base, setup, state), {})
            pump()
            app.poem_input.insert("end", "知")
            pump(lambda: app.work.get("input") == "春江水暖鸭先知")
            assert len(app.work["glyphs"]) == 7
            assert group_bounds(app.work, "painting")[3] <= setup.area_height
            checks.append(
                "real text timer appends the seventh character with an edge-aligned painting"
            )
            capture_window(root, target.parent / "追加第七字_修复后.png")
            installed = copy.deepcopy(app.work)
            workspace = app.open_trajectory_workspace()
            pump()
            assert workspace.line_model.scene["paper_mm"] == [setup.area_width, setup.area_height]
            assert workspace.canvas.find_withtag("lettering")
            paper = workspace.canvas.coords("paper")
            assert (
                abs(
                    (paper[2] - paper[0]) / (paper[3] - paper[1])
                    - setup.area_width / setup.area_height
                )
                < 1e-6
            )
            assert workspace.canvas.winfo_height() > workspace.window.winfo_height() * 0.6
            checks.append(
                "trajectory canvas fills the available height and matches the whole paper aspect; current font is visible"
            )
            workspace.line_mode.set("文字布局")
            workspace.draw()
            pump()
            rect = workspace.text_editor.boxes["text"]
            cx, cy = (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2
            text_before = frame_bounds(workspace.lettering_work, "text")
            workspace.canvas.event_generate("<ButtonPress-1>", x=round(cx), y=round(cy))
            workspace.canvas.event_generate(
                "<B1-Motion>", x=round(cx - 15), y=round(cy + 12), state=256
            )
            workspace.canvas.event_generate("<ButtonRelease-1>", x=round(cx - 15), y=round(cy + 12))
            pump()
            assert frame_bounds(workspace.lettering_work, "text") != text_before
            assert app.work == installed
            workspace.line_mode.set("选择 / 移动")
            workspace.draw()
            model = workspace.line_model
            model.selection = set(range(len(model.scene["paths"])))
            workspace._line_commit(
                lambda: model.commit(
                    model.translated(model.scene, model.selection, 0, -300), model.selection
                )
            )
            expected_text = [
                s["points"] for s in workspace.lettering_work["strokes"] if s["phase"] == "text"
            ]
            capture_window(workspace.window, target.parent / "整纸画布_字体与上方素材.png")
            workspace.stage()
            pump()
            draft = app.candidate_work()
            assert draft["input"] == "春江水暖鸭先知"
            assert frame_bounds(draft, "painting") == [
                0.0,
                0.0,
                setup.area_width,
                setup.area_height,
            ]
            assert (
                min(p[1] for s in draft["strokes"] if s["phase"] == "painting" for p in s["points"])
                < 100
            )
            assert expected_text == [s["points"] for s in draft["strokes"] if s["phase"] == "text"]
            assert app.work == installed
            app.adopt_candidate()
            pump()
            assert app.work["scene"] == draft["scene"]
            assert paths_for(app.work, setup, app.graphics) == [
                s["points"] for s in draft["strokes"]
            ]
            capture_window(root, target.parent / "整纸画作框_采用后.png")
            checks.append(
                "text dragging and upper-page imagery placement survive candidate creation, adoption and executable paths without moving installed work early"
            )
            workspace.close()
            pump()
        finally:
            if app:
                app.close()
                pump(lambda: app.control.closed)
            else:
                root.destroy()
            if server:
                server.shutdown()
                server.server_close()
                thread.join()
    result = {
        "ok": True,
        "checks": checks,
        "hardware_executed": False,
        "external_network_used": False,
        "paper_output_verified": False,
    }
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(result, ensure_ascii=False), flush=True)
