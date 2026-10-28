"""Explicit closure of bounded forms, without closing water or construction lines."""
from __future__ import annotations
import math
from .poetry import flatten_path


def inspect_outlines(scene,ownership,plan):
    issues=[];closed={};all_points={}
    for index,(path,meta) in enumerate(zip(scene['paths'],ownership)):
        points=flatten_path(path['commands'],.04);identity=meta['object_id']
        all_points.setdefault(identity,[]).extend(points)
        gap=math.dist(points[0],points[-1])
        required=meta['role']=='contour' or meta.get('closed',False)
        if required and (not meta.get('closed',False) or gap>.75):
            issues.append({'code':'open_outline','severity':'blocking','message':f'“{path["label"]}”应为闭合轮廓，实际缺口 {gap:.1f} 坐标单位；须以自然曲线补完整，不能用长直线强接。','paths':[index],'bounds':None})
        elif required and gap<=.75:
            closed.setdefault(identity,[]).append(points)
    if plan.get('objects'):
        main=plan['objects'][0];identity=main['id'];name=main['name']
        bounded=main.get('enclosed',any(word in name for word in ('鸭','鸟','鸦','鹜','马','荷叶','莲叶','花','桥','亭','石')))
        cloud=all_points.get(identity,[])
        if bounded and cloud:
            def area(points):return (max(p[0] for p in points)-min(p[0] for p in points))*(max(p[1] for p in points)-min(p[1] for p in points))
            if not closed.get(identity) or max(area(p) for p in closed[identity])<area(cloud)*.20:
                issues.append({'code':'missing_main_outline','severity':'blocking','message':'主体缺少完整的大形闭合轮廓，不能只闭合眼睛、羽纹或局部小圈。','paths':[i for i,m in enumerate(ownership) if m['object_id']==identity],'bounds':main['bounds']})
    return issues
