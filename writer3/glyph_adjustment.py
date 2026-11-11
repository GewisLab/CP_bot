"""Index-bound local glyph transforms; never change source stroke or point order."""
from __future__ import annotations

import copy
import math


def settings(value):
    if not isinstance(value,dict):raise ValueError('逐字调整须为对象')
    result={}
    for key,data in value.items():
        if not isinstance(key,str) or not key.isdigit() or str(int(key))!=key or not 0<=int(key)<64:
            raise ValueError('逐字调整索引须为0–63的整数编号')
        if not isinstance(data,dict):raise ValueError('单字调整格式无效')
        offset=data.get('offset_mm',[0.,0.]);scale=data.get('scale',1.)
        if (not isinstance(offset,(list,tuple)) or len(offset)!=2 or
                any(type(v) not in (int,float) or not math.isfinite(v) for v in offset) or
                type(scale) not in (int,float) or not math.isfinite(scale) or scale<=0):
            raise ValueError('单字位置须为有限数值，缩放须大于0')
        result[key]={'offset_mm':list(offset),'scale':scale}
    return result


def apply(work,value):
    edits=settings(value);result=copy.deepcopy(work)
    if any(int(k)>=len(result['glyphs']) for k in edits):raise ValueError('逐字调整编号超出当前正文')
    boxes=[g['cell_bounds'] for g in work['glyphs']]
    for stroke in result['strokes']:
        if stroke['phase']!='text':continue
        i=stroke['char_index'];edit=edits.get(str(i))
        if edit is None:continue
        b=boxes[i];s=edit['scale'];dx,dy=edit['offset_mm']
        stroke['points']=[[round(b[0]+dx+(p[0]-b[0])*s,6),round(b[1]+dy+(p[1]-b[1])*s,6)] for p in stroke['points']]
    for i,glyph in enumerate(result['glyphs']):
        edit=edits.get(str(i))
        if edit is None:continue
        b=boxes[i];s=edit['scale'];dx,dy=edit['offset_mm']
        glyph['cell_bounds']=[b[0]+dx,b[1]+dy,b[0]+dx+(b[2]-b[0])*s,b[1]+dy+(b[3]-b[1])*s]
    return result


def drag(base,value,index,mode,delta,setup):
    from .manual_layout import layout_state,prepare_layout
    state=layout_state(value)
    if type(index) is not int or not 0<=index<len(base['glyphs']):raise ValueError('请选择当前正文中的字')
    if mode not in ('move','resize') or len(delta)!=2 or any(not math.isfinite(v) for v in delta):raise ValueError('单字拖拽参数无效')
    without=copy.deepcopy(state);without.pop('glyph_edits',None)
    unedited,reference=prepare_layout(base,setup,without)
    b=unedited['glyphs'][index]['cell_bounds'];w,h=b[2]-b[0],b[3]-b[1]
    group=state['text'];g=group['scale'];off=group['offset_mm']
    edits=state.setdefault('glyph_edits',{});edit=edits.setdefault(str(index),{'offset_mm':[0.,0.],'scale':1.})
    left=reference[0]+off[0]+(b[0]+edit['offset_mm'][0]-reference[0])*g
    top=reference[1]+off[1]+(b[1]+edit['offset_mm'][1]-reference[1])*g
    if mode=='move':
        left+=delta[0];top+=delta[1]
        edit['offset_mm']=[(left-reference[0]-off[0])/g+reference[0]-b[0],
                           (top-reference[1]-off[1])/g+reference[1]-b[1]]
    else:
        gw,gh=w*g,h*g
        factor=edit['scale']+(gw*delta[0]+gh*delta[1])/(gw*gw+gh*gh)
        edit['scale']=max(factor,1e-6)
    return state


def reset(base,setup,value,index=None):
    from .manual_layout import layout_state,apply_layout
    state=layout_state(value)
    indices=range(len(base['glyphs'])) if index is None else (index,)
    edits=state.setdefault('glyph_edits',{})
    for i in indices:
        if type(i) is not int or not 0<=i<len(base['glyphs']):raise ValueError('请选择当前正文中的字')
        edits.pop(str(i),None)
    if not edits:state.pop('glyph_edits',None)
    return apply_layout(base,setup,state)
