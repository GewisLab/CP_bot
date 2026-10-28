"""Adapt the original Moxing AI 2.0 square vector scene to workbench candidates."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import time
import uuid

from . import moxing2_engine as engine
from .poetry import poem_text, validate_scene
from .poetry_machine import check_machine_quality, detail_value
from .poetry_quality import inspect_scene
from .text_v42 import overlap_with_new

PROMPT_VERSION = 'moxing-ai/2.0.0'
COMPLEXITIES = ('简练', '标准', '细致')
TRANSFORM = {'scale': .55, 'translate': [225, 25], 'source_canvas': [1000, 1000],
             'target_canvas': [1000, 600], 'preserve_aspect_ratio': True}


def scene_fingerprint(scene):
    return hashlib.sha256(json.dumps(scene, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode('utf-8')).hexdigest()


def convert_scene(source, text):
    """Keep stroke order and exact curves: Q -> cubic, Z -> closing line."""
    engine.validate_scene(source)
    paths = []
    for stroke in source['strokes']:
        tokens = re.findall(r'[MLQCZ]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?', stroke['d'])
        commands = []; i = 0; current = start = None
        while i < len(tokens):
            op = tokens[i]; i += 1
            n = {'M': 2, 'L': 2, 'Q': 4, 'C': 6, 'Z': 0}[op]
            values = list(map(float, tokens[i:i+n])); i += n
            if op == 'Z':
                values = list(start); op = 'L'
            elif op == 'Q':
                q = values[:2]; end = values[2:]
                values = [current[k]+2*(q[k]-current[k])/3 for k in (0, 1)] + [end[k]+2*(q[k]-end[k])/3 for k in (0, 1)] + end
                op = 'C'
            if op == 'M': start = tuple(values)
            current = tuple(values[-2:])
            mapped = [v*.55 + (225 if k % 2 == 0 else 25) for k, v in enumerate(values)]
            commands.append([op, *mapped])
        paths.append({'label': stroke['name'], 'commands': commands})
    scene = {'schema': 'poetry-scene/1', 'poem': text,
             'description': source['concept'] or source['title'], 'paths': paths}
    validate_scene(scene, text)
    return scene


class WorkbenchClient:
    def __init__(self, settings, transport, session):
        self.settings = settings; self.transport = transport; self.session = session

    def request(self, system, prompt, schema):
        messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': prompt}]
        return self.session.call('墨行 AI 2.0 矢量生图',
                                 lambda left: self.transport(self.settings, messages, left))


def generate(raw, settings, cancel=None, progress=None, budget=1200, transport=None,
             previous_scene=None, instruction=None, avoid_scene=None, design_context=None,
             previous_report=None, detail_mm=1.2, complexity='标准'):
    from .poetry_ai import _request
    from .poetry_workflow import Session
    if type(budget) not in (int, float) or not math.isfinite(budget) or not 0 < budget <= 1200:
        raise ValueError('生成预算须大于0且不超过1200秒')
    if complexity not in COMPLEXITIES: raise ValueError('墨行生图细节须为简练、标准或细致')
    text = poem_text(raw); settings.endpoint(); detail_mm = detail_value(detail_mm)
    if design_context is not None and (design_context.get('poem') != text or design_context.get('scene_schema') != 'poetry-scene/1'):
        raise ValueError('墨行方案需要本次诗句的下方配画框')
    previous = None
    if previous_scene is not None:
        validate_scene(previous_scene, text)
        if not isinstance(instruction, str) or not 1 <= len(instruction.strip()) <= 2000:
            raise ValueError('请填写1–2000字修改要求')
        source = (previous_report or {}).get('moxing_scene')
        if not source or (previous_report or {}).get('prompt_version') != PROMPT_VERSION:
            raise ValueError('墨行方案修订需要原始墨行配画；请先用墨行 AI 2.0 生成候选，或切回原方案修改')
        if convert_scene(source, text) != previous_scene:
            raise ValueError('原始墨行配画与当前候选不一致，请重新生成候选')
        previous = copy.deepcopy(source)
        instruction = instruction.strip()
    elif instruction:
        raise ValueError('全新生成不能携带修改要求')
    if avoid_scene is not None: validate_scene(avoid_scene, text)
    if transport is None and settings.auth_mode == 'codex_cli':
        from .codex_provider import CodexTransport
        transport = CodexTransport(cancel)
    session = Session(budget, cancel, progress, [settings.api_key])
    session.left()
    client = WorkbenchClient(settings, transport or _request, session)
    # The source prompt and its single format-repair flow stay unchanged.
    source = engine.design(client, text, instruction or '', complexity, previous,
                           progress or (lambda message: None))
    session.left()
    scene = convert_scene(source, text)
    quality = inspect_scene(scene)
    for issue in quality['issues']:
        if issue['code'] == 'duplicate': issue['severity'] = 'blocking'
    overlap = overlap_with_new(scene, avoid_scene) if previous is None else None
    if overlap is not None and overlap >= .7:
        quality['issues'].append({'code': 'recycled', 'severity': 'blocking', 'source': 'artwork',
                                 'message': '新画复用旧画至少70%的路径，请重新生成', 'paths': [], 'bounds': None})
    quality['adoptable'] = not any(i['severity'] == 'blocking' for i in quality['issues'])
    check_machine_quality(quality, scene, design_context, detail_mm)
    quality['passed'] = not quality['issues']
    session.left()
    report = {'mode': 'online_ai_revision' if previous is not None else 'online_ai',
              'generation_mode': 'moxing2', 'model': settings.model, 'prompt_version': PROMPT_VERSION,
              'strategy_source': '墨行 AI 2.0.0', 'request_id': uuid.uuid4().hex,
              'old_scene_sent': previous is not None, 'revision_instruction': instruction or '',
              'composition_mode': 'stacked_legacy', 'text_regions_sent': 0,
              'complexity': complexity, 'moxing_scene': source, 'coordinate_transform': copy.deepcopy(TRANSFORM),
              'scene_sha256': scene_fingerprint(scene),
              'brush_parameters': {'source_retained': True, 'applied_to_machine': False,
                                   'notice': '原始pressure/speed保存在moxing_scene；配画执行沿用工作台已标定的恒高与速度。'},
              'old_scene_overlap': overlap, 'minimum_detail_mm': detail_mm,
              'quality': quality, 'calls': session.calls, 'attempts': len(session.calls),
              'ai_seconds': round(time.monotonic()-session.start, 3), 'deadline_seconds': budget,
              'within_budget': True, 'artistic_acceptance': False, 'hardware_executed': False}
    return scene, report
