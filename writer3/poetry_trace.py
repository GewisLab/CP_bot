"""Raster ink to single centerlines; no contour tracing or gap joining."""
from __future__ import annotations

import io
import math
import sys
from pathlib import Path

# Source and frozen builds use the same pinned morphology implementation.
_vendor = Path(__file__).resolve().parent.parent / '.vendor_v55'
if _vendor.exists() and str(_vendor) not in sys.path:
    sys.path.insert(0, str(_vendor))

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from skimage.morphology import skeletonize


def simplify(points, tolerance):
    """Iterative RDP, with a true point-to-segment distance bound."""
    if len(points) < 3:
        return points
    pts = np.asarray(points, dtype=float)
    keep = {0, len(points)-1}
    stack = [(0, len(points)-1)]
    while stack:
        first, last = stack.pop()
        if last-first < 2:
            continue
        a, b = pts[first], pts[last]
        delta = b-a
        length = float(delta @ delta)
        middle = pts[first+1:last]
        t = np.clip((middle-a) @ delta / length, 0, 1) if length else np.zeros(len(middle))
        distances = np.linalg.norm(middle-(a+t[:, None]*delta), axis=1)
        i = int(np.argmax(distances))
        if distances[i] > tolerance:
            index = first+1+i
            keep.add(index)
            stack.extend(((first, index), (index, last)))
    return [points[i] for i in sorted(keep)]


def trace_graph(mask):
    """Consume each undirected skeleton edge once, including closed cycles.

    Suppress diagonal shortcuts when an orthogonal connection exists. Otherwise
    a three-pixel right angle incorrectly becomes a triangle and extra branch.
    """
    pixels = set(map(tuple, np.argwhere(mask)))
    graph = {}
    for y, x in sorted(pixels):
        adjacent = []
        for dy, dx in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
            other = (y+dy, x+dx)
            if other not in pixels:
                continue
            if dy and dx and ((y, x+dx) in pixels or (y+dy, x) in pixels):
                continue
            adjacent.append(other)
        graph[(y,x)] = sorted(adjacent)
    seen = set()
    lines = []
    def edge(a, b):
        return (min(a,b), max(a,b))
    def walk(start, neighbor):
        line = [start, neighbor]
        seen.add(edge(start,neighbor))
        previous, current = start, neighbor
        while len(graph[current]) == 2 and current != start:
            following = next(p for p in graph[current] if p != previous)
            if edge(current,following) in seen:
                break
            seen.add(edge(current,following))
            line.append(following)
            previous, current = current, following
        lines.append([[float(x),float(y)] for y,x in line])
    nodes = [p for p in graph if len(graph[p]) != 2]
    for p in nodes:
        if not graph[p]:
            # Preserve isolated ink as a subpixel mark, rather than deleting eyes.
            lines.append([[float(p[1])-.2,float(p[0])],[float(p[1])+.2,float(p[0])]])
        for q in graph[p]:
            if edge(p,q) not in seen:
                walk(p,q)
    for p in graph:
        for q in graph[p]:
            if edge(p,q) not in seen:
                walk(p,q)
    return lines, {'skeleton_pixels':len(pixels), 'graph_edges':len(seen),
                   'endpoints':sum(len(v)==1 for v in graph.values()),
                   'junctions':sum(len(v)>2 for v in graph.values()),
                   'components':int(ndimage.label(mask,np.ones((3,3)))[1]),
                   'isolated_marks':sum(not v for v in graph.values())}


def join_touching_lines(lines):
    """Reduce pen lifts at exact existing junctions, without adding any edge."""
    ends={}
    for i,line in enumerate(lines):
        for p in (line[0],line[-1]):ends.setdefault(tuple(p),set()).add(i)
    remaining=set(range(len(lines)));joined=[]
    while remaining:
        index=min(remaining);remaining.remove(index);line=list(lines[index])
        for reverse in (False,True):
            if reverse:line.reverse()
            while True:
                choices=ends.get(tuple(line[-1]),set()) & remaining
                if not choices:break
                def score(i):
                    part=lines[i] if lines[i][0]==line[-1] else list(reversed(lines[i]))
                    a,b,c=line[-2],line[-1],part[1]
                    norm=math.dist(a,b)*math.dist(b,c)
                    return sum((b[k]-a[k])*(c[k]-b[k]) for k in (0,1))/norm if norm else -2
                index=max(sorted(choices),key=score);remaining.remove(index)
                part=lines[index] if lines[index][0]==line[-1] else list(reversed(lines[index]))
                line.extend(part[1:])
        joined.append(line)
    return joined


def prune_terminal_spurs(mask,maximum_pixels):
    """Trim only subscale terminal twigs; retain isolated marks and all cycles."""
    result=mask.copy();removed=0;branches=0;longest=0.
    for _ in range(3):
        lines,_=trace_graph(result);degrees={}
        for line in lines:
            for p in (line[0],line[-1]):degrees[tuple(p)]=degrees.get(tuple(p),0)+1
        changed=False
        for line in lines:
            first,last=degrees[tuple(line[0])],degrees[tuple(line[-1])]
            if first==1 and last>=3:part=line[:-1]
            elif last==1 and first>=3:part=line[1:]
            else:continue
            length=sum(math.dist(a,b) for a,b in zip(line,line[1:]))
            if length>=maximum_pixels:continue
            for x,y in part:
                if x.is_integer() and y.is_integer() and result[int(y),int(x)]:
                    result[int(y),int(x)]=False;removed+=1;changed=True
            branches+=1;longest=max(longest,length)
        if not changed:break
    return result,{'removed_terminal_spurs':branches,'removed_skeleton_pixels':removed,'longest_removed_spur_pixels':longest}


def trace_image(data, poem, context=None, paper_scale=.25, tolerance_mm=.15, threshold=180, placement_rects=None, minimum_detail_mm=None):
    if not 0 < tolerance_mm <= .15 or not .01 <= paper_scale <= 1:
        raise ValueError('转换比例或简化误差无效')
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.width*source.height > 16_000_000:
                raise ValueError('画稿超过1600万像素')
            rgba=source.convert('RGBA')
            background=Image.new('RGBA',rgba.size,'white');background.alpha_composite(rgba)
            image=background.convert('L')
    except (OSError, Image.DecompressionBombError):
        raise ValueError('图像服务返回的画稿无法解码') from None
    if max(image.size)>2048:
        image.thumbnail((2048,2048),Image.Resampling.LANCZOS)
    ink=np.asarray(image)<threshold
    skeleton=skeletonize(ink,method='zhang')
    width,height=image.size
    canvas=(1000,1800) if context else (1000,600)
    factor=min((canvas[0]-50)/max(1,width-1),(canvas[1]-50)/max(1,height-1))
    offset=((canvas[0]-(width-1)*factor)/2,(canvas[1]-(height-1)*factor)/2)
    source_ink_bounds=None;target_bounds=None
    if placement_rects is not None:
        if not placement_rects:raise ValueError('题字之外没有足够的完整配画区域，请调整排版')
        pixels=np.argwhere(ink)
        if not len(pixels):raise ValueError('画稿没有可转换的黑色笔迹')
        y0,x0=map(int,pixels.min(axis=0));y1,x1=map(int,pixels.max(axis=0))
        source_ink_bounds=[int(x0),int(y0),int(x1),int(y1)]
        target_bounds=max(placement_rects,key=lambda r:min((r[2]-r[0])/max(1,x1-x0),(r[3]-r[1])/max(1,y1-y0)))
        factor=min((target_bounds[2]-target_bounds[0])/max(1,x1-x0),(target_bounds[3]-target_bounds[1])/max(1,y1-y0))
        offset=((target_bounds[0]+target_bounds[2]-(x0+x1)*factor)/2,
                (target_bounds[1]+target_bounds[3]-(y0+y1)*factor)/2)
    preprocessing={'removed_terminal_spurs':0,'removed_skeleton_pixels':0,'longest_removed_spur_pixels':0.}
    if minimum_detail_mm is not None:
        if not .3<=minimum_detail_mm<=5:raise ValueError('配画最小细节须为0.3–5 mm')
        skeleton,preprocessing=prune_terminal_spurs(skeleton,minimum_detail_mm/(factor*paper_scale))
    lines, topology=trace_graph(skeleton)
    original_chains=len(lines);lines=join_touching_lines(lines)
    paths=[]
    deviations=[]
    for index,line in enumerate(lines):
        reduced=simplify(line,tolerance_mm/(paper_scale*factor))
        # RDP of a closed loop must never collapse it into a zero length stroke.
        if reduced[0]==reduced[-1] and len(reduced)<4:
            reduced=line
        vertices=np.asarray(reduced,dtype=float);a=vertices[:-1];delta=vertices[1:]-a
        length=np.sum(delta*delta,axis=1)
        for start in range(0,len(line),128):
            sample=np.asarray(line[start:start+128],dtype=float)
            t=np.clip(np.sum((sample[:,None,:]-a)*delta,axis=2)/np.maximum(length,1e-20),0,1)
            distance=np.linalg.norm(sample[:,None,:]-(a+t[:,:,None]*delta),axis=2).min(axis=1)
            deviations.extend(distance*factor*paper_scale)
        points=[[round(offset[0]+x*factor,5),round(offset[1]+y*factor,5)] for x,y in reduced]
        paths.append({'label':f'画稿中心线/{index+1}','commands':[['M',*points[0]],*[['L',*p] for p in points[1:]]]})
    # Split long polylines at an existing vertex, never remove or join geometry.
    split=[]
    for path in paths:
        pts=[c[1:] for c in path['commands']]
        for start in range(0,len(pts)-1,199):
            part=pts[start:start+200]
            split.append({'label':path['label'],'commands':[['M',*part[0]],*[['L',*p] for p in part[1:]]]})
    scene={'schema':'poetry-scene/2' if context else 'poetry-scene/1','poem':poem,
           'description':'由白描画稿提取的单线中心轨迹；文字由本地字库独立生成。','paths':split}
    rendering=Image.new('L',canvas,'white');draw=ImageDraw.Draw(rendering)
    for path in split:
        draw.line([tuple(c[1:]) for c in path['commands']],fill=0,width=1)
    png=io.BytesIO();rendering.save(png,format='PNG')
    # Analytical geometry error excludes the extra quantization of a raster
    # preview. This bound describes retained skeleton geometry after the
    # separately reported subscale terminal-spur cleanup.
    p95=float(np.percentile(deviations,95)) if deviations else 0.
    max_deviation=float(max(deviations)) if deviations else 0.
    report={'algorithm':'skimage-zhang-centerline/1','threshold':threshold,'source_size':list(image.size),
            'canvas':list(canvas),'scale':factor,'offset':list(offset),'paper_scale':paper_scale,
            'tolerance_mm':tolerance_mm,'p95_deviation_mm':round(p95,4),
            'distance_metric':'retained_skeleton_points_to_simplified_segments_mm',
            'max_raster_deviation_mm':round(max_deviation,4),'topology':topology,
            'paths':len(split),'commands':sum(len(p['commands']) for p in split),
            'ink_fraction':round(float(ink.mean()),5),'deleted_components':0,'joined_gaps':0,
            'graph_chains_before_join':original_chains,'joined_touching_chains':original_chains-len(lines),
            'source_ink_bounds':source_ink_bounds,'target_bounds':target_bounds,
            'minimum_detail_mm':minimum_detail_mm,'preprocessing':preprocessing}
    return scene,report,png.getvalue()
