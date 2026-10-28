"""Per-character occupied cells, in paper millimetres, through every layout transform."""
from __future__ import annotations

import copy
import math

from calibration_v2.artwork import bbox

MIN_CELL_MM=60.
POLICY='lettering-cell/60mm/1'


class LetteringSizeError(ValueError):
    pass


def cell_bounds(work):
    glyphs=work.get('glyphs',[])
    if not glyphs or any('cell_bounds' not in g for g in glyphs):
        raise LetteringSizeError('作品缺少逐字字格尺寸，请从原始构图重新排版后再执行')
    return [list(g['cell_bounds']) for g in glyphs]


def cells_box(work):
    return bbox([p for b in cell_bounds(work) for p in (b[:2],b[2:])])


def assessment(work):
    if drawing_only(work):
        return {'policy':POLICY,'basis':'no_lettering','applicable':False,'minimum_mm':[60.,60.],
                'min_actual_mm':None,'passed':True,'characters':[]}
    cells=cell_bounds(work);rows=[]
    for i,(glyph,box) in enumerate(zip(work['glyphs'],cells)):
        if len(box)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in box):
            raise LetteringSizeError('逐字字格尺寸无效，请重新排版')
        w,h=box[2]-box[0],box[3]-box[1]
        rows.append({'index':i,'char':glyph['char'],'width_mm':round(w,6),'height_mm':round(h,6),
                     'passed':min(w,h)>=MIN_CELL_MM-1e-5})
    return {'policy':POLICY,'basis':'occupied_character_cell','minimum_mm':[MIN_CELL_MM,MIN_CELL_MM],
            'min_actual_mm':[min(r['width_mm'] for r in rows),min(r['height_mm'] for r in rows)],
            'passed':all(r['passed'] for r in rows),'characters':rows}


def validate(work,setup=None):
    report=assessment(work)
    if not report['passed']:
        r=next(r for r in report['characters'] if not r['passed'])
        raise LetteringSizeError(f'第{r["index"]+1}字“{r["char"]}”字格为{r["width_mm"]:g}×{r["height_mm"]:g} mm；每字字格至少60×60 mm（6×6厘米），不能继续缩小')
    if setup is not None and not drawing_only(work):
        for box in cell_bounds(work):
            if box[0]<-1e-5 or box[1]<-1e-5 or box[2]>setup.area_width+1e-5 or box[3]>setup.area_height+1e-5:
                raise LetteringSizeError('文字字格超出纸面；每字须保留至少60×60 mm，请减少每行/列字数或调整位置')
    work['lettering_size']=report
    return report


def drawing_only(work):
    return (work.get('drawing_only') is True and work.get('scene',{}).get('schema')=='poetry-import-scene/1'
            and work.get('input')=='' and work.get('title')=='' and not work.get('glyphs')
            and bool(work.get('strokes')) and all(s.get('phase')=='painting' for s in work['strokes']))


def minimum_scale(work):
    cells=cell_bounds(work)
    return MIN_CELL_MM/min(min(b[2]-b[0],b[3]-b[1]) for b in cells)


def validate_requested_flow(text,setup,glyphs,flow):
    """Check occupied cells before a network request; no painting is fabricated."""
    from .poetry import layout_parameters,glyph_placements
    from .text_flow import reflow
    layout=layout_parameters(text,setup,glyphs);cells=[];rectangles=[]
    for i,char,_,_,cx,cy,_ in glyph_placements(text,layout):
        w,h=layout['dimensions'][i][:2];box=[cx-w/2,cy-h/2,cx+w/2,cy+h/2]
        cells.append({'char':char,'cell_bounds':box})
        rectangles.append({'phase':'text','char_index':i,'points':[box[:2],box[2:]]})
    return validate(reflow({'title':text,'glyphs':cells,'strokes':rectangles},setup,flow),setup)


def compose_saved(raw,scene,setup,graphics,manual=None):
    """Recover old undersized editor layouts without overwriting their source records."""
    from .poetry import compose
    try:return compose(raw,scene,setup,graphics,manual)
    except LetteringSizeError:
        if manual is None:raise
        state=copy.deepcopy(manual);state['text']={'offset_mm':[0.,0.],'scale':1.}
        state.pop('glyph_edits',None)
        if 'text_frame' in state:state['text_frame'].pop('bounds',None)
        message='旧布局低于60×60 mm或字框留白异常，已按当前排列恢复合规字格；原记录保留。'
        try:work=compose(raw,scene,setup,graphics,state)
        except LetteringSizeError:
            state.pop('text_flow',None)
            if 'text_frame' in state:state['text_frame'].pop('bounds',None)
            work=compose(raw,scene,setup,graphics,state)
            message='旧排列在当前纸面无法满足每字60×60 mm，已恢复合规自动竖排；原记录保留，可重新设置每行/列字数。'
        work['layout_recovery']={'message':message,'previous_manual_layout':copy.deepcopy(manual)}
        return work
