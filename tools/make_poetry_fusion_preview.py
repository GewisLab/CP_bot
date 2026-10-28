"""Hand-authored layout specimens; no live AI output or hardware execution."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))


def fusion_ducks():
    source=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text(encoding='utf-8'))
    scene={'schema':'poetry-scene/2','poem':source['poem'],
           'description':'手工章法示例，非联网AI结果：右上题字与左侧垂柳对照，下部双鸭与水纹承接，字旁留白与水面相通。',
           'paths':[]}
    for path in source['paths']:
        if path['label'] in ('柳枝','垂柳','柳叶','岸草'):continue
        path=copy.deepcopy(path)
        for command in path['commands']:
            for i in range(1,len(command),2):
                command[i]=round(35+command[i]*.92,3)
                command[i+1]=round(1260+command[i+1]*.82,3)
        scene['paths'].append(path)
    def add(label,*commands):scene['paths'].append({'label':label,'commands':[list(c) for c in commands]})
    add('柳干左',['M',100,1420],['C',65,1180,160,680,155,165])
    add('柳干右',['M',131,1400],['C',105,1160,190,650,173,160])
    add('柳梢',['M',166,250],['C',240,165,295,155,360,185])
    add('侧枝',['M',153,690],['C',208,585,280,538,345,565])
    add('低枝',['M',125,1080],['C',235,960,372,972,534,1030])
    for x,y,bend,length in [(225,185,18,300),(290,176,-15,360),(343,183,-18,290),
                            (254,575,-15,290),(323,565,16,260),(328,989,18,255),(468,1010,-10,210)]:
        add('垂柳细枝',['M',x,y],['C',x+bend,y+length*.3,x-bend,y+length*.7,x+bend*.3,y+length])
        for j in (1,2,3):
            cy=y+length*j/4;side=1 if j%2 else -1
            add('疏柳叶',['M',x,cy],['C',x+side*8,cy+8,x+side*16,cy+26,x+side*9,cy+37])
    add('近岸走势',['M',40,1435],['C',90,1400,165,1430,220,1408],['C',275,1385,310,1405,345,1392])
    return scene


def main():
    from PIL import Image,ImageDraw,ImageFont
    from writer3.poetry import compose,poetry_setup,save_bundle
    from writer3.poetry_ai import SYSTEM_PROMPT
    folder=ROOT/'output/poetry43';folder.mkdir(parents=True,exist_ok=True)
    scene=fusion_ducks()
    (ROOT/'examples/poetry/春江水暖_融合.scene.json').write_text(json.dumps(scene,ensure_ascii=False,indent=2),encoding='utf-8')
    old=json.loads((ROOT/'examples/poetry/春江水暖.scene.json').read_text(encoding='utf-8'))
    for name,s in [('原版排版',old),('字画融合',scene)]:
        save_bundle(compose(s['poem'],s,poetry_setup(),ROOT/'data/graphics.txt'),folder/name,
                    {'mode':'hand_authored_layout_fixture','live_ai_provider_verified':False})
    images=[Image.open(folder/name/'作品预览.png').convert('RGB') for name in ('原版排版','字画融合')]
    sheet=Image.new('RGB',(images[0].width*2+100,images[0].height+126),'#ebe6db')
    draw=ImageDraw.Draw(sheet)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',23)
    small=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',17)
    for i,(label,im) in enumerate(zip(('原版：文字上置、配画下置','融合示例：题字与画面互相呼应'),images)):
        x=32+i*(im.width+36)
        draw.text((x,18),label,font=font,fill='#32372f');sheet.paste(im,(x,58))
    draw.text((32,images[0].height+77),'同一笔顺字库与字号；右图为手工布局示例，用于验证融合排版，非联网 AI 效果。',font=small,fill='#565e52')
    sheet.save(folder/'排版对比.png')
    (folder/'当前AI提示词.txt').write_text(SYSTEM_PROMPT+'\n',encoding='utf-8')
    print(json.dumps({'ok':True,'preview':str(folder/'排版对比.png'),'painting_strokes':len(scene['paths'])},ensure_ascii=False))


if __name__=='__main__':main()
