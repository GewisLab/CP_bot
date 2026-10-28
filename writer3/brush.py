"""Three brush heights above mechanical bottom, with legacy settings migration."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, asdict
from typing import ClassVar
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass
class BrushProfile:
    low_height: float | None = None
    middle_height: float | None = None
    high_height: float | None = None
    max_slope: ClassVar[float] = .5

    @property
    def configured(self):
        return all(v is not None for v in (self.low_height,self.middle_height,self.high_height))

    def payload(self):
        return {'schema':'brush-profile/2',**asdict(self)}

    def validate(self):
        values=(self.low_height,self.middle_height,self.high_height)
        if not all(number(v) and 0<=v<=4.55 for v in values):
            raise ValueError('请设置低、中、高三档高度，均须为距底部0–4.55 mm的有限数字')
        if not self.low_height<self.middle_height<self.high_height:
            raise ValueError('三档高度须满足：低档 < 中档 < 高档')
        return self

    @property
    def fingerprint(self):
        self.validate()
        return digest(self.payload())

    def height_for_ratio(self,ratio):
        self.validate()
        if not number(ratio):raise ValueError('笔锋提按比例无效')
        if ratio<=1:
            weight=min(1.,max(0.,(ratio-.42)/.58))
            return self.high_height+(self.middle_height-self.high_height)*weight
        weight=min(1.,(ratio-1)/.12)
        return self.middle_height+(self.low_height-self.middle_height)*weight

    def require(self,setup,reference,state,generation):
        self.validate()
        reference.require(state,generation)
        if reference.lift_mm-self.high_height<.05-1e-9:
            raise ValueError('抬笔高度须比笔锋高档高度至少高0.05 mm')

    def save(self,path):
        self.validate()
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.payload(),ensure_ascii=False,indent=2),encoding='utf-8')
        temp.replace(path)

    @classmethod
    def load(cls,path):
        if not Path(path).exists():return cls()
        data=json.loads(Path(path).read_text(encoding='utf-8'))
        schema=data.pop('schema',None)
        if schema=='brush-profile/1':
            samples=data.get('samples')
            if not isinstance(samples,list) or len(samples)!=3:
                raise ValueError('旧笔锋设置缺少三档高度')
            return cls(low_height=samples[2][0],middle_height=samples[1][0],high_height=samples[0][0]).validate()
        if schema!='brush-profile/2':raise ValueError('笔锋设置文件版本不符')
        return cls(**data).validate()


def widths_at(points, samples, limit=.3, message=None):
    """Interpolate normalized arc-length widths onto the exact XY sample list.

    Text strokes use the 0.3 cell-relative cap.  Painting strokes pass an
    explicit canvas-unit limit (20) so the same interpolation serves both.
    """
    if not isinstance(samples, list) or not 2 <= len(samples) <= 32:
        raise ValueError('每笔需要2–32个笔宽控制点')
    last = -1.
    for sample in samples:
        if (not isinstance(sample, list) or len(sample) != 2 or not all(number(v) for v in sample)
            or not last < sample[0] <= 1 or sample[1] <= 0 or sample[1] > limit):
            raise ValueError(message or ('笔宽控制点须按弧长递增，宽度为字格比例(0,0.3]' if limit == .3
                                         else f'笔宽控制点须按弧长递增，宽度为(0,{limit:g}]'))
        last = sample[0]
    if samples[0][0] != 0 or samples[-1][0] != 1:
        raise ValueError('笔宽必须覆盖起笔至收笔')
    lengths = [0.]
    for a, b in zip(points, points[1:]):
        lengths.append(lengths[-1]+math.dist(a, b))
    if lengths[-1] <= 0:
        raise ValueError('零长度提按笔画')
    result = []
    j = 0
    for d in lengths:
        t = d/lengths[-1]
        while j < len(samples)-2 and t > samples[j+1][0]:
            j += 1
        a, b = samples[j:j+2]
        result.append(a[1]+(b[1]-a[1])*(t-a[0])/(b[0]-a[0]))
    return result


def ink_bounds(points, widths):
    if len(points) != len(widths):
        raise ValueError('笔宽与轨迹点数量不一致')
    return [min(p[0]-w/2 for p, w in zip(points, widths)),
        min(p[1]-w/2 for p, w in zip(points, widths)),
        max(p[0]+w/2 for p, w in zip(points, widths)),
        max(p[1]+w/2 for p, w in zip(points, widths))]
