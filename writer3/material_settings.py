"""Persistent desktop library endpoint; uploads belong to the web application."""
import json
import os
import tkinter as tk
from tkinter import ttk

DEFAULT_LIBRARY_URL = 'https://wutisy.xyz/cp-bot-materials/'


def settings_path(app):
    return app.provider_store.path.with_name('material-service.json')


def library_url(app):
    try:
        value = json.loads(settings_path(app).read_text('utf-8'))['url']
    except (OSError, ValueError, KeyError, TypeError):
        value = os.environ.get('CP_BOT_LIBRARY_URL') or DEFAULT_LIBRARY_URL
    return value


def build_library_settings(app, parent):
    from .material_client import MaterialClient
    frame = ttk.LabelFrame(parent, text='意象素材库服务', padding=10)
    frame.pack(fill='x', pady=12)
    variable = tk.StringVar(frame, value=library_url(app))
    ttk.Label(frame, text='服务器地址（桌面检索，网页上传与管理）').pack(anchor='w')
    ttk.Entry(frame, textvariable=variable).pack(fill='x', pady=6)
    message = tk.StringVar(frame)
    def save():
        value = variable.get().strip() or DEFAULT_LIBRARY_URL
        MaterialClient(value)
        path = settings_path(app)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'url': value}, ensure_ascii=False), 'utf-8')
        temporary.replace(path)
        variable.set(value); message.set('已保存；轨迹组合下次检索立即使用此地址。')
    ttk.Button(frame, text='保存素材库地址', command=lambda: app.guard(save)).pack(anchor='w')
    ttk.Label(frame, textvariable=message, wraplength=550).pack(fill='x', pady=4)
