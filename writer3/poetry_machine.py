"""Painting detail at paper scale; this is a trial setting, not calibration."""
from __future__ import annotations

import math
from .poetry import flatten_path

DEFAULT_DETAIL_MM=1.2


def detail_value(value):
    if isinstance(value,bool):raise ValueError('配画最小细节须为0.3–5 mm')
    try:value=float(value)
    except (TypeError,ValueError):raise ValueError('配画最小细节须为0.3–5 mm') from None
    if not math.isfinite(value) or not .3<=value<=5:raise ValueError('配画最小细节须为0.3–5 mm')
    return value


def machine_issues(scene,paper_scale,detail_mm):
    """Check whole strokes and sustained close parallel lines, never glyphs."""
    detail_mm=detail_value(detail_mm)
    lines=[[[x*paper_scale,y*paper_scale] for x,y in flatten_path(path['commands'],paper_scale)] for path in scene['paths']]
    issues=[];short=[];small=[];segments=[]
    for i,line in enumerate(lines):
        length=sum(math.dist(a,b) for a,b in zip(line,line[1:]))
        if length<detail_mm:short.append(i)
        if math.dist(line[0],line[-1])<.05 and min(max(p[k] for p in line)-min(p[k] for p in line) for k in (0,1))<detail_mm:
            small.append(i)
        # Straight portions only: close curves are checked by the visual stage.
        for a,b in zip(line,line[1:]):
            distance=math.dist(a,b)
            if distance>=detail_mm*2:
                segments.append((i,a,b,distance))
    def add(code,message,paths):
        if paths:issues.append({'code':code,'source':'artwork','severity':'warning','message':message,'paths':sorted(set(paths)),'bounds':None})
    add('subscale_strokes',f'配画有短于{detail_mm:g} mm的独立笔迹；请省去无效碎笔，必要眼喙改为较大的点睛笔。',short)
    add('subscale_contours',f'配画有窄于{detail_mm:g} mm的闭合小形；请放大或省去装饰细节。',small)
    close=set()
    if len(segments)>2000:
        add('machine_complexity','直线片段过多，请重新精简配画后再检查间距。',range(len(lines)))
    for pos,(i,a,b,length) in enumerate(segments if len(segments)<=2000 else []):
        ux,uy=(b[0]-a[0])/length,(b[1]-a[1])/length
        for j,c,d,other_length in segments[pos+1:]:
            if i==j:continue
            vx,vy=(d[0]-c[0])/other_length,(d[1]-c[1])/other_length
            if abs(ux*vx+uy*vy)<.995:continue
            # Both endpoints on the same side excludes meaningful crossings.
            distances=[ux*(p[1]-a[1])-uy*(p[0]-a[0]) for p in (c,d)]
            if distances[0]*distances[1]<=0 or not .05<min(map(abs,distances))<detail_mm:continue
            projected=sorted((ux*(p[0]-a[0])+uy*(p[1]-a[1]) for p in (c,d)))
            if min(length,projected[1])-max(0,projected[0])>=detail_mm*2:close.update((i,j))
    add('subscale_spacing',f'配画存在长段相邻线间距小于{detail_mm:g} mm；请省去重描或拉开线距。',close)
    return issues,{'checked':True,'minimum_detail_mm':detail_mm,'paper_scale_mm_per_unit':paper_scale,
                   'short_strokes':len(short),'small_closed_shapes':len(small),'close_parallel_paths':len(close),
                   'spacing_checked':len(segments)<=2000,'physical_calibration_verified':False}


def check_machine_quality(quality,scene,context,detail_mm):
    scale=(context or {}).get('paper_scale')
    if scale is None:
        quality['machine']={'checked':False,'minimum_detail_mm':detail_mm,'reason':'未提供纸面比例，不能核验毫米细节'}
        quality['passed']=not quality['issues']
        return quality
    issues,metrics=machine_issues(scene,scale,detail_mm)
    quality['issues'].extend(issues);quality['machine']=metrics
    quality['passed']=not quality['issues']
    return quality


def image_regions(context,plan):
    """Whole-image placement candidates that are strictly outside title boxes."""
    if not context or not context.get('text_regions'):return None
    width,height=context['canvas'];edge=25
    boxes=[r['keepout'] for r in context['text_regions']]
    objects=[o['bounds'] for o in plan['objects']]
    planned=[min(b[0] for b in objects),min(b[1] for b in objects),max(b[2] for b in objects),max(b[3] for b in objects)]
    candidates=[planned,[edge,edge,min(b[0] for b in boxes)-edge,height-edge],
                [edge,max(b[3] for b in boxes)+edge,width-edge,height-edge]]
    return [r for r in candidates if r[2]-r[0]>=250 and r[3]-r[1]>=100 and
            all(r[2]<b[0] or b[2]<r[0] or r[3]<b[1] or b[3]<r[1] for b in boxes)]
