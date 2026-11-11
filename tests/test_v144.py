import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from calibration_v2.writer_protocol import DirectLink
from calibration_v2.writer_testing import ProgramWire
from writer3.inking import INK_LABELS
from writer3.model import Setup
from writer3.pending_settings import changes, relevant, describe
from writer3.planner import build_program
from writer3.poetry import compose, export_machine_bundle
from writer3.z_bottom import BottomReference

ROOT = Path(__file__).resolve().parents[1]


class Value:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class SeparateHeightTests(unittest.TestCase):
    def fixture(self, sign=1):
        wire = ProgramWire()
        link = DirectLink(serial_factory=lambda **kw: wire)
        link.connect("SIMULATED")
        self.addCleanup(link.close)
        z = BottomReference(down_sign=sign)
        z.bind_bottom(link.snapshot(), link.generation)
        z.set_heights(4.1, 0.25, 0, 0.8)
        setup = Setup()
        setup.record("origin", link.snapshot(), link.generation)
        z.apply_to(setup, link.snapshot(), link.generation)
        return wire, link, z, setup

    def test_text_and_painting_use_separate_contacts_in_both_z_directions(self):
        for sign in (-1, 1):
            with self.subTest(sign=sign):
                wire, link, z, setup = self.fixture(sign)
                paths = [[[10, 10], [20, 10]], [[10, 20], [20, 20]], [[10, 30], [20, 30]]]
                profiles = [{"phase": "text"}, {"phase": "painting"}, {"phase": "text"}]
                plan = build_program(
                    setup, link.snapshot(), link.generation, paths, "write", z, profiles
                )
                contacts = [p["xyz"][2] for p in plan["checkpoints"] if p["phase"] == "lower"]
                self.assertEqual(
                    contacts, [z.coordinate(0.25), z.coordinate(0.8), z.coordinate(0.25)]
                )
                self.assertEqual(plan["preview"]["contact_ranges"], [[c, c] for c in contacts])
                self.assertFalse(
                    any("Z" in line and ("X" in line or "Y" in line) for line in plan["lines"])
                )
                self.assertTrue(link.stream(plan, setup.reference())["completed"])
                self.assertEqual(wire.xyz[2], setup.up_z)

    def test_old_height_file_defaults_painting_to_saved_writing_height(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Z轴设置.json"
            path.write_text(
                json.dumps(
                    {
                        "schema": "writer-z-bottom/1",
                        "lift_mm": 4.1,
                        "write_mm": 0.45,
                        "ink_mm": 0,
                        "down_sign": 1,
                    }
                ),
                "utf-8",
            )
            z = BottomReference.load_or_migrate(path, Setup(), Path(folder) / "unused.json")
            self.assertEqual(z.painting_mm, 0.45)
            z.set_heights(4.1, 0.3, 0)
            self.assertEqual(z.painting_mm, 0.45)
            z.save(path)
            restored = BottomReference.load_or_migrate(path, Setup(), Path(folder) / "unused.json")
            self.assertEqual((restored.write_mm, restored.painting_mm), (0.3, 0.45))

    def test_drawing_only_export_uses_painting_height_and_keeps_paths(self):
        _, link, z, setup = self.fixture()
        scene = {
            "schema": "poetry-import-scene/1",
            "poem": "",
            "description": "整纸画图",
            "paper_mm": [setup.area_width, setup.area_height],
            "paths": [{"label": "线", "commands": [["M", 20, 25], ["L", 100, 25]]}],
        }
        work = compose("", scene, setup, ROOT / "data/graphics.txt")
        with tempfile.TemporaryDirectory() as folder:
            plan = export_machine_bundle(
                work, setup, link.snapshot(), link.generation, ROOT / "data/graphics.txt", folder, z
            )
            contact = next(p for p in plan["checkpoints"] if p["phase"] == "lower")
            self.assertEqual(contact["xyz"][2], z.coordinate(0.8))
            self.assertEqual(plan["preview"]["paths"], [[[20, 25], [100, 25]]])
            self.assertIn(
                f"Z{z.coordinate(.8):.3f}", (Path(folder) / "书画.gcode").read_text("utf-8")
            )

    def test_invalid_paint_height_never_changes_saved_values(self):
        z = BottomReference()
        z.set_heights(4.1, 0.2, 0, 0.8)
        old = copy.deepcopy(z)
        for value in (-1, 4.55, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises(ValueError):
                z.set_heights(4.1, 0.2, 0, value)
            self.assertEqual(z, old)


class PendingParameterTests(unittest.TestCase):
    def app(self):
        setup = Setup()
        z = BottomReference()
        app = SimpleNamespace(
            control=SimpleNamespace(setup=setup, z_reference=z),
            kind=Value("完整书画"),
            ink_enabled=Value(False),
            ink_vars={
                k: Value("" if getattr(setup.ink, k) is None else str(getattr(setup.ink, k)))
                for k in INK_LABELS
            },
            work={"strokes": [{"phase": "text"}, {"phase": "painting"}]},
        )
        values = dict(
            up=z.lift_mm,
            down=z.write_mm,
            paint=z.painting_mm,
            ink_height=z.ink_mm,
            write_feed=setup.write_feed,
            travel_feed=setup.travel_feed,
            z_feed=setup.z_feed,
            size=setup.char_size,
            inset=setup.inset,
            area_width=setup.area_width,
            area_height=setup.area_height,
            edge_clearance=setup.edge_clearance,
            top_margin="",
            xmap="X+",
            ymap="Y−",
            xy_step=setup.xy_step,
            z_step=setup.z_step,
            xy_jog_feed=setup.xy_jog_feed,
            z_jog_feed=setup.z_jog_feed,
            mode=setup.jog_mode,
        )
        for k, value in values.items():
            setattr(app, k, Value(str(value)))
        return app

    def test_format_only_edits_and_reverted_values_are_not_dirty(self):
        app = self.app()
        self.assertEqual(changes(app), [])
        app.down.set("0.2000")
        app.xy_step.set("10.0")
        self.assertEqual(changes(app), [])
        app.down.set(".3")
        self.assertEqual(len(changes(app)), 1)
        app.down.set("0.2")
        self.assertEqual(changes(app), [])

    def test_pending_jog_changes_do_not_block_writing_or_dry_runs(self):
        app = self.app()
        app.z_step.set("0.5")
        app.xy_jog_feed.set("3456")
        pending = changes(app)
        self.assertEqual(len(pending), 2)
        self.assertIn("Z点动步长", describe(pending))
        for action in ("write", "dry", "bounds", "locate", "up", "down"):
            self.assertEqual(relevant(app, pending, action), [])

    def test_critical_pending_values_are_named_and_phase_specific(self):
        app = self.app()
        app.paint.set("0.8")
        self.assertIn("画画落笔高度", describe(relevant(app, changes(app), "write")))
        self.assertEqual(relevant(app, changes(app), "dry"), [])
        app.kind.set("首字试写")
        self.assertEqual(relevant(app, changes(app), "write"), [])
        app.kind.set("仅画图")
        app.down.set(".3")
        self.assertEqual([p["key"] for p in relevant(app, changes(app), "write")], ["paint"])

    def test_disabled_ink_drafts_do_not_block_manual_ink_writing(self):
        app = self.app()
        app.ink_vars["redip_mm"].set("250")
        self.assertEqual(relevant(app, changes(app), "write"), [])
        app.ink_enabled.set(True)
        self.assertIn("redip_mm", [p["key"] for p in relevant(app, changes(app), "write")])
        self.assertEqual(relevant(app, changes(app), "dry"), [])


if __name__ == "__main__":
    unittest.main()
