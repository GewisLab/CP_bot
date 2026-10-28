"""Index-based selection also distinguishes repeated occurrences of the same character."""
import tkinter as tk
from tkinter import ttk


class GlyphEditControls(ttk.Frame):
    def __init__(self,parent,mode_changed,selected,reset_one,reset_all):
        super().__init__(parent)
        self.enabled=tk.BooleanVar(self,value=False);self.selection=tk.StringVar(self)
        self.metrics=tk.StringVar(self);self.items=[]
        self.mode_check=ttk.Checkbutton(self,text='逐字调整',variable=self.enabled,command=mode_changed)
        self.mode_check.pack(anchor='w',pady=4)
        self.select_box=ttk.Combobox(self,textvariable=self.selection,state='readonly',width=9)
        self.select_box.pack(fill='x',pady=4)
        self.select_box.bind('<<ComboboxSelected>>',lambda event:selected())
        buttons=ttk.Frame(self);buttons.pack(fill='x',pady=4)
        self.reset_button=ttk.Button(buttons,text='本字复位',command=reset_one)
        self.reset_button.pack(side='left',padx=3)
        self.reset_all_button=ttk.Button(buttons,text='全部单字复位',command=reset_all)
        self.reset_all_button.pack(side='left',padx=3)
        ttk.Label(self,textvariable=self.metrics,style='Muted.TLabel').pack(anchor='w',pady=5)

    def index(self):
        return self.items.index(self.selection.get()) if self.selection.get() in self.items else 0

    def select(self,index):
        if self.items:self.selection.set(self.items[min(max(0,index),len(self.items)-1)])
        self.activate()

    def activate(self):
        self.reset_button.configure(state='normal' if self.enabled.get() and self.items else 'disabled')

    def load(self,work,index=None):
        current=self.index() if index is None else index
        self.items=[f'{i+1} · {g["char"]}' for i,g in enumerate(work.get('glyphs',[]))]
        if not self.items:self.enabled.set(False);self.selection.set('')
        self.mode_check.configure(state='normal' if self.items else 'disabled')
        self.select_box.configure(state='readonly' if self.items else 'disabled')
        self.select_box.configure(values=self.items);self.select(current)
        self.reset_all_button.configure(state='normal' if work.get('manual_layout',{}).get('glyph_edits') else 'disabled')
        self.update_metrics(work,self.index())

    def update_metrics(self,work,index):
        if 0<=index<len(work.get('glyphs',[])):
            b=work['glyphs'][index]['cell_bounds']
            self.metrics.set(f'字格 {b[2]-b[0]:.1f}×{b[3]-b[1]:.1f} mm')
        else:self.metrics.set('')
