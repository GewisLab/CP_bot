"""Editor-driven source annotations, font filtering and one-canvas manual playback."""
import tkinter as tk
from tkinter import ttk

from . import gfont_source


def display_char(char):
    return {'\n':'↵ 换行','\r':'回车','\t':'制表符',' ':'空格'}.get(char,char)


def open_audit(app):
    store=app.require_gfont()
    window=tk.Toplevel(app.root);window.title('当前文字标注与字体筛选 · '+store.name)
    window.geometry('800x510')
    panel=ttk.Frame(window,padding=12);panel.pack(fill='both',expand=True)
    ttk.Label(panel,text=store.name,font=('Microsoft YaHei UI',13,'bold')).pack(anchor='w')
    ttk.Label(panel,text='显示编辑框中的实际内容，保留重复字和顺序。缺字或源笔画不可读取时，该字体选项置灰；不比较规范笔顺，不修复字形。',wraplength=760).pack(anchor='w',pady=8)
    table=ttk.Frame(panel);table.pack(fill='both',expand=True)
    tree=ttk.Treeview(table,columns=('index','char','strokes','points','note'),show='headings',height=13)
    for name,label,width in [('index','序号',55),('char','编辑框内容',120),('strokes','源笔画数',90),('points','点数',80),('note','标注',390)]:
        tree.heading(name,text=label);tree.column(name,width=width,stretch=name=='note')
    tree.pack(side='left',fill='both',expand=True)
    bar=ttk.Scrollbar(table,orient='vertical',command=tree.yview);bar.pack(side='right',fill='y')
    tree.configure(yscrollcommand=bar.set)
    tree.tag_configure('failed',foreground='#a34736')
    summary=tk.StringVar(window);ttk.Label(panel,textvariable=summary,wraplength=760).pack(anchor='w',pady=9)
    state={'report':None,'busy':False}

    def refresh():
        report=gfont_source.annotate_text(store,app.editor_text());state['report']=report
        tree.delete(*tree.get_children())
        for row in report['results']:
            tree.insert('','end',iid=str(row['index']),values=(row['index']+1,display_char(row['char']),
                row['strokes'],row['points'],row['note']),tags=('failed',) if row['status'] in ('missing','unreadable') else ())
        summary.set('编辑框暂无内容。' if not report['text'] else
                    '此字体已在列表置灰：'+report['reason'] if not report['eligible'] else
                    '当前文字可读取；字形和笔顺由你自行查看。')
        app.refresh_gfont_choices()

    def preview(event=None):
        selected=tree.selection()
        start=int(selected[0]) if selected else 0
        return open_preview(window,store,state['report']['text'],start)

    actions=ttk.Frame(panel);actions.pack(fill='x')
    ttk.Button(actions,text='刷新编辑框内容',command=refresh).pack(side='left')
    ttk.Button(actions,text='逐笔预览所选字',command=preview).pack(side='left',padx=7)
    ttk.Button(actions,text='关闭',command=window.destroy).pack(side='right')
    tree.bind('<Double-1>',preview)
    window.audit_state=state;window.result_tree=tree
    refresh();return window


def open_preview(parent,store,text,start_index=0,on_confirm=None):
    window=tk.Toplevel(parent);window.title('当前文字逐笔预览 · '+store.name);window.geometry('800x700')
    toolbar=ttk.Frame(window,padding=8);toolbar.pack(fill='x')
    title=tk.StringVar(window);ttk.Label(toolbar,textvariable=title,font=('Microsoft YaHei UI',12)).pack(side='left')
    chars=ttk.Combobox(toolbar,values=[f'{i+1}. {display_char(c)}' for i,c in enumerate(text)],state='readonly',width=18)
    chars.pack(side='right')
    canvas=tk.Canvas(window,bg='#fcfaf4');canvas.pack(fill='both',expand=True)
    status=tk.StringVar(window);ttk.Label(window,textvariable=status,wraplength=770).pack(fill='x',padx=10,pady=7)
    controls=ttk.Frame(window,padding=8);controls.pack(fill='x')
    state={'index':max(0,min(len(text)-1,start_index)),'step':0,'token':0}

    def current():return text[state['index']] if text else ''

    def draw(event=None):
        canvas.delete('all');char=current();strokes=store.glyphs.get(char,[])
        span=max(100,min(canvas.winfo_width(),canvas.winfo_height())-50)
        scale=span/1000;ox=(canvas.winfo_width()-span)/2;oy=(canvas.winfo_height()-span)/2
        title.set(f'{state["index"]+1}/{len(text)}：{display_char(char)}' if text else '编辑框暂无内容')
        if not strokes:
            canvas.create_text(canvas.winfo_width()/2,canvas.winfo_height()/2,
                text='编辑框暂无内容' if not text else '空白或非汉字' if not gfont_source._hanzi(char) else '所选字库缺少此字',fill='#68766d')
        for i,stroke in enumerate(strokes):
            color='#d17820' if i==state['step'] else '#337e61' if i<state['step'] else '#bdc5be'
            if len(stroke)>=2:
                canvas.create_line(*[v for x,y in stroke for v in (ox+x*scale,oy+y*scale)],fill=color,width=2.5,arrow='last')
            elif stroke:
                x,y=stroke[0];x=ox+x*scale;y=oy+y*scale
                canvas.create_oval(x-2,y-2,x+2,y+2,fill=color,outline=color)
            if stroke:
                x,y=stroke[0];canvas.create_text(ox+x*scale,oy+y*scale-10,text=str(i+1),fill=color)
        status.set(f'源笔画{len(strokes)}笔，已走完{state["step"]}笔。编号和箭头供人工查看；不改变原字形。')

    def show(index):
        state['token']+=1;state['index']=max(0,min(len(text)-1,index));state['step']=0
        if text:chars.current(state['index'])
        draw()

    def step(delta):
        state['token']+=1;state['step']=max(0,min(len(store.glyphs.get(current(),[])),state['step']+delta));draw()

    def play():
        state['token']+=1;token=state['token'];state['step']=0;draw()
        def advance():
            if not window.winfo_exists() or token!=state['token']:return
            total=len(store.glyphs.get(current(),[]));state['step']=min(total,state['step']+1);draw()
            if state['step']<total:window.after(450,advance)
        window.after(450,advance)

    for label,command in [('上一字',lambda:show(state['index']-1)),('上一步',lambda:step(-1)),
                          ('下一笔',lambda:step(1)),('播放本字',play),('重置',lambda:show(state['index'])),
                          ('下一字',lambda:show(state['index']+1))]:
        ttk.Button(controls,text=label,command=command).pack(side='left',padx=4)
    chars.bind('<<ComboboxSelected>>',lambda event:show(chars.current()))
    canvas.bind('<Configure>',draw)
    window.preview_text=text;window.preview_canvases=(canvas,);window.preview_state=state
    show(state['index']);return window
