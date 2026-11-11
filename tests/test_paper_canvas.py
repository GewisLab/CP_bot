import copy
import json
import tempfile
import unittest
from pathlib import Path

from writer3.poetry import compose, paths_for, poetry_setup, save_bundle
from writer3.line_editor import LineEditor
from writer3.font_replacement import replace_font
from writer3.manual_layout import apply_layout, frame_bounds, group_bounds, layout_state
from writer3.text_replacement import replace_text
from writer3.trajectory import dumps, loads, scene_from_work, svg_bytes, to_paper

ROOT = Path(__file__).resolve().parents[1]


class PaperCanvasTests(unittest.TestCase):
    def setUp(self):
        self.setup = poetry_setup()
        self.font = ROOT / "data/graphics.txt"
        self.scene = {
            "schema": "poetry-import-scene/1",
            "poem": "春江水暖鸭先",
            "description": "边缘舍入回归样例",
            "paths": [
                {"label": "边缘", "commands": [["M", 0, 0], ["L", 1000, 599.04]]},
            ],
        }
        base = compose(self.scene["poem"], self.scene, self.setup, self.font)
        box = group_bounds(base, "painting")
        scale = self.setup.area_width / (box[2] - box[0])
        state = layout_state()
        state["painting"] = {
            "scale": scale,
            "offset_mm": [
                -box[0],
                self.setup.area_height - (box[3] - box[1]) * scale - box[1],
            ],
        }
        self.work = apply_layout(base, self.setup, state)

    def test_append_character_with_painting_on_paper_edge(self):
        before = copy.deepcopy(self.work)
        result = replace_text(self.work, self.setup, self.font, "春江水暖鸭先知")
        self.assertEqual(result["input"], "春江水暖鸭先知")
        self.assertEqual(len(result["glyphs"]), 7)
        self.assertEqual(before, self.work)
        old, new = group_bounds(before, "painting"), group_bounds(result, "painting")
        self.assertLessEqual(new[2], old[2])
        self.assertLessEqual(new[3], old[3])
        self.assertEqual(
            paths_for(result, self.setup, self.font), [s["points"] for s in result["strokes"]]
        )
        rebuilt = compose(
            result["input"], result["scene"], self.setup, self.font, result["manual_layout"]
        )
        self.assertEqual(rebuilt["strokes"], result["strokes"])

    def test_clear_readd_and_replace_font_keep_painting_inside_both_extents(self):
        work = self.work
        for raw in ("", "春江水暖鸭先知", "春江", "春江水暖鸭先知竹外桃花三两枝"):
            work = replace_text(work, self.setup, self.font, raw)
            if raw:
                work = replace_font(work, self.setup, self.font)
            box = group_bounds(work, "painting")
            self.assertLessEqual(box[2], self.setup.area_width)
            self.assertLessEqual(box[3], self.setup.area_height)

    def test_paper_scene_uses_full_page_and_exact_positions_with_text(self):
        scene = {
            "schema": self.scene["schema"],
            "poem": "春江",
            "description": "整纸布局",
            "paper_mm": [280.0, 500.0],
            "paths": [{"label": "上方素材", "commands": [["M", 20, 25], ["L", 100, 45]]}],
        }
        work = compose("春江", scene, self.setup, self.font)
        self.assertEqual(frame_bounds(work, "painting"), [0, 0, 280, 500])
        self.assertEqual(
            [s["points"] for s in work["strokes"] if s["phase"] == "painting"],
            [[[20, 25], [100, 45]]],
        )
        changed = replace_text(work, self.setup, self.font, "春江水暖鸭先知")
        self.assertEqual(group_bounds(work, "painting"), group_bounds(changed, "painting"))
        self.assertEqual(frame_bounds(changed, "painting"), [0, 0, 280, 500])

    def test_existing_layout_converts_to_paper_without_moving_text_or_straightening_curves(self):
        scene = scene_from_work(self.work, self.setup)
        scene["poem"] = self.work["title"]
        state = copy.deepcopy(self.work["manual_layout"])
        state["painting"] = {"scale": 1.0, "offset_mm": [0.0, 0.0]}
        work = compose(self.work["input"], scene, self.setup, self.font, state)
        self.assertEqual(
            [s for s in work["strokes"] if s["phase"] == "text"],
            [s for s in self.work["strokes"] if s["phase"] == "text"],
        )
        for a, b in zip(group_bounds(work, "painting"), group_bounds(self.work, "painting")):
            self.assertAlmostEqual(a, b, places=3)
        source = json.loads((ROOT / "examples/poetry/春江水暖_融合.scene.json").read_text("utf-8"))
        original = compose(source["poem"], source, self.setup, self.font)
        paper = scene_from_work(original, self.setup)
        self.assertEqual(
            [[c[0] for c in p["commands"]] for p in paper["paths"]],
            [[c[0] for c in p["commands"]] for p in source["paths"]],
        )

    def test_paper_coordinates_survive_json_svg_and_saved_work(self):
        scene = to_paper(self.scene, self.setup)
        self.assertEqual(loads(dumps(scene)), scene)
        self.assertIn(b'viewBox="0 0 280 500"', svg_bytes(scene))
        work = compose("", scene, self.setup, self.font)
        with tempfile.TemporaryDirectory() as folder:
            save_bundle(work, folder)
            saved = json.loads((Path(folder) / "artwork.json").read_text("utf-8"))
            self.assertEqual(
                paths_for(saved, self.setup, self.font), [s["points"] for s in work["strokes"]]
            )

    def test_line_editor_clamps_to_paper_and_uses_upper_space(self):
        model = LineEditor(to_paper(self.scene, self.setup))
        model.selection = {0}
        moved = model.translated(model.scene, model.selection, -1000, -1000)
        self.assertEqual(moved["paths"][0]["commands"][0], ["M", 0, 0])
        model.commit(moved, {0})
        model.add([[270, 490], [400, 600]])
        self.assertEqual(model.scene["paths"][-1]["commands"][-1], ["L", 280, 500])
        model.undo()
        self.assertEqual(model.scene, moved)

    def test_landscape_custom_paper_preserves_uniform_scale(self):
        setup = poetry_setup(area_width=450, area_height=300)
        scene = to_paper(self.scene, setup)
        work = compose("", scene, setup, self.font)
        self.assertEqual(frame_bounds(work, "painting"), [0, 0, 450, 300])
        original = self.scene["paths"][0]["commands"]
        mapped = scene["paths"][0]["commands"]
        self.assertAlmostEqual(
            (mapped[1][1] - mapped[0][1]) / 1000, (mapped[1][2] - mapped[0][2]) / 599.04, places=6
        )


if __name__ == "__main__":
    unittest.main()
