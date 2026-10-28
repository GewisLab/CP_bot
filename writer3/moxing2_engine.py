"""Pure scene engine from moxing_ai/design.py 2.0.0; no fonts or hardware.

SYSTEM, SCHEMA and functions below are copied verbatim. See the provenance
manifest for the original source SHA-256. Workbench integration is separate.
"""
import json
import math
import re

class AIError(ValueError):
    pass

SCHEMA={"type":"object","additionalProperties":False,
        "properties":{"title":{"type":"string"},"concept":{"type":"string"},
                      "strokes":{"type":"array","items":{"type":"object","additionalProperties":False,
                        "properties":{"name":{"type":"string"},"d":{"type":"string"},"pressure":{"type":"number"},"speed":{"type":"number"}},
                        "required":["name","d","pressure","speed"]}}},
        "required":["title","concept","strokes"]}


SYSTEM="""你是一名为真实毛笔写字机创作的中国诗画画家。根据诗意设计清晰、优美、疏密有致的水墨线描。
作品风格参考：竖排楷书题字，配画有自然流畅的轮廓、少量皴纹、疏枝叶片和水纹，黑白留白，不画边框。
你负责配画；汉字笔顺与排版由软件使用有序字库完成。请勿画文字、印章、文字轮廓或坐标轴。
必须创作可辨识、符合诗意的具体物体，不要仅用随机波浪线代替山、树、人物、动物或建筑。
只输出 JSON 对象：title（中文短题）、concept（中文构图说明）、strokes（有序毛笔笔触数组）。
每个笔触只有 name、d、pressure、speed 四个字段。d 是绝对坐标 SVG 路径，仅允许大写 M L Q C Z。
每个 d 恰好一个 M；需要抬笔时另起一个笔触。每段 Q 有4个参数，C有6个参数。
所有坐标及控制点在 30..970 的方形画面中；X向右，Y向下；主要元素避免贴边，留白约35%。
pressure是最大下压比例 0.06..1；轮廓0.45..0.75、枝干0.6..0.9、水纹/皴线0.12..0.3。
speed是速度比例0.4..1；曲线转折放慢。用有机曲线表现物象，用几笔短线表现羽毛、山石纹理和叶片。
细节有主次；植物形态应准确，例如松树以枝端成簇细长松针表现，不能画成宽叶树。
避免机械几何堆砌、重复封闭轮廓、过度密集的交叉涂黑、长距离拖笔连接不同物体。
例如一笔柳枝：{"name":"柳枝","d":"M 100 140 C 220 175 310 150 390 260","pressure":0.65,"speed":0.7}。
不要使用任何工具，不读取文件；直接设计画作，不输出解释、代码围栏或程序。"""


def parse_scene(text):
    text=text.strip().removeprefix("\ufeff")
    if text.startswith("```"):
        text=re.sub(r"^```(?:json)?\s*|\s*```$","",text,flags=re.I).strip()
    try:
        obj=json.loads(text)
    except json.JSONDecodeError as exc:
        raise AIError(f"AI 返回的 JSON 不完整或格式有误：{exc.msg}（第{exc.lineno}行）") from exc
    validate_scene(obj)
    return obj


def flatten(d):
    if not isinstance(d,str) or len(d)>40000:
        raise AIError("笔触路径格式无效")
    tokens=re.findall(r"[MLQCZ]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?",d)
    residue=re.sub(r"[MLQCZ]|[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?|[\s,]","",d)
    if residue or not tokens or tokens[0]!="M" or tokens.count("M")!=1:
        raise AIError("每笔路径必须以一个大写 M 开始，且仅包含 M/L/Q/C/Z")
    points=[];i=0;current=None;start=None
    counts={"M":2,"L":2,"Q":4,"C":6,"Z":0}
    while i<len(tokens):
        cmd=tokens[i];i+=1
        if cmd not in counts:
            raise AIError("每段路径都需明确写出 M/L/Q/C/Z 命令")
        n=counts[cmd]
        try:
            values=[float(v) for v in tokens[i:i+n]]
        except ValueError as exc:
            raise AIError("路径命令的坐标数量不正确") from exc
        if len(values)!=n or any(not math.isfinite(v) or not 0<=v<=1000 for v in values):
            raise AIError("画作坐标与控制点必须在 0..1000 内")
        i+=n
        if cmd=="M":
            current=(values[0],values[1]);start=current;points.append(current)
        elif cmd=="L":
            current=(values[0],values[1]);points.append(current)
        elif cmd in ("Q","C"):
            if current is None:
                raise AIError("曲线缺少起点")
            a=current;end=(values[-2],values[-1])
            steps=max(8,min(80,math.ceil((math.dist(a,end)+sum(abs(values[j]-values[j+2]) for j in range(len(values)-2)))/20)))
            for k in range(1,steps+1):
                t=k/steps
                if cmd=="Q":
                    b=values[:2]
                    p=tuple((1-t)**2*a[j]+2*(1-t)*t*b[j]+t*t*end[j] for j in (0,1))
                else:
                    b,c=values[:2],values[2:4]
                    p=tuple((1-t)**3*a[j]+3*(1-t)**2*t*b[j]+3*(1-t)*t*t*c[j]+t**3*end[j] for j in (0,1))
                points.append(p)
            current=end
        else:
            if start is None:
                raise AIError("闭合路径缺少起点")
            points.append(start);current=start
    if len(points)<2 or sum(math.dist(a,b) for a,b in zip(points,points[1:]))<.1:
        raise AIError("笔触需要有实际长度；墨点可用短线表示")
    return points


def validate_scene(scene):
    if not isinstance(scene,dict) or not isinstance(scene.get("title"),str) or not isinstance(scene.get("concept"),str):
        raise AIError("方案缺少 title 或 concept")
    strokes=scene.get("strokes")
    if not isinstance(strokes,list) or not 1<=len(strokes)<=240:
        raise AIError("配画需要 1–240 个有序笔触")
    for i,s in enumerate(strokes):
        if not isinstance(s,dict) or not isinstance(s.get("name"),str):
            raise AIError(f"第{i+1}笔缺少名称")
        for name,lo,hi in [("pressure",.01,1),("speed",.1,1.5)]:
            value=s.get(name)
            if not isinstance(value,(int,float)) or isinstance(value,bool) or not math.isfinite(value) or not lo<=value<=hi:
                raise AIError(f"第{i+1}笔的 {name} 应在 {lo}..{hi} 内")
        try:
            flatten(s.get("d"))
        except AIError as exc:
            raise AIError(f"第{i+1}笔（{s['name']}）：{exc}") from exc


def design(client,poem,instruction="",complexity="标准",previous=None,progress=lambda x:None):
    budget={"简练":"25–40","标准":"40–75","细致":"70–110"}.get(complexity,"40–75")
    prompt=f"诗句：{poem}\n配画笔触目标：{budget}笔。\n创作要求：{instruction or '以诗意为核心，清晰的物象、自然曲线和足够留白。'}\n"
    if previous:
        prompt+="上一版配画（请依据修改要求重新输出完整方案）：\n"+json.dumps(previous,ensure_ascii=False,separators=(",",":"))
    progress("AI 正在构思并生成配画路径…")
    response=client.request(SYSTEM,prompt,SCHEMA)
    try:
        return parse_scene(response)
    except AIError as exc:
        progress("AI 方案格式需修正，正在进行一次格式修复…")
        repair=prompt+"\n上次方案存在以下问题，请修正并输出完整JSON："+str(exc)+"\n上次输出：\n"+response
        return parse_scene(client.request(SYSTEM,repair,SCHEMA))
