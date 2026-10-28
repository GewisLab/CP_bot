"""Rebuild lettering in the displayed frame, retaining the painting's placement."""
import copy

from .poetry import compose
from .manual_layout import layout_state,prepare_layout,frame_bounds,group_bounds
from .lettering_size import cells_box,minimum_scale,LetteringSizeError


def replace_font(work,setup,graphics):
    if not work.get('glyphs'):return None
    base=compose(work['input'],work['scene'],setup,graphics)
    state=layout_state(work.get('manual_layout'))
    prepared,reference=prepare_layout(base,setup,state)
    before=frame_bounds(work,'text');after=cells_box(prepared)
    width,height=after[2]-after[0],after[3]-after[1]
    scale=max(min((before[2]-before[0])/width,(before[3]-before[1])/height),minimum_scale(prepared))
    if width*scale>setup.area_width+1e-5 or height*scale>setup.area_height+1e-5:
        raise LetteringSizeError('当前文字框放不下所选字体，请先调整纸面或文字排列')
    left=min(max(0.,(before[0]+before[2]-width*scale)/2),setup.area_width-width*scale)
    top=min(max(0.,(before[1]+before[3]-height*scale)/2),setup.area_height-height*scale)
    state['text']={'scale':scale,'offset_mm':[left-reference[0]-(after[0]-reference[0])*scale,
                                            top-reference[1]-(after[1]-reference[1])*scale]}
    previous_painting=group_bounds(work,'painting');new_painting=group_bounds(base,'painting')
    pw,ph=new_painting[2]-new_painting[0],new_painting[3]-new_painting[1]
    factor=(previous_painting[2]-previous_painting[0])/pw if pw>1e-9 else (previous_painting[3]-previous_painting[1])/ph
    state['painting']={'scale':factor,'offset_mm':[previous_painting[0]-new_painting[0],
                                                  previous_painting[1]-new_painting[1]]}
    result=compose(work['input'],work['scene'],setup,graphics,state)
    result['generation']=copy.deepcopy(work.get('generation',{}))
    result['generation']['font_replacement']={'previous_source':work['glyph_source'],
                                             'current_source':result['glyph_source'],'painting_regenerated':False}
    result['generation']['glyph_source']=result['glyph_source']
    return result
