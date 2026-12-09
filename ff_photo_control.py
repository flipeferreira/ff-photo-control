from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict, deque
from dataclasses import dataclass
import csv, hashlib, os, re, shutil, threading, queue
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageFilter, ImageOps, ImageTk
import numpy as np
import updater
from ff_workspace import parallel_results, setup_style, make_header, BG, PANEL, FIELD, TEXT, MUTED, GREEN, BORDER
import sys
from tkinter import simpledialog

@dataclass(frozen=True)
class Photo:
    path: Path
    second: datetime | None
    fraction: int | None
    signature: tuple
    @property
    def time(self):
        return self.second + timedelta(microseconds=self.fraction or 0) if self.second is not None else None

def signature(path):
    st = path.stat()
    return st.st_size, st.st_mtime_ns, st.st_ino, st.st_dev

def as_text(value):
    if isinstance(value, bytes):
        value = value.decode('ascii', errors='replace')
    return str(value or '').strip(' \x00')

def read_photo(path):
    sig = signature(path)
    with Image.open(path) as im:
        if im.format not in ('JPEG','MPO'):
            raise ValueError('Arquivo não é JPEG/MPO')
        im.seek(0)
        exif = im.getexif()
        detail = exif.get_ifd(0x8769)
        raw = as_text(detail.get(0x9003) or exif.get(0x9003))
        if not raw:
            raise ValueError('Sem DateTimeOriginal')
        second = datetime.strptime(raw, '%Y:%m:%d %H:%M:%S')
        sub = as_text(detail.get(0x9291, exif.get(0x9291)))
        fraction = int((sub + '000000')[:6]) if re.fullmatch(r'[0-9]+', sub) else None
    if signature(path) != sig:
        raise ValueError('Arquivo alterado durante a leitura')
    return Photo(path, second, fraction, sig)

def natural(path):
    return tuple((0, int(x)) if x.isdigit() else (1, x.casefold()) for x in re.split(r'(\d+)', path.name))

def select_photos(photos, limit=10, rolling=True, uniform=False):
    if limit < 1:
        raise ValueError('Limite deve ser positivo')
    groups = defaultdict(list)
    for p in photos:
        if p.second is None:
            raise ValueError('FPS exige data de captura')
        groups[p.second].append(p)
    keep, excess = [], []
    precise = bool(photos) and all(p.fraction is not None for p in photos)
    # A missing subsecond is an interval, never a fabricated exact timestamp.
    # The strict rule counts every previous accepted photo that could be
    # less than one second from the current capture.
    def bounds(p):
        if p.fraction is None:
            return p.second, p.second+timedelta(microseconds=999999)
        return p.time,p.time
    for second in sorted(groups):
        group = groups[second]
        if all(p.fraction is not None for p in group):
            group.sort(key=lambda p: (p.fraction, natural(p.path)))
        else:
            # Canon's sequential filenames are the fallback within a second.
            group.sort(key=lambda p: natural(p.path))
        n=len(group)
        if n<=limit:
            keep.extend(group)
            continue
        if uniform:
            indexes = {((n-1)*i+(limit-1)//2)//(limit-1) for i in range(limit)} if limit>1 else {n//2}
        else:
            indexes = set(range(limit))
        for i,p in enumerate(group):
            (keep if i in indexes else excess).append(p)
    if rolling:
        recent, accepted = [], []
        for p in keep:
            earliest, latest = bounds(p)
            # Do not permanently drop a prior timestamp on the basis of a
            # possibly non-monotonic fraction in a mixed EXIF group.
            recent = [(q,end) for q,end in recent if q.second >= p.second-timedelta(seconds=1)]
            possible = sum(end > earliest-timedelta(seconds=1) for q,end in recent)
            if possible>=limit:
                excess.append(p)
            else:
                recent.append((p,latest))
                accepted.append(p)
        keep=accepted
    return keep, sorted(excess,key=lambda p:(p.time,natural(p.path))), precise, max(map(len,groups.values()),default=0)

# Heuristic, not a subject-focus detector. Scores are not percentages.
SENSITIVITY = {'Conservadora': 3.0, 'Moderada': 5.0, 'Rigorosa': 8.0}

def sharpness(path):
    with Image.open(path) as im:
        im.draft('L', (1600, 1600))
        im = ImageOps.exif_transpose(im).convert('L')
        im.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        if min(im.size) < 128:
            raise ValueError('Resolução insuficiente para avaliar nitidez')
        a = np.asarray(im.filter(ImageFilter.GaussianBlur(0.7)), dtype=np.float32)
    h,w = a.shape
    a = a[h//10:h-h//10,w//10:w-w//10]
    lap = 4*a[1:-1,1:-1]-a[:-2,1:-1]-a[2:,1:-1]-a[1:-1,:-2]-a[1:-1,2:]
    tiles = [float(np.sqrt(np.mean(t*t))) for row in np.array_split(lap,4,axis=0) for t in np.array_split(row,4,axis=1)]
    return float(np.percentile(tiles,75))

def move_safe(src, dst, expected):
    # Exclusive creation: never overwrite an existing destination.
    if src.is_symlink() or signature(src) != expected:
        raise ValueError('Original mudou desde a análise')
    created = False
    try:
        try:
            os.link(src, dst)
            created = True
        except FileExistsError:
            raise
        except OSError:
            with src.open('rb') as inp, dst.open('xb') as out:
                created = True
                source_hash = hashlib.sha256()
                while chunk := inp.read(1024*1024):
                    source_hash.update(chunk)
                    out.write(chunk)
                out.flush(); os.fsync(out.fileno())
            shutil.copystat(src,dst)
            with dst.open('rb') as out:
                target_hash = hashlib.sha256()
                while chunk := out.read(1024*1024): target_hash.update(chunk)
            if source_hash.digest() != target_hash.digest():
                raise IOError('Falha na verificação da cópia')
        if signature(src) != expected:
            raise ValueError('Original mudou durante a movimentação')
        src.unlink()
    except Exception:
        if created:
            # Remove only the copy created by this operation, while original exists.
            if src.exists():
                try: dst.unlink()
                except OSError: pass
        raise

def scan_fps(source, progress=lambda *args:None):
    files=sorted((p for p in source.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.jpg','.jpeg')),key=natural)
    photos, skipped=[],[]
    def inspect(path):
        try: return read_photo(path), None
        except Exception as exc: return None, (path,str(exc))
    for i,(photo,error) in enumerate(parallel_results(files,inspect,4),1):
        if error: skipped.append(error)
        else: photos.append(photo)
        if i%25==0 or i==len(files): progress(i,len(files))
    keep,excess,precise,peak=select_photos(photos,10,True,False)
    return dict(total=len(files),keep=keep,excess=excess,precise=precise,peak=peak,skipped=skipped)

def scan_blur(photos, threshold, progress=lambda *args:None):
    candidates=[]; scores={}; errors=[]
    def inspect(p):
        try:
            if signature(p.path)!=p.signature: raise ValueError('Original alterado')
            score=sharpness(p.path)
            if signature(p.path)!=p.signature: raise ValueError('Original alterado durante a leitura')
            return p,score,None
        except Exception as exc: return p,None,str(exc)
    for i,(p,score,error) in enumerate(parallel_results(photos,inspect,4),1):
        if error is not None: errors.append((p.path,error))
        else:
            scores[p.path]=score
            if score<threshold: candidates.append(p)
        if i%10==0 or i==len(photos): progress(i,len(photos))
    return dict(candidates=sorted(candidates,key=lambda p:scores[p.path]),scores=scores,errors=errors)

def scan_blur_folder(source, threshold, progress=lambda *args:None):
    # Standalone nitidez does not require a capture timestamp or FPS selection.
    files=sorted((p for p in source.iterdir() if p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.jpg','.jpeg')),key=natural)
    photos=[]; errors=[]
    for path in files:
        try:
            try: photo=read_photo(path)
            except Exception:
                sig=signature(path)
                with Image.open(path) as im:
                    if im.format not in ('JPEG','MPO'): raise ValueError('Arquivo não é JPEG/MPO')
                    im.seek(0)
                if signature(path)!=sig: raise ValueError('Arquivo alterado durante a leitura')
                photo=Photo(path,None,None,sig)
            photos.append(photo)
        except Exception as exc: errors.append((path,str(exc)))
    result=scan_blur(photos,threshold,progress)
    result['errors']=errors+result['errors']
    return result

def approved_only(candidates, approved):
    return [p for p in candidates if p.path in approved]

def move_stage(photos, dest, reason, progress=lambda *args:None, scores=None):
    stamp=datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    report=dest/f'FF_{reason}_{stamp}.csv'; moved=0; errors=[]
    with report.open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f,delimiter=';')
        writer.writerow(['status','origem','destino','data_captura','motivo','indice_nitidez','observacao']); f.flush()
        for i,p in enumerate(photos,1):
            target=dest/p.path.name
            try:
                move_safe(p.path,target,p.signature); moved+=1; status='MOVIDA'; note=''
            except Exception as exc:
                status='ERRO'; note=str(exc); errors.append((p.path,note))
            score=(scores or {}).get(p.path)
            writer.writerow([status,str(p.path),str(target),p.time.isoformat(sep=' ') if p.time is not None else '',reason,'' if score is None else f'{score:.2f}',note]); f.flush()
            if i%10==0 or i==len(photos): progress(i,len(photos))
    return moved,errors,report

class App(tk.Tk):
    def __init__(self):
        super().__init__(); self.title('FF Photo Control • v'+updater.VERSION); self.geometry('1050x820'); self.minsize(820,700)
        self.fps_dest=None; self.fps_report=None; self.fps_moved_count=0; self.blur_only=False
        self.busy=False; self.events=queue.Queue(); self.stage='idle'; self.fps=None; self.blur=None; self.approved=set(); self.page=0; self.page_size=6; self.thumbs=[]; self.gallery=None
        self.src=tk.StringVar(); self.dst=tk.StringVar(); self.blur_dst=tk.StringVar(); self.sensitivity=tk.StringVar(value='Conservadora')
        setup_style(self)
        make_header(self,updater.VERSION)
        body=ttk.Frame(self,padding=(24,16)); body.pack(fill='both',expand=True); body.columnconfigure(0,weight=1); body.rowconfigure(10,weight=1)
        self.folder_controls=[]
        for row,label,var in [(0,'Pasta original das fotos JPEG',self.src),(2,'Pasta para excedentes de 10 FPS (apenas fluxo FPS)',self.dst),(4,'Pasta para desfoques aprovados (pode escolher depois)',self.blur_dst)]:
            ttk.Label(body,text=label,style='Section.TLabel').grid(row=row,column=0,columnspan=2,sticky='w',pady=(0,2)); entry=ttk.Entry(body,textvariable=var); entry.grid(row=row+1,column=0,sticky='ew',pady=(0,12)); btn=ttk.Button(body,text='Selecionar…',command=lambda v=var:self.pick(v)); btn.grid(row=row+1,column=1,padx=(8,0),pady=(0,12)); self.folder_controls.append((entry,btn))
        opts=ttk.Frame(body); opts.grid(row=6,column=0,columnspan=2,sticky='ew'); ttk.Label(opts,text='10 FPS  •  Sensibilidade de nitidez:',style='Muted.TLabel').pack(side='left'); self.combo=ttk.Combobox(opts,textvariable=self.sensitivity,values=list(SENSITIVITY),width=15,state='readonly'); self.combo.pack(side='left',padx=8)
        actions=ttk.Frame(body); actions.grid(row=7,column=0,columnspan=2,sticky='ew',pady=9)
        self.start=ttk.Button(actions,text='01  Analisar FPS',style='Green.TButton',command=self.start_fps); self.start.pack(side='left',fill='x',expand=True)
        self.fps_move=ttk.Button(actions,text='02  Mover excedentes',command=self.start_fps_move); self.fps_move.pack(side='left',fill='x',expand=True,padx=5)
        self.blur_start=ttk.Button(actions,text='Só nitidez',style='Green.TButton',command=self.start_blur_only); self.blur_start.pack(side='left',fill='x',expand=True,padx=(0,5))
        self.review=ttk.Button(actions,text='03  Revisar desfoques',command=self.open_gallery); self.review.pack(side='left',fill='x',expand=True)
        self.bar=ttk.Progressbar(body,mode='determinate'); self.bar.grid(row=8,column=0,columnspan=2,sticky='ew')
        self.progress_text=ttk.Label(body,text='Pronto para iniciar',style='Muted.TLabel'); self.progress_text.grid(row=9,column=0,columnspan=2,sticky='w',pady=(5,6))
        self.output=tk.Text(body,height=8,wrap='word',font=('Arial',12),bg=PANEL,fg=TEXT,padx=16,pady=12,relief='flat',highlightthickness=1,highlightbackground=BORDER,highlightcolor=BORDER); self.output.grid(row=10,column=0,columnspan=2,sticky='nsew')
        self.reset=ttk.Button(body,text='Nova triagem',command=self.new_run); self.reset.grid(row=11,column=0,columnspan=2,sticky='e',pady=(8,0))
        self.show('Escolha a pasta original. Use Analisar FPS para o fluxo completo ou Só nitidez para analisar todos os JPEGs diretamente.\nA pasta de excedentes é necessária apenas no fluxo FPS.\nNenhum desfoque será movido sem sua aprovação individual.\nApenas JPEGs da pasta selecionada, sem subpastas.')
        self.update_button=ttk.Button(body,text='Verificar atualizações…',command=self.check_updates); self.update_button.grid(row=11,column=0,sticky='w',pady=(8,0))
        self.update_controls(); self.protocol('WM_DELETE_WINDOW',self.close); self.after(80,self.poll)
    def check_updates(self):
        if self.busy or self.stage not in ('idle','done','error'): return
        try:
            updater.current_bundle()
            repo=updater.get_repo()
            if not repo:
                raw=simpledialog.askstring('Canal de atualização','Informe o endereço do seu repositório público no GitHub.\nUse apenas um repositório que você controla e confia.',parent=self)
                if not raw: return
                repo=updater.repo_name(raw)
                if not messagebox.askyesno('Confiar no canal',f'Confiar em {repo} para instalar futuras versões? Quem controla este repositório controla o código instalado.',parent=self): return
                updater.save_repo(repo)
            self.show('Consultando versões publicadas em '+repo+'…')
            self.work(lambda progress:updater.check(repo),'update_checked')
        except Exception as exc: messagebox.showerror('Atualizações',str(exc),parent=self)
    def show(self,text):
        self.output.configure(state='normal'); self.output.delete('1.0','end'); self.output.insert('end',text); self.output.configure(state='disabled')
    def pick(self,var):
        p=filedialog.askdirectory(parent=self.gallery if self.gallery else self)
        if p: var.set(p)
    def close(self):
        if self.busy: messagebox.showwarning('Em processamento','Não feche durante a movimentação.',parent=self)
        else: self.destroy()
    def new_run(self):
        if self.busy:return
        if self.stage not in ('idle','done','error') and not messagebox.askyesno('Nova triagem','Abandonar esta revisão? As fotos já movidas não retornarão automaticamente.'):return
        self.stage='idle'; self.fps=None; self.blur=None; self.fps_dest=None; self.fps_report=None; self.fps_moved_count=0; self.blur_only=False; self.approved.clear(); self.bar['value']=0; self.progress_text.configure(text='Pronto para iniciar'); self.show('Selecione as pastas e inicie uma nova triagem.'); self.update_controls()
    def update_controls(self):
        for i,pair in enumerate(self.folder_controls):
            enabled=not self.busy and (self.stage=='idle' or (i==2 and self.stage=='review'))
            for w in pair: w.configure(state='normal' if enabled else 'disabled')
        self.combo.configure(state='readonly' if not self.busy and self.stage=='idle' else 'disabled')
        for w,st in [(self.start,'idle'),(self.blur_start,'idle'),(self.fps_move,'fps_ready'),(self.review,'review')]: w.configure(state='normal' if not self.busy and self.stage==st else 'disabled')
        self.reset.configure(state='disabled' if self.busy else 'normal')
        self.update_button.configure(state='normal' if not self.busy and self.stage in ('idle','done','error') else 'disabled')
    def work(self,fn,kind):
        self.busy=True; self.update_controls(); self.bar['value']=0; self.progress_text.configure(text='Processando…')
        def run():
            try: self.events.put((kind,fn(lambda i,n:self.events.put(('progress',(i,n))))))
            except Exception as exc: self.events.put(('error',str(exc)))
        threading.Thread(target=run,daemon=True).start()
    def folder(self,value):
        if not value.strip(): raise ValueError('Escolha uma pasta.')
        p=Path(value).expanduser().resolve()
        if not p.is_dir(): raise ValueError('A pasta não existe: '+str(p))
        return p
    def start_fps(self):
        try:
            self.source=self.folder(self.src.get()); self.fps_dest=self.folder(self.dst.get()); self.threshold=SENSITIVITY[self.sensitivity.get()]
            if self.source==self.fps_dest: raise ValueError('Origem e excedentes devem ser pastas diferentes.')
        except Exception as exc: messagebox.showerror('Pastas',str(exc)); return
        self.blur_only=False; self.fps_report=None; self.fps_moved_count=0
        self.show('Etapa 1: lendo EXIF e selecionando até 10 FPS…'); self.work(lambda progress:scan_fps(self.source,progress),'fps_ready')
    def start_blur_only(self):
        if self.busy or self.stage!='idle': return
        try:
            self.source=self.folder(self.src.get())
            self.threshold=SENSITIVITY[self.sensitivity.get()]
        except Exception as exc: messagebox.showerror('Pasta original',str(exc),parent=self); return
        self.blur_only=True; self.fps=None; self.fps_dest=None; self.fps_report=None; self.fps_moved_count=0
        self.show('Análise independente: verificando a nitidez de todos os JPEGs da pasta. Nenhum arquivo será movido nesta etapa.')
        self.work(lambda progress:scan_blur_folder(self.source,self.threshold,progress),'blur_ready')
    def start_fps_move(self):
        r=self.fps
        if not messagebox.askyesno('Confirmar etapa 1',f'Mover {len(r["excess"])} fotos excedentes para:\n{self.fps_dest}\n\nEm seguida, analisar nitidez das {len(r["keep"])} fotos mantidas?'): return
        self.show('Movendo excedentes de FPS…'); self.work(lambda progress:move_stage(r['excess'],self.fps_dest,'FPS',progress),'fps_moved')
    def start_blur(self):
        self.show(f'Etapa 2: analisando nitidez das {len(self.fps["keep"])} fotos mantidas. Excedentes não serão analisados.'); self.work(lambda progress:scan_blur(self.fps['keep'],self.threshold,progress),'blur_ready')
    def open_gallery(self):
        if self.gallery or self.stage!='review': return
        win=tk.Toplevel(self); win.configure(bg=BG); self.gallery=win; win.title('Revisar fotos suspeitas de desfoque'); win.geometry('920x740'); win.minsize(680,600); win.transient(self); win.grab_set()
        def close():
            win.destroy(); self.gallery=None; self.thumbs=[]; self.show_review_summary()
        win.protocol('WM_DELETE_WINDOW',close)
        ttk.Label(win,text='Marque apenas as fotos que você confirma estarem desfocadas.',font=('Arial',13,'bold'),wraplength=650).pack(pady=(10,4))
        self.review_status=ttk.Label(win); self.review_status.pack()
        self.grid=ttk.Frame(win,padding=5); self.grid.pack(fill='both',expand=True)
        nav=ttk.Frame(win,padding=5); nav.pack(fill='x'); self.prev=ttk.Button(nav,text='← Anterior',command=lambda:self.change_page(-1)); self.prev.pack(side='left'); self.page_label=ttk.Label(nav); self.page_label.pack(side='left',expand=True); self.next=ttk.Button(nav,text='Próxima →',command=lambda:self.change_page(1)); self.next.pack(side='right')
        foot=ttk.Frame(win,padding=6); foot.pack(fill='x'); ttk.Button(foot,text='Fechar revisão (sem mover)',command=close).pack(side='left'); self.confirm_blur=ttk.Button(foot,text='Mover aprovadas…',style='Green.TButton',command=self.start_blur_move); self.confirm_blur.pack(side='right')
        self.render_page()
    def change_page(self,delta): self.page+=delta; self.render_page()
    def review_count(self):
        self.review_status.configure(text=f'{len(self.blur["candidates"])} suspeitas • {len(self.approved)} aprovadas para mover • demais permanecem')
        self.confirm_blur.configure(state='normal' if self.approved else 'disabled')
    def toggle(self,p,var):
        if var.get(): self.approved.add(p.path)
        else: self.approved.discard(p.path)
        self.review_count()
    def render_page(self):
        for child in self.grid.winfo_children(): child.destroy()
        self.thumbs=[]; items=self.blur['candidates']; pages=max(1,(len(items)+self.page_size-1)//self.page_size); self.page=max(0,min(self.page,pages-1)); self.page_label.configure(text=f'Página {self.page+1} de {pages}')
        self.prev.configure(state='normal' if self.page else 'disabled'); self.next.configure(state='normal' if self.page+1<pages else 'disabled')
        for col in range(3): self.grid.columnconfigure(col,weight=1,uniform='tile')
        for row in range(2): self.grid.rowconfigure(row,weight=1)
        for i,p in enumerate(items[self.page*self.page_size:(self.page+1)*self.page_size]):
            tile=ttk.Frame(self.grid,padding=4,relief='solid',borderwidth=1); tile.grid(row=i//3,column=i%3,sticky='nsew',padx=3,pady=3)
            label=ttk.Label(tile,text='Prévia indisponível',anchor='center'); label.pack(fill='both',expand=True)
            var=tk.BooleanVar(value=p.path in self.approved); cb=ttk.Checkbutton(tile,text='Confirmar desfoque',variable=var,command=lambda p=p,v=var:self.toggle(p,v)); cb.pack()
            try:
                if signature(p.path)!=p.signature: raise ValueError('Foto alterada')
                with Image.open(p.path) as im:
                    im.draft('RGB',(600,600)); im=ImageOps.exif_transpose(im); im.thumbnail((210,158)); pic=ImageTk.PhotoImage(im)
                self.thumbs.append(pic); label.configure(image=pic,text=''); label.bind('<Button-1>',lambda e,p=p:self.zoom(p))
            except Exception:
                self.approved.discard(p.path); var.set(False); cb.configure(state='disabled')
            ttk.Label(tile,text=p.path.name,wraplength=195).pack(); ttk.Button(tile,text='Ampliar',command=lambda p=p:self.zoom(p)).pack()
        self.review_count()
    def zoom(self,p):
        win=tk.Toplevel(self.gallery); win.configure(bg=BG); win.title(p.path.name+' — Prévia ampliada'); win.geometry('900x700'); win.transient(self.gallery)
        panel=ttk.Label(win,anchor='center'); panel.pack(fill='both',expand=True)
        try:
            with Image.open(p.path) as im:
                im.draft('RGB',(1500,1500)); im=ImageOps.exif_transpose(im); im.thumbnail((850,590)); pic=ImageTk.PhotoImage(im)
            panel.configure(image=pic); panel.image=pic
        except Exception as exc: panel.configure(text=str(exc))
        ttk.Button(win,text='Fechar',command=win.destroy).pack(pady=8); win.grab_set(); win.wait_window(); self.gallery.grab_set()
    def fps_summary(self):
        if self.blur_only: return 'Modo independente: controle FPS não executado.\n'
        return f'Excedentes FPS movidos: {self.fps_moved_count}.\nRelatório FPS: {self.fps_report}\n'+(f'ATENÇÃO: {len(self.fps["skipped"])} JPEGs sem leitura EXIF válida permaneceram fora da contagem; limite não certificado para toda a pasta.\n' if self.fps and self.fps['skipped'] else '')
    def show_review_summary(self):
        if self.blur is not None:
            self.show(self.fps_summary()+f'Nitidez: {len(self.blur["scores"])} fotos avaliadas, {len(self.blur["candidates"])} suspeitas.\n{len(self.approved)} aprovadas para mover. {len(self.blur["errors"])} falhas de análise (preservadas).\nReabra a galeria para revisar ou mover somente as aprovadas.')
    def start_blur_move(self):
        if not self.approved: return
        parent=self.gallery or self
        if not self.blur_dst.get().strip(): self.pick(self.blur_dst)
        try:
            dest=self.folder(self.blur_dst.get())
            if dest in (self.source,self.fps_dest): raise ValueError('Escolha uma pasta diferente da origem e do destino FPS, se utilizado.')
        except Exception as exc: messagebox.showerror('Pasta de desfoques',str(exc),parent=parent); self.blur_dst.set(''); return
        selected=approved_only(self.blur['candidates'],self.approved)
        if not messagebox.askyesno('Confirmar desfoques',f'Mover APENAS {len(selected)} fotos que você marcou para:\n{dest}\n\nTodas as outras permanecerão na origem.',parent=parent):return
        if self.gallery: self.gallery.destroy(); self.gallery=None; self.thumbs=[]
        self.show('Movendo somente as fotos aprovadas…'); self.work(lambda progress:move_stage(selected,dest,'DESFOQUE_APROVADO',progress,self.blur['scores']),'done')
    def poll(self):
        try:
            while True:
                kind,data=self.events.get_nowait()
                if kind=='progress':
                    i,n=data; self.bar['maximum']=max(n,1); self.bar['value']=i; self.progress_text.configure(text=f'{i/n:.0%}  •  {i:,} / {n:,}' if n else 'Concluído'); continue
                self.busy=False
                self.progress_text.configure(text='Etapa concluída' if kind!='error' else 'Operação interrompida')
                if kind=='update_checked':
                    if data is None:
                        self.show('Você já está na versão mais recente publicada.'); messagebox.showinfo('Atualizações','Nenhuma atualização disponível.',parent=self)
                    elif messagebox.askyesno('Nova versão',f'Versão instalada: {updater.VERSION}\nNova versão: {data["tag"]}\nTamanho: {data["size"]/1024**2:.1f} MB\n\n{data["notes"]}\n\nBaixar e instalar? O aplicativo será reiniciado.',parent=self):
                        self.show('Baixando e verificando a atualização…'); self.work(lambda progress:updater.prepare_update(data,progress),'update_prepared')
                    else: self.show('Atualização adiada.')
                elif kind=='update_prepared':
                    try:
                        updater.launch_install(data); self.destroy(); return
                    except Exception as exc:
                        self.show('Não foi possível iniciar a instalação: '+str(exc)); messagebox.showerror('Atualizações',str(exc),parent=self)
                elif kind=='fps_ready':
                    self.fps=data; self.stage='fps_ready'; r=data
                    self.show(f'JPEG encontrados: {r["total"]}\nManter para etapa 2: {len(r["keep"])}\nExcedentes: {len(r["excess"])}\nFalhas de leitura/ignoradas: {len(r["skipped"])} (preservadas, sem análise de nitidez).\nPico por segundo do relógio: {r["peak"]}. '+('Janela móvel de 1 segundo aplicada; primeiros disparos mantidos.' if r['precise'] else 'Janela móvel conservadora: frações ausentes tratadas como horários incertos; pode separar fotos adicionais.')+(('\nATENÇÃO: não é possível certificar o FPS das fotos com falha de leitura. Elas permanecerão na origem, fora da contagem. Confira: '+', '.join(p.name for p,e in r['skipped'][:15])+('…' if len(r['skipped'])>15 else '')) if r['skipped'] else '')+'\nClique em Mover excedentes para iniciar a próxima etapa.')
                elif kind=='fps_moved':
                    moved,errors,report=data; self.fps_moved_count=moved; self.fps_report=report
                    if errors:
                        self.stage='error'; self.show(f'Etapa FPS interrompida: {moved} movidas, {len(errors)} falhas. A nitidez NÃO foi iniciada.\nRelatório: {report}\n'+'\n'.join(f'{p.name}: {e}' for p,e in errors[:15])+'\nResolva as falhas antes de iniciar nova triagem.')
                    else: self.start_blur()
                elif kind=='blur_ready':
                    self.blur=data; self.stage='review'; self.approved.clear(); self.page=0; self.show_review_summary()
                    if data['candidates']: self.open_gallery()
                    else: self.stage='done'; self.show(self.fps_summary()+f'Concluído: nenhuma suspeita de desfoque detectada. {len(data["errors"])} falhas preservadas.')
                elif kind=='done':
                    moved,errors,report=data; self.stage='done'; self.show(self.fps_summary()+f'Concluído.\nDesfoques aprovados movidos: {moved}\nFalhas na movimentação: {len(errors)}\nRelatório desfoque: {report}\n'+'\n'.join(f'{p.name}: {e}' for p,e in errors[:15])); messagebox.showinfo('Concluído',f'{moved} desfoques aprovados movidos. {len(errors)} falhas.')
                elif kind=='error':
                    self.stage='error'; self.show('Operação interrompida: '+data+'\nVerifique as pastas e relatórios antes de repetir.'); messagebox.showerror('Erro',data)
                self.update_controls()
        except queue.Empty: pass
        self.after(80,self.poll)

if __name__=='__main__':
    if '--self-test' in sys.argv:
        assert np.sum([1,2]) == 3
        assert Image.new('RGB',(10,10)).size == (10,10)
        root=tk.Tk(); root.withdraw(); root.update_idletasks(); root.destroy()
    else: App().mainloop()
