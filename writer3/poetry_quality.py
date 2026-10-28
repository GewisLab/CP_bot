"""Evidence-based geometric checks. They are not an aesthetic score."""
from __future__ import annotations

import math
from collections import defaultdict
from .poetry import flatten_path,validate_scene,validate_composition


def inspect_scene(scene,context=None,ownership=None,plan=None):
    issues=[]
    def issue(code,message,paths=(),severity='warning',bounds=None):
        issues.append({'code':code,'message':message,'paths':list(paths),'severity':severity,'bounds':bounds})
    try:
        validate_scene(scene,scene['poem'])
        if context:validate_composition(scene,context)
    except (ValueError,KeyError,TypeError) as exc:
        issue('execution_constraint',str(exc),severity='blocking')
        return {'adoptable':False,'passed':False,'issues':issues,'checked':'geometry','aesthetic_verified':False}
    lines=[flatten_path(p['commands'],.04) for p in scene['paths']]
    bins=defaultdict(list);duplicates={};objects=defaultdict(list)
    for i,(path,line) in enumerate(zip(scene['paths'],lines)):
        key=tuple((round(x,2),round(y,2)) for x,y in line)
        reverse=key[::-1];identity=min(key,reverse)
        if identity in duplicates:issue('duplicate','存在重复描线',(duplicates[identity],i))
        else:duplicates[identity]=i
        length=sum(math.dist(a,b) for a,b in zip(line,line[1:]))
        if length<.01:issue('degenerate','存在退化笔迹',(i,),severity='blocking')
        reversals=0
        for a,b,c in zip(line,line[1:],line[2:]):
            u=(b[0]-a[0],b[1]-a[1]);v=(c[0]-b[0],c[1]-b[1])
            norm=math.hypot(*u)*math.hypot(*v)
            if norm and sum(x*y for x,y in zip(u,v))/norm < -.85:reversals+=1
        if reversals>=2:issue('backtracking','同一笔迹多次急剧折返，请核对是否乱线',(i,))
        for x,y in line[::max(1,len(line)//50)]:bins[(int(x//35),int(y//35))].append(i)
        if ownership and i<len(ownership):objects[ownership[i]['object_id']].append((i,line))
    crowded=[(cell,ids) for cell,ids in bins.items() if len(set(ids))>=14]
    for (x,y),ids in crowded[:8]:issue('crowding','局部聚集较多笔迹，请核对结构与疏密',sorted(set(ids)),bounds=[x*35,y*35,x*35+35,y*35+35])
    # Contact and occlusion relations explicitly exempt meaningful intersections.
    relations=(plan or {}).get('relations',[])
    allowed={frozenset((r['a'],r['b'])) for r in relations if r['type'] in ('contact','occludes','connected')}
    ids=list(objects)
    planned={o['id']:o for o in (plan or {}).get('objects',[])}
    for identity,entries in objects.items():
        if identity in planned:
            box=planned[identity]['bounds']
            outside=[i for i,line in entries if any(not (box[0]-2<=x<=box[2]+2 and box[1]-2<=y<=box[3]+2) for x,y in line)]
            if outside:issue('object_bounds',f'物象 {identity} 的实际轮廓超出规划占位',outside,bounds=box)
    def crosses(a,b,c,d):
        def orient(p,q,r):return (q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0])
        return orient(a,b,c)*orient(a,b,d)<-1e-8 and orient(c,d,a)*orient(c,d,b)<-1e-8
    if ownership:
        for i,line in enumerate(lines):
            if ownership[i]['role']=='contour' and any(crosses(a,b,c,d) for j,(a,b) in enumerate(zip(line,line[1:])) for k,(c,d) in enumerate(zip(line,line[1:])) if k>j+1):
                issue('contour_self_crossing','同一轮廓自身交叉，请核对造型',(i,))
    for j,a in enumerate(ids):
        for b in ids[j+1:]:
            pair=frozenset((a,b));hits=[];touching=[]
            for i,line in objects[a]:
                for k,other in objects[b]:
                    box=[min(p[0] for p in line),min(p[1] for p in line),max(p[0] for p in line),max(p[1] for p in line)]
                    ob=[min(p[0] for p in other),min(p[1] for p in other),max(p[0] for p in other),max(p[1] for p in other)]
                    if box[2]+2<ob[0] or ob[2]+2<box[0] or box[3]+2<ob[1] or ob[3]+2<box[1]:continue
                    if any(crosses(p,q,r,s) for p,q in zip(line,line[1:]) for r,s in zip(other,other[1:])):
                        hits.extend((i,k))
                    elif pair not in allowed and any(math.dist(p,q)<2 for p in line for q in other):touching.extend((i,k))
            if hits and pair not in allowed:issue('object_crossing',f'独立物象 {a} 与 {b} 的实际线条交叉',sorted(set(hits)))
            elif touching:issue('object_tangent',f'独立物象 {a} 与 {b} 的线条粘连或相切',sorted(set(touching)))
    # A declared relationship must exist in the actual geometry. Merely allowing
    # crossings does not prevent a branch floating next to its supposed trunk.
    contacts=[r for r in relations if r['type'] in ('contact','connected')]
    if contacts:
        from scipy.spatial import cKDTree
        def cloud(identity):
            result=[]
            for _,line in objects.get(identity,[]):
                for a,b in zip(line,line[1:]):
                    steps=max(1,math.ceil(math.dist(a,b)/4))
                    result.extend((a[0]+(b[0]-a[0])*j/steps,a[1]+(b[1]-a[1])*j/steps) for j in range(steps+1))
            return result
        clouds={identity:cloud(identity) for r in contacts for identity in (r['a'],r['b'])}
        for r in contacts:
            a,b=clouds[r['a']],clouds[r['b']]
            if not a or not b or not any(math.isfinite(v) for v in cKDTree(a).query(b,distance_upper_bound=8)[0]):
                indices=[i for key in (r['a'],r['b']) for i,_ in objects.get(key,[])]
                issue('missing_contact',f'物象 {r["a"]} 与 {r["b"]} 声明连接或接触，但实际线条未接触',indices)
    # Check background contours against foreground closed contours even when an
    # occlusion relation exists; permission to overlap is not transparency.
    if ownership:
        contours=[]
        for i,line in enumerate(lines):
            if ownership[i]['role']=='contour' and len(line)>3 and math.dist(line[0],line[-1])<2:
                contours.append((ownership[i]['object_id'],line))
        def inside(p,polygon):
            result=False
            for a,b in zip(polygon,polygon[1:]):
                if (a[1]>p[1])!=(b[1]>p[1]) and p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:result=not result
            return result
        for r in relations:
            if r['type']!='occludes':continue
            for object_id,polygon in contours:
                if object_id!=r['a']:continue
                for i,line in objects.get(r['b'],[]):
                    if any(inside(p,polygon) for p in line) or any(crosses(a,b,c,d) for a,b in zip(line,line[1:]) for c,d in zip(polygon,polygon[1:])):
                        issue('transparent_occlusion','后景线穿入前景封闭轮廓，遮挡未截断',(i,))
    return {'adoptable':not any(i['severity']=='blocking' for i in issues),
            'passed':not issues,'issues':issues,'checked':'geometry','aesthetic_verified':False,
            'paths':len(lines),'commands':sum(len(p['commands']) for p in scene['paths'])}
