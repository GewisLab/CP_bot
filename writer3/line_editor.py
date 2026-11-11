"""Editable polylines in the imported drawing's 1000 x 600 coordinate frame."""

import copy
import math

from writer3.poetry import (
    IMPORTED_SCENE_SCHEMA,
    validate_scene,
    flatten_path,
    _segment_hits_rect,
)
from writer3.poetry_trace import simplify


def points(path):
    return [command[-2:] for command in path["commands"]]


def display_points(path):
    return flatten_path(path["commands"], 0.3)


def validate_editable(scene):
    # The editor may temporarily be empty; saved and executable files may not.
    probe = copy.deepcopy(scene)
    if probe.get("schema") == IMPORTED_SCENE_SCHEMA and probe.get("paths") == []:
        probe["paths"] = [{"label": "empty editor", "commands": [["M", 0, 0], ["L", 1, 1]]}]
    validate_scene(probe, probe.get("poem"))


def distance_to_segment(point, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    ratio = (
        max(0.0, min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / length))
        if length
        else 0.0
    )
    return math.dist(point, [a[0] + ratio * dx, a[1] + ratio * dy])


class LineEditor:
    def __init__(self, scene):
        validate_editable(scene)
        self.initial = copy.deepcopy(scene)
        self.scene = copy.deepcopy(scene)
        self.selection = set()
        self.undo_stack = []
        self.redo_stack = []

    @property
    def edited(self):
        return self.scene != self.initial

    def commit(self, scene, selection=None):
        validate_editable(scene)
        if scene == self.scene:
            if selection is not None:
                self.selection = set(selection)
            return False
        self.undo_stack.append((copy.deepcopy(self.scene), set(self.selection)))
        self.undo_stack = self.undo_stack[-50:]
        self.redo_stack.clear()
        self.scene = copy.deepcopy(scene)
        self.selection = set(selection or ())
        return True

    def undo(self):
        if not self.undo_stack:
            return False
        self.redo_stack.append((copy.deepcopy(self.scene), set(self.selection)))
        self.scene, self.selection = self.undo_stack.pop()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        self.undo_stack.append((copy.deepcopy(self.scene), set(self.selection)))
        self.scene, self.selection = self.redo_stack.pop()
        return True

    def hit(self, point, tolerance):
        best = None
        distance = tolerance
        for index, path in enumerate(self.scene["paths"]):
            vertices = display_points(path)
            for a, b in zip(vertices, vertices[1:]):
                candidate = distance_to_segment(point, a, b)
                if candidate <= distance:
                    best = index
                    distance = candidate
        return best

    def node(self, point, tolerance):
        best = None
        distance = tolerance
        for index in sorted(self.selection):
            for vertex, value in enumerate(points(self.scene["paths"][index])):
                candidate = math.dist(point, value)
                if candidate <= distance:
                    best = (index, vertex)
                    distance = candidate
        return best

    def select_box(self, rect, additive=False):
        x0, x1 = sorted((rect[0], rect[2]))
        y0, y1 = sorted((rect[1], rect[3]))
        found = {
            index
            for index, path in enumerate(self.scene["paths"])
            if any(
                _segment_hits_rect(a, b, [x0, y0, x1, y1])
                for a, b in zip(display_points(path), display_points(path)[1:])
            )
        }
        self.selection = (self.selection | found) if additive else found
        return set(self.selection)

    def translated(self, source, selection, dx, dy):
        result = copy.deepcopy(source)
        cloud = [
            command[i : i + 2]
            for index in selection
            for command in source["paths"][index]["commands"]
            for i in range(1, len(command), 2)
        ]
        if not cloud:
            return result
        width, height = source.get("paper_mm", [1000, 600])
        dx = min(max(dx, -min(p[0] for p in cloud)), width - max(p[0] for p in cloud))
        dy = min(max(dy, -min(p[1] for p in cloud)), height - max(p[1] for p in cloud))
        for index in selection:
            for command in result["paths"][index]["commands"]:
                for i in range(1, len(command), 2):
                    command[i] = round(command[i] + dx, 6)
                    command[i + 1] = round(command[i + 1] + dy, 6)
        return result

    def moved_node(self, source, node, point):
        result = copy.deepcopy(source)
        index, vertex = node
        width, height = source.get("paper_mm", [1000, 600])
        result["paths"][index]["commands"][vertex][-2:] = [
            round(min(width, max(0, point[0])), 6),
            round(min(height, max(0, point[1])), 6),
        ]
        return result

    def append(self, scenes):
        result = copy.deepcopy(self.scene)
        selected = []
        for scene in scenes:
            validate_scene(scene, scene["poem"])
            if scene["schema"] != IMPORTED_SCENE_SCHEMA:
                raise ValueError("仅支持导入线描轨迹")
            for path in scene["paths"]:
                selected.append(len(result["paths"]))
                result["paths"].append(copy.deepcopy(path))
        return self.commit(result, selected)

    def selected_scene(self):
        if not self.selection:
            raise ValueError("请先选择线条")
        result = copy.deepcopy(self.scene)
        result["paths"] = [path for i, path in enumerate(result["paths"]) if i in self.selection]
        return result

    def transform(self, scale=1.0, degrees=0.0):
        if not self.selection:
            return False
        if not math.isfinite(scale) or scale <= 0 or not math.isfinite(degrees):
            raise ValueError("缩放与角度无效")
        result = copy.deepcopy(self.scene)
        cloud = [
            c[i : i + 2]
            for index in self.selection
            for c in result["paths"][index]["commands"]
            for i in range(1, len(c), 2)
        ]
        cx = (min(p[0] for p in cloud) + max(p[0] for p in cloud)) / 2
        cy = (min(p[1] for p in cloud) + max(p[1] for p in cloud)) / 2
        cosine = math.cos(math.radians(degrees))
        sine = math.sin(math.radians(degrees))
        for index in self.selection:
            for c in result["paths"][index]["commands"]:
                for i in range(1, len(c), 2):
                    x, y = (c[i] - cx) * scale, (c[i + 1] - cy) * scale
                    c[i], c[i + 1] = round(cx + x * cosine - y * sine, 6), round(
                        cy + x * sine + y * cosine, 6
                    )
        return self.commit(result, self.selection)

    def reverse(self):
        result = copy.deepcopy(self.scene)
        for index in self.selection:
            commands = result["paths"][index]["commands"]
            reversed_commands = [["M", *commands[-1][-2:]]]
            for i in range(len(commands) - 1, 0, -1):
                c = commands[i]
                end = commands[i - 1][-2:]
                reversed_commands.append(
                    ["C", *c[3:5], *c[1:3], *end] if c[0] == "C" else ["L", *end]
                )
            result["paths"][index]["commands"] = reversed_commands
        return self.commit(result, self.selection)

    def reorder(self, direction):
        if not self.selection:
            return False
        if direction not in (-1, 1):
            raise ValueError("顺序方向无效")
        result = copy.deepcopy(self.scene)
        selection = set(self.selection)
        indexes = (
            range(len(result["paths"]))
            if direction == -1
            else range(len(result["paths"]) - 1, -1, -1)
        )
        for index in indexes:
            other = index + direction
            if index in selection and 0 <= other < len(result["paths"]) and other not in selection:
                result["paths"][index], result["paths"][other] = (
                    result["paths"][other],
                    result["paths"][index],
                )
                selection.remove(index)
                selection.add(other)
        return self.commit(result, selection)

    def join(self):
        if len(self.selection) < 2:
            raise ValueError("请至少选择两条线；按笔序拼接，间隙会加入落笔连接线")
        result = copy.deepcopy(self.scene)
        indexes = sorted(self.selection)
        commands = []
        for index in indexes:
            part = result["paths"][index]["commands"]
            if not commands:
                commands = copy.deepcopy(part)
            else:
                if commands[-1][-2:] != part[0][-2:]:
                    commands.append(["L", *part[0][-2:]])
                commands.extend(copy.deepcopy(part[1:]))
        label = result["paths"][indexes[0]]["label"]
        result["paths"][indexes[0]] = {
            "label": (label.split("/")[0] + "/拼接轨迹")[:80],
            "commands": commands,
        }
        result["paths"] = [
            p for i, p in enumerate(result["paths"]) if i not in self.selection or i == indexes[0]
        ]
        return self.commit(result, {indexes[0]})

    def add(self, vertices):
        clean = []
        width, height = self.scene.get("paper_mm", [1000, 600])
        for x, y in vertices:
            point = [round(min(width, max(0, x)), 6), round(min(height, max(0, y)), 6)]
            if not clean or math.dist(point, clean[-1]) > 1e-6:
                clean.append(point)
        if len(clean) < 2:
            return False
        clean = simplify(clean, 0.8)
        scene = copy.deepcopy(self.scene)
        added = []
        for start in range(0, len(clean) - 1, 199):
            part = clean[start : start + 200]
            added.append(len(scene["paths"]))
            scene["paths"].append(
                {
                    "label": f'手绘线条/{len(scene["paths"])+1}',
                    "commands": [["M", *part[0]], *[["L", *point] for point in part[1:]]],
                }
            )
        return self.commit(scene, added)

    def delete(self):
        if not self.selection:
            return False
        scene = copy.deepcopy(self.scene)
        scene["paths"] = [
            path for index, path in enumerate(scene["paths"]) if index not in self.selection
        ]
        return self.commit(scene)

    def cut(self, point, tolerance):
        index = self.hit(point, tolerance)
        if index is None:
            return False
        path = self.scene["paths"][index]
        vertices = display_points(path)
        segment = min(
            range(len(vertices) - 1),
            key=lambda i: distance_to_segment(point, vertices[i], vertices[i + 1]),
        )
        a, b = vertices[segment : segment + 2]
        dx, dy = b[0] - a[0], b[1] - a[1]
        t = (
            max(
                0.0,
                min(1.0, ((point[0] - a[0]) * dx + (point[1] - a[1]) * dy) / (dx * dx + dy * dy)),
            )
            if dx or dy
            else 0.0
        )
        pivot = [a[0] + t * dx, a[1] + t * dy]
        parts = [vertices[: segment + 1] + [pivot], [pivot] + vertices[segment + 1 :]]
        replacements = [
            self.polyline(path["label"], part)
            for part in parts
            if sum(math.dist(a, b) for a, b in zip(part, part[1:])) > 1e-6
        ]
        if len(replacements) < 2:
            return False
        scene = copy.deepcopy(self.scene)
        scene["paths"][index : index + 1] = replacements
        return self.commit(scene, {index, index + 1})

    @staticmethod
    def polyline(label, vertices):
        return {
            "label": label,
            "commands": [["M", *vertices[0]], *[["L", *p] for p in vertices[1:]]],
        }

    def erase_box(self, rect):
        """Clip only the portion inside the eraser rectangle, retaining outside runs."""
        x0, x1 = sorted((rect[0], rect[2]))
        y0, y1 = sorted((rect[1], rect[3]))
        scene = copy.deepcopy(self.scene)
        result = []
        for index, path in enumerate(scene["paths"]):
            vertices = display_points(path)
            if (self.selection and index not in self.selection) or not any(
                _segment_hits_rect(a, b, [x0, y0, x1, y1]) for a, b in zip(vertices, vertices[1:])
            ):
                result.append(path)
                continue
            runs = []
            run = []
            for a, b in zip(vertices, vertices[1:]):
                dx, dy = b[0] - a[0], b[1] - a[1]
                lo, hi = 0.0, 1.0
                intersects = True
                for p, q in ((-dx, a[0] - x0), (dx, x1 - a[0]), (-dy, a[1] - y0), (dy, y1 - a[1])):
                    if p == 0:
                        if q < 0:
                            intersects = False
                            break
                    elif p < 0:
                        lo = max(lo, q / p)
                    else:
                        hi = min(hi, q / p)
                if not intersects or lo > hi:
                    if not run:
                        run = [a]
                    run.append(b)
                    continue
                at = lambda t: [a[0] + t * dx, a[1] + t * dy]
                if lo > 0:
                    if not run:
                        run = [a]
                    run.append(at(lo))
                if len(run) > 1:
                    runs.append(run)
                run = [at(hi), b] if hi < 1 else []
            if len(run) > 1:
                runs.append(run)
            result.extend(
                self.polyline(path["label"], part)
                for part in runs
                if sum(math.dist(a, b) for a, b in zip(part, part[1:])) > 1e-6
            )
        scene["paths"] = result
        return self.commit(scene)

    def consolidate(self, gap=0.0, epsilon=0.6):
        if not self.selection:
            raise ValueError("请先选择需要整合的意象或线条")
        if (
            not math.isfinite(gap)
            or not 0 <= gap <= 20
            or not math.isfinite(epsilon)
            or not 0 <= epsilon <= 4
        ):
            raise ValueError("接点距离须为0–20，简化精度须为0–4")
        scene = copy.deepcopy(self.scene)
        pending = [copy.deepcopy(scene["paths"][i]) for i in sorted(self.selection)]
        merged = []

        def flip(path):
            commands = path["commands"]
            rev = [["M", *commands[-1][-2:]]]
            for j in range(len(commands) - 1, 0, -1):
                c = commands[j]
                end = commands[j - 1][-2:]
                rev.append(["C", *c[3:5], *c[1:3], *end] if c[0] == "C" else ["L", *end])
            path["commands"] = rev

        while pending:
            path = pending.pop(0)
            while pending:
                choices = []
                for i, other in enumerate(pending):
                    choices.extend(
                        (
                            math.dist(path["commands"][end][-2:], other["commands"][side][-2:]),
                            i,
                            end,
                            side,
                        )
                        for end in (-1, 0)
                        for side in (0, -1)
                    )
                distance, i, end, side = min(choices)
                if distance > gap:
                    break
                if end == 0:
                    flip(path)
                other = pending.pop(i)
                if side == -1:
                    flip(other)
                if distance > 1e-6:
                    path["commands"].append(["L", *other["commands"][0][-2:]])
                path["commands"].extend(other["commands"][1:])
            if epsilon > 0:
                path = self.polyline(path["label"], simplify(display_points(path), epsilon))
            merged.append(path)
        first = min(self.selection)
        output = []
        selected = set()
        for i, path in enumerate(scene["paths"]):
            if i == first:
                selected.update(range(len(output), len(output) + len(merged)))
                output.extend(merged)
            if i not in self.selection:
                output.append(path)
        scene["paths"] = output
        return self.commit(scene, selected)
