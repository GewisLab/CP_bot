"""Mouse line editing on the live import preview's trajectory canvas."""
import copy
import math
import tkinter as tk
from tkinter import ttk

from .line_editor import LineEditor,points,display_points


class LineEditingUI:
    def build_line_editor(self,parent):
        self.line_model=None;self.line_drag=None;self.line_hold=None
        self.line_mode=tk.StringVar(self.window,value='选择 / 移动')
        self.line_mode_box=ttk.Combobox(parent,textvariable=self.line_mode,state='readonly',width=13,
                                       values=('选择 / 移动','新增线条','编辑节点'))
        self.line_mode_box.pack(side='left')
        self.line_mode_box.bind('<<ComboboxSelected>>',lambda event:self._line_mode_changed())
        self.line_delete_button=ttk.Button(parent,text='删除选中',command=self.delete_lines)
        self.line_delete_button.pack(side='left',padx=5)
        self.line_undo_button=ttk.Button(parent,text='撤销',width=5,command=lambda:self.line_history(False))
        self.line_undo_button.pack(side='left')
        self.line_redo_button=ttk.Button(parent,text='重做',width=5,command=lambda:self.line_history(True))
        self.line_redo_button.pack(side='left',padx=5)
        self.canvas.bind('<ButtonPress-1>',self.line_press)
        self.canvas.bind('<B1-Motion>',self.line_motion)
        self.canvas.bind('<ButtonRelease-1>',self.line_release)
        self.canvas.bind('<Delete>',lambda event:self.delete_lines() or 'break')
        self.canvas.bind('<Control-z>',lambda event:self.line_history(False) or 'break')
        self.canvas.bind('<Control-y>',lambda event:self.line_history(True) or 'break')
        self.sync_line_buttons()

    def _line_mode_changed(self):
        self.view.set('单线轨迹');self.cancel_line_drag();self.draw()

    def reset_line_editor(self,scene=None,initial_scene=None):
        self.cancel_line_drag()
        self.line_model=LineEditor(scene) if scene is not None else None
        if self.line_model is not None and initial_scene is not None:self.line_model.commit(initial_scene)
        if self.line_model is not None:self.result['scene']=copy.deepcopy(self.line_model.scene)
        self.sync_line_buttons()

    def sync_line_buttons(self):
        if not hasattr(self,'line_mode_box'):return
        ready=self.ready and self.line_model is not None
        self.line_mode_box.configure(state='readonly' if ready else 'disabled')
        active=ready and self.view.get()=='单线轨迹'
        self.line_delete_button.state(['!disabled'] if active and self.line_model.selection else ['disabled'])
        self.line_undo_button.state(['!disabled'] if ready and self.line_model.undo_stack else ['disabled'])
        self.line_redo_button.state(['!disabled'] if ready and self.line_model.redo_stack else ['disabled'])

    def edited_scene(self):
        return copy.deepcopy(self.line_model.scene) if self.line_model is not None and self.line_model.edited else None

    def editable_lines(self):
        return not self.closed and self.ready and self.line_model is not None and self.view.get()=='单线轨迹'

    def _point(self,event):
        scale,x,y=self.mapping
        return [(event.x-x)/scale,(event.y-y)/scale]

    def _line_status(self):
        model=self.line_model
        if model is None:return
        count=sum(len(path['commands']) for path in model.scene['paths'])
        text=f'线条 {len(model.scene["paths"])} 条 · 节点 {count} 个 · 已选 {len(model.selection)} 条'
        if model.edited:text+=' · 已手动编辑'
        if not model.scene['paths']:text+=' · 可切到新增线条重新绘制'
        self.status.set(text)

    def _line_commit(self,operation):
        try:operation()
        except ValueError as exc:
            self.status.set(str(exc));self.status_label.configure(foreground='#ab412c');self.draw();return
        self.result['scene']=copy.deepcopy(self.line_model.scene)
        self.on_ready(bool(self.line_model.scene['paths']))
        self.status_label.configure(foreground='#315f4c');self._line_status();self.draw()

    def delete_lines(self):
        if self.editable_lines():self._line_commit(self.line_model.delete)

    def line_history(self,redo):
        if not self.ready or self.line_model is None:return
        self.cancel_line_drag();self.view.set('单线轨迹')
        self._line_commit(self.line_model.redo if redo else self.line_model.undo)

    def cancel_line_drag(self):
        if getattr(self,'line_hold',None) is not None:
            try:self.canvas.after_cancel(self.line_hold)
            except tk.TclError:pass
        self.line_hold=None;self.line_drag=None

    def line_press(self,event):
        if not self.editable_lines() or not hasattr(self,'mapping'):return
        self.canvas.focus_set();point=self._point(event);scale=self.mapping[0]
        model=self.line_model;additive=bool(event.state & 5)
        hit=model.hit(point,7/scale)
        if self.line_mode.get()=='新增线条':
            self.line_drag={'kind':'add','start':point,'points':[point]};return
        if self.line_mode.get()=='编辑节点':
            node=model.node(point,7/scale)
            if node is None:
                model.selection={hit} if hit is not None else set();node=model.node(point,7/scale)
            self.line_drag={'kind':'node','node':node,'base':copy.deepcopy(model.scene),'start':point}
            self._line_status();self.draw();return
        if hit is not None:
            if additive:
                if hit in model.selection:model.selection.remove(hit)
                else:model.selection.add(hit)
            elif hit not in model.selection:model.selection={hit}
        elif not additive:model.selection.clear()
        drag=self.line_drag={'kind':None,'start':point,'base':copy.deepcopy(model.scene),
                             'selection':set(model.selection),'hit':hit,'additive':additive}
        def hold():
            self.line_hold=None
            if self.line_drag is drag:
                drag['kind']='box';drag['end']=point
                if not additive:model.selection.clear()
                self.draw()
        self.line_hold=self.canvas.after(250,hold)
        self._line_status();self.draw()

    def line_motion(self,event):
        if not self.editable_lines() or self.line_drag is None:return
        point=self._point(event);drag=self.line_drag;model=self.line_model
        if drag['kind'] is None:
            if math.dist(point,drag['start'])*self.mapping[0]<2:return
            if self.line_hold is not None:self.canvas.after_cancel(self.line_hold);self.line_hold=None
            drag['kind']='move' if drag['hit'] is not None else 'box'
        if drag['kind']=='box':
            drag['end']=point
            model.selection=set(drag['selection']) if drag['additive'] else set()
            model.select_box([*drag['start'],*point],drag['additive'])
            self._line_status()
        elif drag['kind']=='move':
            drag['draft']=model.translated(drag['base'],drag['selection'],point[0]-drag['start'][0],point[1]-drag['start'][1])
        elif drag['kind']=='node' and drag['node'] is not None:
            drag['draft']=model.moved_node(drag['base'],drag['node'],point)
        elif drag['kind']=='add':
            if math.dist(point,drag['points'][-1])*self.mapping[0]>=1:drag['points'].append(point)
        self.draw()

    def line_release(self,event):
        if self.line_drag is None:return
        self.line_motion(event);drag=self.line_drag;model=self.line_model
        self.cancel_line_drag()
        if model is None:return
        if drag.get('draft') is not None:
            self._line_commit(lambda:model.commit(drag['draft'],model.selection))
        elif drag['kind']=='add':
            vertices=[*drag['points'],self._point(event)]
            self._line_commit(lambda:model.add(vertices))
        else:self.draw()

    def draw_lines(self,canvas,scale,x,y):
        self.mapping=(scale,x,y);model=self.line_model
        scene=(self.line_drag or {}).get('draft') or (model.scene if model is not None else self.result['scene'])
        selection=model.selection if model is not None else set()
        for index,path in enumerate(scene['paths']):
            vertices=display_points(path);selected=index in selection
            coordinates=[coordinate for a,b in vertices for coordinate in (x+a*scale,y+b*scale)]
            canvas.create_line(*coordinates,fill='#d17820' if selected else '#263e33',width=2 if selected else 1.3)
            if selected and self.line_mode.get()=='编辑节点':
                for a,b in points(path):
                    cx,cy=x+a*scale,y+b*scale
                    canvas.create_rectangle(cx-3,cy-3,cx+3,cy+3,outline='#176baa',fill='white')
        drag=self.line_drag or {}
        if drag.get('kind')=='box' and 'end' in drag:
            a,b=drag['start'],drag['end']
            canvas.create_rectangle(x+a[0]*scale,y+a[1]*scale,x+b[0]*scale,y+b[1]*scale,
                                    outline='#176baa',dash=(4,3),fill='',width=1.5)
        if drag.get('kind')=='add' and len(drag['points'])>=2:
            canvas.create_line(*[v for a,b in drag['points'] for v in (x+a*scale,y+b*scale)],fill='#176baa',width=2)
