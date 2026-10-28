"""Content-specific AI lettering; ordered logical strokes remain independently auditable."""
from __future__ import annotations

import copy
import hashlib
import json
import math
import time
from functools import lru_cache
from pathlib import Path

FONT_TYPES = {'楷书': 'kaishu', '行楷': 'xingkai', '隶书': 'lishu', '行书': 'xingshu'}
SCHEMA = 'poetry-lettering/2'
SCHEMA_V3 = 'poetry-lettering/3'
ROOT = Path(__file__).resolve().parent.parent



def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


@lru_cache(maxsize=1)
def references():
    p = ROOT/'data/stroke_references.json'
    return json.loads(p.read_text('utf-8')) if p.exists() else {'characters': {}}


def reference(char):
    return references().get('characters', {}).get(char)


@lru_cache(maxsize=2)
def _standard_valid(size,mtime):
    return hashlib.sha256((ROOT/'references/GF0023-2020.pdf').read_bytes()).hexdigest()==references().get('pdf_sha256')


def standard_valid():
    try:
        info=(ROOT/'references/GF0023-2020.pdf').stat()
        return _standard_valid(info.st_size,info.st_mtime_ns)
    except OSError:return False


def guides(text, glyphs):
    from calibration_v2.artwork import bbox
    result=[]
    for index,char in enumerate(text):
        lines=glyphs[char]; x0,y0,x1,y1=bbox([p for line in lines for p in line])
        size=max(x1-x0,y1-y0,1)
        transformed=[[[round(500+(p[0]-(x0+x1)/2)*900/size,2),
                       round(500-(p[1]-(y0+y1)/2)*900/size,2)] for p in line] for line in lines]
        result.append({'index':index,'char':char,'reference':reference(char),
                       'strokes':[{'order':i+1,'points':line} for i,line in enumerate(transformed)]})
    return result


def _number(v):
    return type(v) in (int,float) and math.isfinite(v)


def curve(commands, max_commands=24):
    from .poetry import flatten_path
    if not isinstance(commands,list) or len(commands)<2 or (max_commands is not None and len(commands)>max_commands):
        raise ValueError('字体每笔须有至少2个命令' if max_commands is None else '字体每笔须有2–24个命令')
    for i,c in enumerate(commands):
        if not isinstance(c,list) or not c or c[0] not in (('M',) if i==0 else ('L','C')):
            raise ValueError('字体只接受首个M及后续L/C')
        if len(c)!=(7 if c[0]=='C' else 3) or not all(_number(v) and 0<=v<=1000 for v in c[1:]):
            raise ValueError('字体坐标越界或无效')
    points=flatten_path(commands,.08)
    if len(points)<2 or sum(math.dist(a,b) for a,b in zip(points,points[1:]))<.1:
        raise ValueError('字体存在退化笔画')
    return points


def _samples(points, count=17):
    lengths=[0.]
    for a,b in zip(points,points[1:]):lengths.append(lengths[-1]+math.dist(a,b))
    if lengths[-1]<1e-9:raise ValueError('字体笔画长度为零')
    output=[]; j=1
    for i in range(count):
        d=lengths[-1]*i/(count-1)
        while j<len(lengths)-1 and lengths[j]<d:j+=1
        t=(d-lengths[j-1])/max(lengths[j]-lengths[j-1],1e-9)
        output.append([points[j-1][k]+t*(points[j][k]-points[j-1][k]) for k in (0,1)])
    return output


def character_hash(lettering,index):
    c=lettering['characters'][index]
    payload={'font_type':lettering['font_type'],'character':c,
                   'reference':reference(c['char']),'reference_sha256':references().get('pdf_sha256'),
                   'execution_layout':lettering.get('execution_layout'),
                   'brush_profile':lettering.get('brush_profile'),
                   'reference_glyphs_sha256':lettering.get('reference_glyphs_sha256')}
    if 'glyph_basis' in lettering:payload['glyph_basis']=lettering['glyph_basis']
    return digest(payload)


def is_gfont(font):
    return bool(font and font.get('glyph_basis', {}).get('family', '').startswith('gfont:'))


def validate(lettering,text,glyphs):
    if not isinstance(lettering,dict) or lettering.get('schema') not in (SCHEMA,SCHEMA_V3) or lettering.get('poem')!=text or lettering.get('font_type') not in FONT_TYPES.values():
        raise ValueError('AI字体版本、正文或字体类型不符')
    chars=lettering.get('characters')
    source_order=is_gfont(lettering)
    if not source_order and lettering.get('reference_glyphs_sha256') and lettering['reference_glyphs_sha256']!=digest({c:glyphs[c] for c in set(text)}):
        raise ValueError('逐笔参考数据已改变，请重新生成并审核字体')
    if 'typography' in lettering and 'composition_plan' not in lettering:
        from .creation import validate_plan
        validate_plan(lettering['typography'],len(text))
    if 'composition_plan' in lettering:
        from .art_layout import validate_plan as validate_placement
        validate_placement(lettering['composition_plan'],text)
    if not isinstance(chars,list) or len(chars)!=len(text):raise ValueError('AI字体漏字或多字')
    source=guides(text,glyphs)
    loose=lettering.get('schema')==SCHEMA_V3 and lettering['font_type'] in ('xingkai','xingshu')
    running=loose and lettering['font_type']=='xingshu'
    for index,(char,c,g) in enumerate(zip(text,chars,source)):
        if not isinstance(c,dict) or set(c)!={'index','char','scale','dx','dy','strokes'} or type(c['index']) is not int or c['index']!=index or c['char']!=char:
            raise ValueError('AI字体字符次序不符')
        lower,upper,offset=(.7,1.3,.18) if running else (.8,1.2,.12) if loose else (.85,1.15,.08)
        if not _number(c['scale']) or not lower<=c['scale']<=upper or any(not _number(c[k]) or abs(c[k])>offset for k in ('dx','dy')):
            raise ValueError('AI字号或位置超出题字区域调整范围')
        ss=c['strokes']
        if not isinstance(ss,list) or not ss:raise ValueError(char+'笔画数据不完整')
        if not source_order and len(ss)!=len(g['strokes']):raise ValueError(char+'漏笔或多笔')
        for j,s in enumerate(ss):
            if not isinstance(s,dict) or set(s)!={'order','commands','widths','connector'} or type(s['order']) is not int or s['order']!=j+1:
                raise ValueError(char+'笔画编号或顺序不符')
            points=curve(s['commands'],None if source_order else 24)
            from .brush import widths_at
            widths_at(points,s['widths'])
            if not source_order:
                guide=g['strokes'][j]
                a,b=_samples(points),_samples(guide['points'])
                direct=sum(math.dist(p,q) for p,q in zip(a,b))/len(a)
                reverse=sum(math.dist(p,q) for p,q in zip(reversed(a),b))/len(a)
                if loose:
                    u=[points[-1][k]-points[0][k] for k in (0,1)];v=[guide['points'][-1][k]-guide['points'][0][k] for k in (0,1)]
                    opposed=sum(x*y for x,y in zip(u,v))<-.2*math.hypot(*u)*math.hypot(*v)
                    if opposed and reverse+60<direct:raise ValueError(char+f'第{j+1}笔整体方向疑似反向，请核对逻辑笔画')
                elif reverse+15<direct:raise ValueError(char+f'第{j+1}笔疑似反向')
                if not loose and (direct>450 or max(math.dist(p,q) for p,q in zip(a,b))>650):
                    raise ValueError(char+f'第{j+1}笔偏离来源笔画结构，需重新设计')
            if s['connector'] is not None:
                if lettering['font_type'] not in ('xingkai','xingshu'):raise ValueError('楷书和隶书须逐笔抬笔')
                if j==len(ss)-1:raise ValueError('禁止跨字连笔')
                next_start=ss[j+1]['commands'][0][1:]
                if s['connector']=='touch':
                    if not loose:raise ValueError('直接相接只用于新版行楷与行书')
                    if math.dist(points[-1],next_start)>.01:raise ValueError('直接相接的两笔须共享端点，否则请设计连接曲线或抬笔')
                    if abs(s['widths'][-1][1]-ss[j+1]['widths'][0][1])>1e-5:raise ValueError('直接相接处的目标笔宽须连续一致')
                    continue
                join=curve(s['connector'])
                if math.dist(join[0],points[-1])>.05 or math.dist(join[-1],next_start)>.05:
                    raise ValueError('牵丝必须准确连接相邻两笔')
                end_limit,length_limit=(260,400) if running else (160,240) if loose else (80,120)
                if math.dist(points[-1],next_start)>end_limit or sum(math.dist(p,q) for p,q in zip(join,join[1:]))>length_limit:
                    raise ValueError('仅允许近邻笔画自然衔接，不额外设计长牵丝，请抬笔分写')
    reviews=lettering.get('reviews',{})
    if not isinstance(reviews,dict):raise ValueError('字形审核记录无效')
    return lettering


def reviewed(lettering,index):
    r=reference(lettering['characters'][index]['char'])
    record=lettering.get('reviews',{}).get(str(index),{})
    return bool(r and standard_valid() and record.get('hash')==character_hash(lettering,index) and record.get('confirmed') is True)


def confirm(lettering,index):
    if not standard_valid():raise ValueError('规范PDF缺失或指纹不符，不能确认')
    if not reference(lettering['characters'][index]['char']):raise ValueError('该字缺少规范参照，不能确认正式笔顺')
    lettering.setdefault('reviews',{})[str(index)]={'hash':character_hash(lettering,index),'confirmed':True,'time':time.strftime('%Y-%m-%dT%H:%M:%S')}


def ensure_reviewed(work,single=False):
    lettering=work.get('lettering')
    if not lettering:return  # Legacy works retain their existing constant-height execution.
    from .poetry import check_glyphs
    validate(lettering,work['title'],check_glyphs(work['title'],ROOT/'data/graphics.txt',lettering))
    if is_gfont(lettering):return
    indices=range(1 if single else len(lettering['characters']))
    missing=[str(i+1)+lettering['characters'][i]['char'] for i in indices if not reviewed(lettering,i)]
    if missing:raise ValueError('请先逐字回放确认字形与笔顺：'+'、'.join(missing))


