"""Exercise v1.4.4 with real Tk controls and an isolated serial simulator."""

import copy
import json
import tempfile
import time
from pathlib import Path
from unittest.mock import patch


def self_test(report_path, resources):
    import tkinter as tk
    from calibration_v2.writer_testing import ProgramWire
    from .manual_layout_testing import capture_window
    from .poetry_app import PoetryWorkbench
    from .poetry import compose, export_machine_bundle
    from .model import Setup

    target = Path(report_path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    records = Path(tempfile.mkdtemp(prefix="v144_records_", dir=target.parent))
    errors, checks = [], []
    app = root = None

    def pump(predicate=lambda: True, timeout=30):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                root.update()
            except tk.TclError:
                if predicate():
                    return
                raise
            assert not errors, errors
            if predicate():
                return
            time.sleep(0.005)
        raise AssertionError(app.status.get())

    def start():
        nonlocal app, root
        root = tk.Tk()
        root.report_callback_exception = lambda typ, value, tb: errors.append(str(value))
        wire = ProgramWire()
        wire.execution_delay = 0.0001
        app = PoetryWorkbench(
            root,
            resources / "writer_data/artwork.json",
            records,
            resources / "data/graphics.txt",
            serial_factory=lambda **kw: wire,
        )
        app.control.settle_seconds = 0.01
        app.control.link.stop_wait = 0.1
        app.last_poll = time.monotonic() + 3600
        root.geometry("1280x900+10+10")
        pump()
        return wire

    def run(action="write"):
        app.control.last_result = None
        app.run(action)
        pump(lambda: not app.control.busy and app.control.last_result is not None, 45)
        assert app.control.last_result["completed"]
        return app.control.last_program

    with patch("writer3.codex_provider.list_models", return_value={"models": []}):
        try:
            wire = start()
            app.workspace.set("machine")
            app.control.connect("SIMULATED")
            pump(lambda: not app.control.busy and app.state.get("ready"))
            app.begin_positioning()
            pump()
            app.z_step.set(".5")
            pump()
            assert app.start_button.instate(["!disabled"])
            assert "Z点动步长" in app.dirty_note.get() and "可书写" in app.dirty_note.get()
            app.z_step.set("0.1000")
            pump()
            assert "jog" not in app.dirty_groups
            checks.append(
                "Z jog edits leave writing enabled; equivalent and reverted values clear pending state"
            )

            before = list(wire.tx)
            app.down.set(".25")
            app.paint.set(".8")
            app.apply_heights()
            pump(lambda: not app.control.busy and "heights" not in app.dirty_groups)
            assert not any(line.startswith((b"G1 ", b"$J")) for line in wire.tx[len(before) :])
            assert (app.z_reference.write_mm, app.z_reference.painting_mm) == (0.25, 0.8)
            saved = json.loads(app.control.z_file.read_text("utf-8"))
            assert saved["write_mm"] == 0.25 and saved["paint_mm"] == 0.8
            checks.append(
                "separate writing and painting heights apply and persist without hardware movement"
            )

            scene = {
                "schema": "poetry-import-scene/1",
                "poem": "春",
                "description": "笔高验收",
                "paper_mm": [280.0, 500.0],
                "paths": [
                    {"label": "横线", "commands": [["M", 20, 350], ["L", 120, 350]]},
                    {"label": "竖线", "commands": [["M", 30, 380], ["L", 30, 450]]},
                ],
            }
            app.install_work(compose("春", scene, app.control.setup, app.graphics), {})
            pump()
            app.z_step.set(".5")
            pump()
            plan = run()
            contacts = [p for p in plan["checkpoints"] if p["phase"] == "lower"]
            phases = [p["phase"] for p in plan["preview"]["profiles"]]
            assert [p["xyz"][2] for p in contacts] == [
                app.z_reference.coordinate(0.8 if phase == "painting" else 0.25) for phase in phases
            ]
            checks.append(
                "full artwork streams writing and painting strokes at their respective saved Z heights"
            )
            app.kind.set("仅画图")
            plan = run()
            assert len(plan["preview"]["paths"]) == 2
            assert all(
                p["xyz"][2] == app.z_reference.coordinate(0.8)
                for p in plan["checkpoints"]
                if p["phase"] == "lower"
            )
            checks.append(
                "painting-only dispatch retains painting phases and uses the painting height"
            )
            app.kind.set("完整书画")
            pump()
            app.paint.set(".9")
            before = list(wire.tx)
            app.start_button.invoke()
            pump()
            assert wire.tx == before and app.start_button.instate(["!disabled"])
            assert (
                "画画落笔高度" in app.status.get() and "应用笔高" in app.status.get()
            ), app.status.get()
            assert "0.8" in app.status.get() and ".9" in app.status.get()
            app.right_scroll.yview_moveto(1.0)
            pump()
            capture_window(root, target.parent / "独立笔高与明确待应用提示.png")
            app.sync_fields(("heights",))
            pump()
            checks.append(
                "a pending painting height names its old/new values and Apply location instead of silently disabling Start"
            )

            app.open_settings("ink")
            pump()
            app.ink_enabled.set(True)
            app.toggle_ink_settings()
            for key, value in {
                "redip_mm": "200",
                "scrape_height_mm": ".5",
                "scrape_feed": "600",
                "dwell_seconds": "0",
                "scrape_round_trips": "1",
            }.items():
                app.ink_vars[key].set(value)
            before = list(wire.tx)
            app.ink_apply_button.invoke()
            pump(lambda: not app.control.busy and "ink" not in app.dirty_groups)
            assert not any(line.startswith((b"G1 ", b"$J")) for line in wire.tx[len(before) :])
            assert Setup.load(app.control.setup_file).ink.redip_mm == 200
            assert "200 mm" in app.ink_status.get()
            capture_window(
                app.settings_window, target.parent / "自定义补墨间隔与30毫米刮墨起点.png"
            )
            app.close_settings()
            pump()
            app.control.connect("SIMULATED")
            pump(lambda: not app.control.busy and app.state.get("ready"))
            assert app.control.setup.ink.redip_mm == 200
            ink = app.control.setup.ink
            assert abs((ink.scrape_start_x - ink.ink_x) * app.control.setup.x_sign - 30) < 0.001
            assert abs((ink.scrape_end_x - ink.ink_x) * app.control.setup.x_sign - 80) < 0.001
            checks.append(
                "custom 200mm refill interval and 30/80mm scrape positions survive apply and reconnect"
            )

            scene["poem"] = ""
            scene["paths"] = [
                {"label": f"线{i}", "commands": [["M", 10, 10 + i * 10], ["L", 110, 10 + i * 10]]}
                for i in range(3)
            ]
            app.install_work(compose("", scene, app.control.setup, app.graphics), {})
            pump()
            app.kind.set("仅画图")
            plan = run()
            assert plan["ink"]["settings"]["redip_mm"] == 200
            assert [e["before_stroke"] for e in plan["ink"]["events"]] == [1, 3]
            assert all(
                p["xyz"][2] == app.z_reference.coordinate(0.8)
                for p in plan["checkpoints"]
                if p["phase"] == "lower"
            )
            exported = export_machine_bundle(
                app.work,
                app.control.setup,
                app.control.link.snapshot(),
                app.control.link.generation,
                app.graphics,
                target.parent / "机器导出",
                app.z_reference,
            )
            assert exported["ink"]["settings"]["redip_mm"] == 200
            assert [e["before_stroke"] for e in exported["ink"]["events"]] == [1, 3]
            assert (
                exported["preview"]["contact_ranges"] == [[app.z_reference.coordinate(0.8)] * 2] * 3
            )
            checks.append(
                "actual simulated drawing and exported G-code refill at the selected 200mm interval and use the painting height"
            )
            app.open_settings("ink")
            pump()
            before = list(wire.tx)
            app.ink_vars["redip_mm"].set("0")
            app.ink_apply_button.invoke()
            pump()
            assert app.control.setup.ink.redip_mm == 200 and wire.tx == before
            assert "补墨间隔" in app.status.get()
            app.sync_fields(("ink",))
            app.close_settings()
            pump()
            checks.append(
                "invalid refill interval is rejected without overwriting the saved value or moving the simulator"
            )
            app.close()
            pump(lambda: app.control.closed)
            start()
            assert app.z_reference.painting_mm == 0.8 and app.z_reference.write_mm == 0.25
            assert app.control.setup.ink.redip_mm == 200 and app.ink_vars["redip_mm"].get() == "200"
            checks.append(
                "application restart restores both contact heights and the custom refill interval"
            )
        finally:
            if app and not app.control.closed:
                app.close()
                pump(lambda: app.control.closed)
    result = {
        "ok": True,
        "checks": checks,
        "hardware_executed": False,
        "external_network_used": False,
        "paper_output_verified": False,
    }
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({"ok": True, "checks": len(checks)}, ensure_ascii=False), flush=True)
