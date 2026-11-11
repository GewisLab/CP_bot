"""Per-character occupied cells, in paper millimetres, through every layout transform."""
from __future__ import annotations

import math

from calibration_v2.artwork import bbox

POLICY='lettering-cell/free/2'


class LetteringSizeError(ValueError):
    pass


def cell_bounds(work):
    glyphs=work.get('glyphs',[])
    if not glyphs or any('cell_bounds' not in g for g in glyphs):
        raise LetteringSizeError('作品缺少逐字字格尺寸，请从原始构图重新排版后再执行')
    return [list(g['cell_bounds']) for g in glyphs]


def cells_box(work):
    return bbox([p for b in cell_bounds(work) for p in (b[:2],b[2:])])


def assessment(work,setup=None):
    if drawing_only(work):
        return {'policy':POLICY,'basis':'no_lettering','applicable':False,'minimum_mm':None,
                'min_actual_mm':None,'passed':True,'outside_paper':False,'characters':[]}
    cells=cell_bounds(work);rows=[]
    paper=[setup.area_width,setup.area_height] if setup is not None else work.get('paper_mm')
    for i,(glyph,box) in enumerate(zip(work['glyphs'],cells)):
        if len(box)!=4 or any(type(v) not in (int,float) or not math.isfinite(v) for v in box):
            raise LetteringSizeError('逐字字格尺寸无效，请重新排版')
        w,h=box[2]-box[0],box[3]-box[1]
        outside=bool(paper and (box[0]<-1e-5 or box[1]<-1e-5 or box[2]>paper[0]+1e-5 or box[3]>paper[1]+1e-5))
        rows.append({'index':i,'char':glyph['char'],'width_mm':round(w,6),'height_mm':round(h,6),
                     'passed':w>0 and h>0,'outside_paper':outside})
    return {'policy':POLICY,'basis':'occupied_character_cell','minimum_mm':None,
            'min_actual_mm':[min(r['width_mm'] for r in rows),min(r['height_mm'] for r in rows)],
            'passed':all(r['passed'] for r in rows),'outside_paper':any(r['outside_paper'] for r in rows),'characters':rows}


def validate(work,setup=None):
    report=assessment(work,setup)
    if not report['passed']:
        r=next(r for r in report['characters'] if not r['passed'])
        raise LetteringSizeError(f'第{r["index"]+1}字“{r["char"]}”字格宽高须大于0')
    work['lettering_size']=report
    return report


def size_caption(work,setup=None):
    report=assessment(work,setup);mm=report['min_actual_mm']
    if mm is None:return '纯画作'
    box=cells_box(work)
    text=f'文字框 {box[2]-box[0]:g} × {box[3]-box[1]:g} mm · 最小字格 {mm[0]:g} × {mm[1]:g} mm'
    if report['outside_paper']:text+=' · 文字超出纸面'
    return text


def drawing_only(work):
    return (work.get('drawing_only') is True and work.get('scene',{}).get('schema')=='poetry-import-scene/1'
            and work.get('input')=='' and work.get('title')=='' and not work.get('glyphs')
            and bool(work.get('strokes')) and all(s.get('phase')=='painting' for s in work['strokes']))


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
    """Restore the user's saved size and position, including lettering off paper."""
    from .poetry import compose
    return compose(raw,scene,setup,graphics,manual)
