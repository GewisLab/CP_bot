"""Rearrange real ordered glyph trajectories without replacing or rotating glyphs."""
from __future__ import annotations

import copy
import math

from calibration_v2.artwork import bbox

DEFAULT = {'orientation': 'vertical', 'per_line': 0, 'center': False}


def settings(value=None):
    if value is None:return dict(DEFAULT)
    if not isinstance(value, dict):raise ValueError('文字排列设置须为对象')
    orientation=value.get('orientation','vertical');count=value.get('per_line',0);center=value.get('center',False)
    if orientation not in ('horizontal','vertical'):raise ValueError('文字排列须为横排或竖排')
    if type(count) is not int or not 0<=count<=64:raise ValueError('每行/列字数须为0–64的整数，0表示自动')
    if type(center) is not bool:raise ValueError('居中选项须为布尔值')
    return {'orientation':orientation,'per_line':count,'center':center}


def reflow(base,setup,value):
    from .lettering_size import cell_bounds
    flow=settings(value)
    if flow==DEFAULT:return base
    groups={}
    for stroke in base['strokes']:
        if stroke['phase']=='text':groups.setdefault(stroke['char_index'],[]).extend(stroke['points'])
    if sorted(groups)!=list(range(len(base['title']))):raise ValueError('文字轨迹缺字，无法排列')
    boxes={i:bbox(points) for i,points in groups.items()}
    old=bbox([p for points in groups.values() for p in points])
    cells=cell_bounds(base)
    cw=max(b[2]-b[0] for b in cells)
    ch=max(b[3]-b[1] for b in cells)
    gap=max(10.,setup.char_size*.16);px,py=cw+gap,ch+gap;n=len(groups)
    count=flow['per_line']
    pad=max(setup.inset,setup.edge_clearance,5.)
    aw,ah=setup.area_width-2*pad,setup.area_height-2*pad
    if min(aw,ah)<=0:raise ValueError('当前纸面留白过大，无法放置文字')
    horizontal=flow['orientation']=='horizontal'
    if not count:
        if horizontal:count=max(1,min(n,math.floor((aw+gap)/px)))
        else:
            # Recover the existing automatic column length from glyph centers.
            first=(boxes[0][0]+boxes[0][2])/2
            count=next((i for i in range(1,n) if abs((boxes[i][0]+boxes[i][2])/2-first)>.01),n)
    count=min(count,n)
    rows=math.ceil(n/count) if horizontal else count
    columns=count if horizontal else math.ceil(n/count)
    width=columns*cw+(columns-1)*gap;height=rows*ch+(rows-1)*gap
    fit=1.
    left=max(pad,(old[0]+old[2]-width)/2)
    top=max(pad,old[1])
    if width<=aw:left=min(left,setup.area_width-pad-width)
    if height<=ah:top=min(top,setup.area_height-pad-height)
    centers={}
    for i in range(n):
        if horizontal:
            row,col=divmod(i,count);line_length=min(count,n-row*count)
            shift=(columns-line_length)*px/2 if flow['center'] else 0.
            x=(col*px+cw/2+shift);y=row*py+ch/2
        else:
            col,row=divmod(i,count);line_length=min(count,n-col*count)
            shift=(rows-line_length)*py/2 if flow['center'] else 0.
            x=(columns-1-col)*px+cw/2;y=row*py+ch/2+shift
        centers[i]=(left+x*fit,top+y*fit)
    result=copy.deepcopy(base)
    for stroke in result['strokes']:
        if stroke['phase']!='text':continue
        i=stroke['char_index'];box=boxes[i];cx,cy=centers[i]
        gx,gy=(box[0]+box[2])/2,(box[1]+box[3])/2
        stroke['points']=[[round(cx+(p[0]-gx)*fit,6),round(cy+(p[1]-gy)*fit,6)] for p in stroke['points']]
    for i,glyph in enumerate(result['glyphs']):
        cx,cy=centers[i]
        glyph['cell_bounds']=[cx-cw*fit/2,cy-ch*fit/2,cx+cw*fit/2,cy+ch*fit/2]
    result['text_flow_scale']=fit
    return result


def arrange(base,setup,previous,value):
    from .manual_layout import apply_layout,layout_state
    state=layout_state(previous);state['text_flow']=settings(value)
    return apply_layout(base,setup,state)


def center_on_paper(base,setup,previous):
    from .manual_layout import apply_layout,drag_state,frame_bounds,layout_state
    state=layout_state(previous);work=apply_layout(base,setup,state);box=frame_bounds(work,'text')
    delta=(setup.area_width-box[0]-box[2])/2
    return apply_layout(base,setup,drag_state(base,state,'text','move',(delta,0.),setup))


def reset_positions(work):
    """Keep text direction/alignment while resetting the two drag transforms."""
    previous=work.get('manual_layout',{});result={'schema':'poetry-manual-layout/1'}
    if 'text_flow' in previous:result['text_flow']=settings(previous['text_flow'])
    if 'text_frame' in previous:result['text_frame']=copy.deepcopy(previous['text_frame'])
    return result if len(result)>1 else None
