"""Align ordered glyph cells inside a tight rectangle rebuilt from current text flow."""
from __future__ import annotations

import copy
import math

from calibration_v2.artwork import bbox


def settings(value):
    if not isinstance(value,dict):raise ValueError('文字框内对齐设置无效')
    result={key:value.get(key,False) for key in ('center_x','center_y')}
    if any(type(v) is not bool for v in result.values()):raise ValueError('文字框内居中选项须为布尔值')
    if 'bounds' in value:
        box=value['bounds']
        if (not isinstance(box,(list,tuple)) or len(box)!=4 or
                any(type(v) not in (int,float) or not math.isfinite(v) for v in box) or
                box[2]<=box[0] or box[3]<=box[1]):raise ValueError('文字框须为有效矩形')
        result['bounds']=list(box)
    return result


def capture_bounds(work):
    from .lettering_size import cells_box
    return cells_box(work)


def align(base,value,flow):
    cfg=settings(value);frame=capture_bounds(base)
    cfg['bounds']=frame
    fw,fh=frame[2]-frame[0],frame[3]-frame[1]
    horizontal=flow.get('orientation','vertical')=='horizontal'
    glyphs={}
    for stroke in base['strokes']:
        if stroke['phase']=='text':glyphs.setdefault(stroke['char_index'],[]).extend(stroke['points'])
    glyph_boxes={i:list(g['cell_bounds']) for i,g in enumerate(base['glyphs'])}
    # Group by the existing row/column centers, including automatic arrangements.
    line_keys={};centers=[]
    for i,box in glyph_boxes.items():
        center=(box[1]+box[3])/2 if horizontal else (box[0]+box[2])/2
        key=next((c for c in centers if abs(c-center)<=.02),None)
        if key is None:key=center;centers.append(key)
        line_keys[i]=key
    lines={}
    for i,box in glyph_boxes.items():lines.setdefault(line_keys[i],[]).extend((box[:2],box[2:]))
    line_boxes={key:bbox(points) for key,points in lines.items()}
    result=copy.deepcopy(base)
    shifts={}
    for i in glyphs:
        line=line_boxes[line_keys[i]];dx=dy=0.
        if horizontal and cfg['center_x']:dx=frame[0]+(fw-(line[2]-line[0]))/2-line[0]
        if not horizontal and cfg['center_y']:dy=frame[1]+(fh-(line[3]-line[1]))/2-line[1]
        shifts[i]=(dx,dy)
    for stroke in result['strokes']:
        if stroke['phase']!='text':continue
        dx,dy=shifts[stroke['char_index']]
        points=[]
        for px,py in stroke['points']:
            tx=px+dx;ty=py+dy
            points.append([round(tx,6),round(ty,6)])
        stroke['points']=points
    for i,glyph in enumerate(result['glyphs']):
        dx,dy=shifts[i];b=glyph['cell_bounds']
        glyph['cell_bounds']=[b[0]+dx,b[1]+dy,b[2]+dx,b[3]+dy]
    result['text_frame_fit']=1.
    return result,cfg


def set_alignment(base,setup,previous,alignment,flow=None):
    from .manual_layout import apply_layout,layout_state
    from .text_flow import reflow,arrange,settings as flow_settings
    state=layout_state(previous)
    value=flow_settings(flow if flow is not None else state.get('text_flow'))
    state=arrange(base,setup,state,value)['manual_layout']
    bounds=capture_bounds(reflow(base,setup,value))
    cfg=settings(alignment);cfg['bounds']=bounds
    state['text_frame']=cfg
    state['text_flow']=value
    return apply_layout(base,setup,state)
