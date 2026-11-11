"""Compact controls shared by main and candidate paper previews."""
import tkinter as tk
from tkinter import ttk

from .text_flow import settings


class TextFlowControls(ttk.Frame):
    def __init__(self,parent,apply,center,frame_apply=None):
        super().__init__(parent)
        self.loading=False;self.timer=None;self.available=False;self.apply_change=apply
        self.orientation=tk.StringVar(self,value='竖排');self.count=tk.StringVar(self,value='0')
        self.center=tk.BooleanVar(self,value=False);self.unit=tk.StringVar(self,value='每列字数')
        self.paper_center=tk.BooleanVar(self,value=False)
        row=ttk.Frame(self);row.pack(fill='x',pady=(2,3))
        ttk.Label(row,text='文字排列').pack(side='left')
        self.mode_box=ttk.Combobox(row,textvariable=self.orientation,values=('竖排','横排'),state='readonly',width=5)
        self.mode_box.pack(side='left',padx=(5,8))
        self.mode_box.bind('<<ComboboxSelected>>',lambda event:self.update_unit())
        ttk.Label(row,textvariable=self.unit).pack(side='left')
        self.count_box=ttk.Spinbox(row,textvariable=self.count,from_=0,to=64,width=4)
        self.count_box.pack(side='left',padx=5)
        ttk.Label(self,text='字数填0时自动排列',style='Muted.TLabel').pack(anchor='w',pady=3)
        self.center_check=ttk.Checkbutton(self,text='短行 / 短列居中',variable=self.center)
        self.center_check.pack(fill='x',pady=2)
        buttons=ttk.Frame(self);buttons.pack(fill='x',pady=(0,4))
        self.paper_center_button=ttk.Checkbutton(self,text='整组文字在纸面水平居中',variable=self.paper_center)
        self.paper_center_button.pack(fill='x',pady=2)
        self.feedback=tk.StringVar(self,value='字体大小可自由调整；预览显示实际毫米尺寸')
        ttk.Label(self,textvariable=self.feedback,wraplength=232,style='Muted.TLabel').pack(fill='x',pady=5)
        frame_row=ttk.Frame(self);frame_row.pack(fill='x',pady=(0,4))
        ttk.Label(frame_row,text='字体在框内对齐',style='Muted.TLabel').pack(anchor='w',pady=4)
        self.frame_center_x=tk.BooleanVar(self,value=False);self.frame_center_y=tk.BooleanVar(self,value=False)
        self.frame_x_check=ttk.Checkbutton(frame_row,text='水平居中',variable=self.frame_center_x)
        self.frame_x_check.pack(fill='x',pady=2)
        self.frame_y_check=ttk.Checkbutton(frame_row,text='垂直居中',variable=self.frame_center_y)
        self.frame_y_check.pack(fill='x',pady=2)
        self.apply_button=ttk.Button(self,text='应用排版',command=apply)
        ttk.Label(self,text='修改后自动生效',style='Muted.TLabel').pack(fill='x',pady=6)
        self.frame_apply_button=self.apply_button
        for variable in (self.orientation,self.count,self.center,self.paper_center,self.frame_center_x,self.frame_center_y):
            variable.trace_add('write',self.changed)
        self.bind('<Destroy>',self.destroyed,add='+')

    def changed(self,*args):
        if self.loading or not self.available:return
        self.update_unit()
        if self.timer is not None:self.after_cancel(self.timer)
        self.timer=self.after(250,self.apply_live)

    def apply_live(self):
        self.timer=None
        if self.available:self.apply_change()

    def destroyed(self,event):
        if event.widget is self and self.timer is not None:
            self.after_cancel(self.timer);self.timer=None

    def update_unit(self):
        self.unit.set('每行字数' if self.orientation.get()=='横排' else '每列字数')

    def set_available(self,available):
        self.available=available
        for widget in (self.mode_box,self.count_box,self.center_check,self.apply_button,self.paper_center_button,
                       self.frame_x_check,self.frame_y_check,self.frame_apply_button):
            widget.configure(state=('readonly' if widget is self.mode_box else 'normal') if available else 'disabled')
        if not available:self.feedback.set('纯画作，无正文')

    def read(self):
        if self.orientation.get() not in ('竖排','横排'):raise ValueError('请选择横排或竖排')
        try:count=int(self.count.get().strip())
        except ValueError:raise ValueError('每行/列字数须为0–64的整数，0表示自动') from None
        return settings({'orientation':'horizontal' if self.orientation.get()=='横排' else 'vertical',
                         'per_line':count,'center':self.center.get()})

    def read_frame_alignment(self):
        return {'center_x':self.frame_center_x.get(),'center_y':self.frame_center_y.get()}

    def load(self,value=None,frame=None):
        self.loading=True
        if self.timer is not None:self.after_cancel(self.timer);self.timer=None
        flow=settings(value)
        self.orientation.set('横排' if flow['orientation']=='horizontal' else '竖排')
        self.count.set(str(flow['per_line']));self.center.set(flow['center']);self.update_unit()
        self.frame_center_x.set((frame or {}).get('center_x',False))
        self.frame_center_y.set((frame or {}).get('center_y',False))
        self.feedback.set('字体大小可自由调整；预览显示实际毫米尺寸')
        self.loading=False
