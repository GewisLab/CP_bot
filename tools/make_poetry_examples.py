"""Hand-authored vector examples for offline inspection, explicitly not API runs."""
from __future__ import annotations

import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


def scene(poem,description):
    return {'schema':'poetry-scene/1','poem':poem,'description':description,'paths':[]}


def add(work,label,*commands):
    work['paths'].append({'label':label,'commands':[list(c) for c in commands]})


def moon_pine():
    w=scene('明月松间照清泉石上流','手工矢量示例：松间明月、层叠山石与从石隙流过的清泉。用于离线检验，不代表联网AI输出。')
    circle=[['M',780,90]]
    circle.extend([['L',780+48*math.sin(i*math.tau/48),138-48*math.cos(i*math.tau/48)] for i in range(1,49)])
    add(w,'明月',*circle)
    add(w,'远山',['M',440,245],['C',500,220,530,115,570,170],['C',620,235,640,200,690,245],['C',740,288,765,220,820,252],['C',870,280,910,242,950,285])
    add(w,'山脊',['M',548,186],['L',571,225],['L',608,241])
    add(w,'泉流左侧',['M',870,280],['C',800,300,630,295,677,345],['C',715,385,480,357,540,418],['C',590,470,620,485,590,560])
    add(w,'泉流右侧',['M',950,290],['C',900,330,790,309,805,358],['C',800,407,641,403,666,450],['C',682,495,723,525,700,570])
    for x,y in [(752,334),(628,392),(618,461)]:
        add(w,'泉水细流',['M',x,y],['C',x+10,y+9,x-30,y+14,x-10,y+26])
    for x,y,s in [(515,365,1.2),(760,398,.8),(400,493,1.7),(826,490,1.1)]:
        add(w,'石块轮廓',['M',x-30*s,y+15*s],['L',x-22*s,y-6*s],['L',x+6*s,y-18*s],['L',x+33*s,y-9*s],['L',x+41*s,y+17*s],['C',x+16*s,y+23*s,x-15*s,y+21*s,x-30*s,y+15*s])
        add(w,'石纹',['M',x-22*s,y-6*s],['L',x+2*s,y],['L',x+17*s,y+13*s])
    add(w,'松树主干左',['M',172,552],['C',232,450,222,343,282,220],['C',300,178,337,148,365,114])
    add(w,'松树主干右',['M',212,553],['C',256,432,247,332,301,231],['C',324,184,347,160,370,143])
    for x,y,dx,dy in [(244,403,-110,-58),(273,319,100,-53),(301,237,-90,-50),(330,183,83,-26)]:
        add(w,'松枝',['M',x,y],['C',x+dx*.3,y+dy*.25,x+dx*.65,y+dy*.9,x+dx,y+dy])
        for t in (.65,1):
            cx,cy=x+dx*t,y+dy*t
            for j in range(5):
                angle=math.pi*1.05+j*.22
                add(w,'松针',['M',cx,cy],['L',cx+math.cos(angle)*48,cy+math.sin(angle)*48])
    add(w,'近岸',['M',70,560],['C',130,535,240,575,350,552])
    return w


def lotus():
    w=scene('接天莲叶无穷碧','手工矢量示例：荷塘中花叶相映，近景疏密对比，水纹留白。用于离线检验。')
    for x,y,s in [(300,255,1.1),(650,195,.85)]:
        for dx,dy in [(-68,15),(-35,-45),(0,-68),(35,-45),(68,15)]:
            add(w,'荷花瓣',['M',x,y+45*s],['C',x+(dx-28)*s,y+dy*s,x+(dx+25)*s,y+(dy-45)*s,x,y+45*s])
        add(w,'花茎',['M',x,y+45*s],['C',x-20,y+100*s,x+30,y+200*s,x+7,y+280*s])
    for x,y,s in [(175,425,1),(520,375,1.25),(810,440,.85)]:
        add(w,'荷叶轮廓',['M',x,y],['C',x-30*s,y-72*s,x-120*s,y-60*s,x-128*s,y],['C',x-135*s,y+53*s,x-20*s,y+75*s,x+70*s,y+38*s],['C',x+150*s,y+12*s,x+100*s,y-78*s,x+20*s,y-38*s],['L',x,y])
        for dx,dy in [(-105,0),(-65,40),(65,25),(55,-30)]:
            add(w,'叶脉',['M',x,y],['C',x+dx*.3,y+dy*.2,x+dx*.7,y+dy*.8,x+dx,y+dy])
    for x,y,s in [(60,520,190),(390,540,150),(740,550,200),(420,460,70)]:
        add(w,'水纹',['M',x,y],['C',x+s*.3,y-5,x+s*.7,y-5,x+s,y])
    return w


def ducks():
    original=json.loads((ROOT/'writer_data/artwork.json').read_text(encoding='utf-8'))
    strokes=[s for s in original['strokes'] if s['phase']=='painting']
    xs=[p[0] for s in strokes for p in s['points']];ys=[p[1] for s in strokes for p in s['points']]
    xmin,ymin=min(xs),min(ys);scale=min(900/(max(xs)-xmin),500/(max(ys)-ymin))
    w=scene('春江水暖鸭先知','手工矢量示例：沿用已有原创双鸭、垂柳与水纹。用于验证新诗句生成链路，不代表联网AI输出。')
    for s in strokes:
        pts=s['points'];sampled=pts[::4]
        if sampled[-1]!=pts[-1]:sampled.append(pts[-1])
        add(w,s['label'],*[['M' if i==0 else 'L',round(50+(x-xmin)*scale,3),round(50+(y-ymin)*scale,3)] for i,(x,y) in enumerate(sampled)])
    return w


def main():
    folder=ROOT/'examples/poetry';folder.mkdir(parents=True,exist_ok=True)
    for name,work in [('春江水暖',ducks()),('明月清泉',moon_pine()),('接天莲叶',lotus())]:
        (folder/(name+'.scene.json')).write_text(json.dumps(work,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
