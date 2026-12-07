"""Bounded parallel work and the FF dark interface palette."""
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
import os
import tkinter as tk
from tkinter import ttk

BG='#101411'
PANEL='#1a211c'
FIELD='#242d26'
TEXT='#eef5ee'
MUTED='#a8b9ab'
GREEN='#87f05d'
BORDER='#35473a'

def parallel_results(items, fn, workers):
    # Bounded batches avoid thousands of pending tasks and large memory use.
    if not items:
        return
    count=min(len(items),workers,max(1,os.cpu_count() or 1))
    if count==1:
        for item in items:
            yield fn(item)
        return
    iterator=iter(items)
    with ThreadPoolExecutor(max_workers=count) as pool:
        while True:
            batch=list(islice(iterator,count*4))
            if not batch:
                break
            yield from pool.map(fn,batch)

def setup_style(root):
    root.configure(bg=BG)
    root.option_add('*TCombobox*Listbox.background', FIELD)
    root.option_add('*TCombobox*Listbox.foreground', TEXT)
    root.option_add('*TCombobox*Listbox.selectBackground', '#346a3d')
    root.option_add('*TCombobox*Listbox.selectForeground', TEXT)
    style=ttk.Style(root)
    style.theme_use('clam')
    style.configure('.',font=('Arial',12),background=BG,foreground=TEXT)
    style.configure('TFrame',background=BG)
    style.configure('Panel.TFrame',background=PANEL)
    style.configure('TLabel',background=BG,foreground=TEXT)
    style.configure('Panel.TLabel',background=PANEL,foreground=TEXT)
    style.configure('Muted.TLabel',foreground=MUTED)
    style.configure('Section.TLabel',foreground=GREEN,font=('Arial',11,'bold'))
    style.configure('TButton',background=FIELD,foreground=TEXT,bordercolor=BORDER,lightcolor=FIELD,darkcolor=FIELD,padding=(13,10),font=('Arial',11,'bold'))
    style.map('TButton',background=[('disabled',PANEL),('active','#334738')],foreground=[('disabled','#78877b')])
    style.configure('Green.TButton',background=GREEN,foreground=BG,bordercolor=GREEN,lightcolor=GREEN,darkcolor=GREEN)
    style.map('Green.TButton',background=[('disabled',PANEL),('active','#b1ff91')],foreground=[('disabled','#78877b')])
    style.configure('TEntry',fieldbackground=FIELD,foreground=TEXT,insertcolor=TEXT,bordercolor=BORDER,padding=8)
    style.map('TEntry',fieldbackground=[('disabled',PANEL)],foreground=[('disabled',MUTED)])
    style.configure('TCombobox',fieldbackground=FIELD,background=FIELD,foreground=TEXT,arrowcolor=GREEN,bordercolor=BORDER,padding=6)
    style.map('TCombobox',fieldbackground=[('readonly',FIELD),('disabled',PANEL)],foreground=[('readonly',TEXT),('disabled',MUTED)],selectbackground=[('readonly',FIELD)],selectforeground=[('readonly',TEXT)])
    style.configure('TCheckbutton',background=BG,foreground=TEXT,indicatorbackground=FIELD,indicatorforeground=GREEN)
    style.map('TCheckbutton',background=[('active',BG)],foreground=[('disabled',MUTED)])
    style.configure('Horizontal.TProgressbar',troughcolor=FIELD,background=GREEN,bordercolor=BG,lightcolor=GREEN,darkcolor=GREEN,thickness=9)
    style.configure('TSeparator',background=BORDER)
    return style

def make_header(root,version):
    header=tk.Frame(root,bg=PANEL,padx=24,pady=18)
    header.pack(fill='x')
    brand=tk.Frame(header,bg=PANEL)
    brand.pack(fill='x')
    tk.Label(brand,text='FF',font=('Arial',28,'bold italic'),fg=GREEN,bg=PANEL).pack(side='left',padx=(0,14))
    titles=tk.Frame(brand,bg=PANEL)
    titles.pack(side='left',fill='x',expand=True)
    tk.Label(titles,text='PHOTO CONTROL',font=('Arial',23,'bold'),fg=TEXT,bg=PANEL).pack(anchor='w')
    tk.Label(titles,text='WORKSPACE  /  TRIAGEM ESPORTIVA',font=('Arial',10,'bold'),fg=MUTED,bg=PANEL).pack(anchor='w')
    tk.Label(brand,text='v'+version,font=('Arial',11,'bold'),fg=GREEN,bg=FIELD,padx=11,pady=6).pack(side='right')
    steps=tk.Frame(header,bg=PANEL)
    steps.pack(fill='x',pady=(15,0))
    for i,(number,title) in enumerate([('01','Controle FPS'),('02','Nitidez'),('03','Revisão')]):
        steps.columnconfigure(i,weight=1,uniform='step')
        tile=tk.Frame(steps,bg=FIELD,padx=10,pady=8)
        tile.grid(row=0,column=i,sticky='ew',padx=(0,6) if i<2 else 0)
        tk.Label(tile,text=number,font=('Arial',11,'bold'),fg=GREEN,bg=FIELD).pack(side='left',padx=(0,8))
        tk.Label(tile,text=title,font=('Arial',11,'bold'),fg=TEXT,bg=FIELD).pack(side='left')
