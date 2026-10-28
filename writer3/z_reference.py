"""Human-confirmed top reference. No motion, sensor emulation or G92 writes."""
from __future__ import annotations

import json
import math
from dataclasses import asdict,dataclass
from pathlib import Path

CONTACT_DEPTH=4.1
PRESS_MIN=4.2
PRESS_MAX=4.6


@dataclass
class ZReference:
    active: bool=False
    top_z: float | None=None
    down_sign: int=1
    lift_depth: float=.5
    write_depth: float=4.2
    frame: str=''
    wco: list | None=None
    generation: str=''
    confirmed: bool=False

    def invalidate(self):
        self.confirmed=False

    def record(self,state,generation,down_sign,human_confirmed=False):
        if not human_confirmed:raise ValueError('请先目视确认顶部位置；无传感器不能自动识别到顶')
        if not state.get('ready') or state.get('status')!='Idle' or state.get('xyz') is None or state.get('wco') is None:
            raise ValueError('先连接并等待机器空闲，再记录顶部参考')
        if down_sign not in (-1,1):raise ValueError('请选择向纸面下降对应Z+或Z−')
        self.top_z=float(state['xyz'][2]);self.down_sign=down_sign
        self.frame=state['frame'];self.wco=list(state['wco']);self.generation=generation
        self.active=True;self.confirmed=True

    def require(self,state,generation):
        if not self.confirmed or self.top_z is None or self.generation!=generation:
            raise ValueError('本次连接尚未确认Z顶部参考，请重新目视定位并记录')
        if not state.get('ready') or state.get('status')!='Idle':raise ValueError('机器未连接或未空闲')
        if state.get('frame')!=self.frame or state.get('wco') is None or self.wco is None or max(abs(a-b) for a,b in zip(state['wco'],self.wco))>=.002:
            raise ValueError('工作坐标已变，Z顶部参考失效，请重新记录')

    def coordinate(self,depth):
        if self.top_z is None:raise ValueError('尚未记录Z顶部参考')
        if not math.isfinite(depth) or not 0<=depth<=PRESS_MAX:
            raise ValueError('下降深度须在0–4.6 mm内')
        return round(self.top_z+self.down_sign*depth,3)

    def depth(self,coordinate):
        if self.top_z is None or not math.isfinite(coordinate):raise ValueError('Z参考或高度无效')
        return round((coordinate-self.top_z)*self.down_sign,3)

    def coordinate_from_bottom(self,height):
        if not math.isfinite(height) or not 0<=height<=4.55:raise ValueError('距机械底部的高度须为0–4.55 mm')
        return self.coordinate(round(PRESS_MAX-height,3))

    def height(self,coordinate):
        return round(PRESS_MAX-self.depth(coordinate),3)

    def set_depths(self,lift,writing):
        if not all(math.isfinite(v) for v in (lift,writing)) or not .05<=lift<=CONTACT_DEPTH-.1:
            raise ValueError('抬笔深度须为0.05–4.0 mm，避免每笔反复顶到机械止挡')
        if not (abs(writing-CONTACT_DEPTH)<.0001 or PRESS_MIN<=writing<=PRESS_MAX):
            raise ValueError('接触试验用4.1 mm，正常压笔须在4.2–4.6 mm内')
        self.lift_depth=lift;self.write_depth=writing

    def check_heights(self,up,down,state,generation):
        if not self.active:return
        self.require(state,generation)
        self.check_height_values(up,down)

    def check_height_values(self,up,down):
        if not self.active:return
        if up is None or down is None:raise ValueError('请按顶部参考应用抬笔和落笔深度')
        lift,write=self.depth(up),self.depth(down)
        contact=abs(write-CONTACT_DEPTH)<=.0001
        pressure=PRESS_MIN-.0001<=write<=PRESS_MAX+.0001
        if not .05<=lift<=CONTACT_DEPTH-.1 or not (contact or pressure):
            raise ValueError('高度超出顶部参考范围：接触为4.1 mm，压笔为4.2–4.6 mm；抬笔须离开机械顶端')

    def check_ink_heights(self,up,ink,state,generation):
        self.require(state,generation)
        self.check_ink_values(up,ink)

    def check_ink_values(self,up,ink):
        if up is None or ink is None:raise ValueError('先设置安全抬笔Z和墨盒接触高度')
        lift,depth=self.depth(up),self.depth(ink)
        if not .05<=lift<=CONTACT_DEPTH-.1 or not lift+.05-1e-9<=depth<=PRESS_MAX:
            raise ValueError('墨盒接触高度须低于安全抬笔至少0.05mm，且距顶部向下不超过4.6mm')

    def save(self,path):
        value=asdict(self);value.pop('generation');value.pop('confirmed');value['schema']='writer-z-reference/1'
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
        temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8');temp.replace(path)

    @classmethod
    def load(cls,path):
        value=json.loads(Path(path).read_text(encoding='utf-8'))
        if value.pop('schema',None)!='writer-z-reference/1':raise ValueError('Z顶部参考文件格式不符')
        result=cls(**value)
        if result.top_z is not None and not math.isfinite(result.top_z):raise ValueError('保存的Z顶部无效')
        result.set_depths(result.lift_depth,result.write_depth)
        if result.down_sign not in (-1,1):raise ValueError('保存的Z方向无效')
        return result
