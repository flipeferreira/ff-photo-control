"""GitHub public release updater, macOS only. No photographs leave the machine."""
import hashlib, json, os, platform, plistlib, re, shutil, ssl, stat, subprocess, sys, tempfile, zipfile
from pathlib import Path, PurePosixPath
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
import certifi

VERSION='0.6.2'
APP='FF Photo Control.app'
BUNDLE_ID='br.com.ffphotocontrol.app'
SUPPORT=Path.home()/'Library'/'Application Support'/'FF Photo Control'
CONFIG=SUPPORT/'updates.json'
MAX_SIZE=600*1024*1024

def version(s):
    if not isinstance(s,str) or not re.fullmatch(r'v?\d+\.\d+\.\d+',s): raise ValueError('Versão inválida: use vX.Y.Z')
    return tuple(map(int,s.lstrip('v').split('.')))

def repo_name(s):
    s=s.strip().rstrip('/')
    if s.startswith('https://github.com/'): s=s[19:]
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]+',s) or s.split('/')[1] in ('.','..'): raise ValueError('Informe usuario/repositorio ou https://github.com/usuario/repositorio.')
    return s

def get_repo():
    if not CONFIG.exists(): return ''
    return repo_name(json.loads(CONFIG.read_text())['repo'])

def save_repo(repo):
    SUPPORT.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=SUPPORT)
    with os.fdopen(fd,'w') as f: json.dump({'repo':repo_name(repo)},f)
    os.replace(tmp,CONFIG)

def request(url):
    return urlopen(Request(url,headers={'User-Agent':'FF-Photo-Control/'+VERSION,'Accept':'application/vnd.github+json'}),timeout=30,context=ssl.create_default_context(cafile=certifi.where()))

def architecture():
    # Native machine architecture, including when launched under Rosetta.
    a=platform.machine()
    if sys.platform=='darwin' and a=='x86_64':
        r=subprocess.run(['/usr/sbin/sysctl','-n','hw.optional.arm64'],capture_output=True,text=True)
        if r.stdout.strip()=='1': a='arm64'
    if a not in ('arm64','x86_64'): raise ValueError('Arquitetura não suportada.')
    return a

def parse_release(data,repo,arch,current=VERSION):
    tag=data['tag_name']
    if data.get('draft') or data.get('prerelease') or version(tag)<=version(current): return None
    filename=f'FF-Photo-Control-macos-{arch}.zip'
    asset=next((a for a in data['assets'] if a['name']==filename),None)
    if not asset: raise ValueError('A nova versão não contém um pacote para seu Mac.')
    digest=asset.get('digest') or ''
    if not re.fullmatch(r'sha256:[a-fA-F0-9]{64}',digest): raise ValueError('GitHub não forneceu SHA-256: download recusado.')
    expected=f'https://github.com/{repo}/releases/download/{tag}/{filename}'
    if asset['browser_download_url'].casefold()!=expected.casefold(): raise ValueError('Endereço de download inesperado.')
    size=asset['size']
    if not isinstance(size,int) or not 0<size<=MAX_SIZE: raise ValueError('Tamanho de atualização inválido.')
    return {'tag':tag,'url':expected,'digest':digest[7:].lower(),'size':size,'notes':str(data.get('body') or '')[:1200]}

def check(repo):
    repo=repo_name(repo)
    with request(f'https://api.github.com/repos/{repo}/releases/latest') as r:
        raw=r.read(2*1024*1024+1)
    if len(raw)>2*1024*1024: raise ValueError('Resposta grande demais.')
    return parse_release(json.loads(raw),repo,architecture())

def extract_bundle(archive,root):
    # Reject traversal, special files, duplicate entries and symlink parents.
    with zipfile.ZipFile(archive) as z:
        entries={}; links={}; total=0
        for i in z.infolist():
            raw=i.filename.rstrip('/')
            p=PurePosixPath(raw)
            if not p.parts or p.parts[0]!=APP or raw.startswith('/') or '\\' in raw or any(x in ('','..','.') for x in raw.split('/')) or p in entries: raise ValueError('Caminho inválido no ZIP.')
            mode=i.external_attr>>16; kind=stat.S_IFMT(mode)
            if kind not in (0,stat.S_IFREG,stat.S_IFDIR,stat.S_IFLNK): raise ValueError('Tipo de arquivo inválido.')
            total+=i.file_size
            if total>2*1024**3 or len(entries)>50000: raise ValueError('Pacote expandido grande demais.')
            entries[p]=(i,mode)
            if kind==stat.S_IFLNK:
                if i.file_size>4096: raise ValueError('Link grande demais.')
                target=z.read(i).decode('utf-8'); t=PurePosixPath(target)
                if t.is_absolute() or '\\' in target or '\x00' in target: raise ValueError('Link inválido.')
                parts=list(p.parent.parts)
                for part in t.parts:
                    if part=='..':
                        if len(parts)<=1: raise ValueError('Link fora do aplicativo.')
                        parts.pop()
                    elif part!='.': parts.append(part)
                links[p]=target
        for p in entries:
            if any(parent in links for parent in p.parents): raise ValueError('Arquivo dentro de link simbólico.')
        for p,(i,mode) in entries.items():
            out=root.joinpath(*p.parts)
            if p in links: continue
            if i.is_dir() or stat.S_ISDIR(mode): out.mkdir(parents=True,exist_ok=True)
            else:
                out.parent.mkdir(parents=True,exist_ok=True)
                with z.open(i) as src,out.open('xb') as dst: shutil.copyfileobj(src,dst)
                out.chmod((mode&0o777) or 0o644)
        for p,target in links.items():
            out=root.joinpath(*p.parts); out.parent.mkdir(parents=True,exist_ok=True); out.symlink_to(target)
        bundle=root/APP
        for p in links:
            if not root.joinpath(*p.parts).resolve().is_relative_to(bundle.resolve()): raise ValueError('Link resolve fora do aplicativo.')
        return bundle

def current_bundle():
    if sys.platform!='darwin' or not getattr(sys,'frozen',False): raise ValueError('Instale a versão .app para atualizar por aqui.')
    p=Path(sys.executable).resolve().parents[2]
    if p.suffix!='.app' or not p.is_dir(): raise ValueError('Aplicativo instalado não encontrado.')
    if not os.access(p.parent,os.W_OK): raise ValueError('Pasta sem permissão de gravação. Use a pasta Aplicativos do seu usuário.')
    return p

def external_env():
    env=os.environ.copy()
    for k in list(env):
        if k.startswith(('_PYI','DYLD_')) or k in ('PYINSTALLER_RESET_ENVIRONMENT','TCL_LIBRARY','TK_LIBRARY','PYTHONHOME','PYTHONPATH'): env.pop(k,None)
    return env

def prepare_update(release,progress=lambda *a:None):
    installed=current_bundle()
    SUPPORT.mkdir(parents=True,exist_ok=True)
    tmp=Path(tempfile.mkdtemp(prefix='update-',dir=SUPPORT))
    try:
        archive=tmp/'update.zip'; digest=hashlib.sha256(); n=0
        with request(release['url']) as r, archive.open('xb') as f:
            if urlsplit(r.geturl()).scheme!='https': raise ValueError('Download sem HTTPS.')
            while chunk:=r.read(1024*1024):
                n+=len(chunk)
                if n>release['size']: raise ValueError('Download maior que o esperado.')
                digest.update(chunk); f.write(chunk); progress(n,release['size'])
        if n!=release['size'] or digest.hexdigest()!=release['digest']: raise ValueError('SHA-256 ou tamanho incorreto. Instalação cancelada.')
        bundle=extract_bundle(archive,tmp/'extract')
        with (bundle/'Contents'/'Info.plist').open('rb') as f: info=plistlib.load(f)
        if info.get('CFBundleIdentifier')!=BUNDLE_ID or version(info.get('CFBundleShortVersionString'))!=version(release['tag']) or info.get('CFBundleExecutable')!='FF Photo Control': raise ValueError('Identidade ou versão do pacote inválida.')
        env=external_env()
        subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(bundle)],check=True,capture_output=True,env=env,timeout=120)
        subprocess.run([str(bundle/'Contents'/'MacOS'/'FF Photo Control'),'--self-test'],check=True,capture_output=True,env=env,timeout=90)
        return tmp,bundle,installed
    except Exception:
        shutil.rmtree(tmp,ignore_errors=True); raise

# Run independently of the application so it can be closed before replacement.
HELPER=r'''#!/bin/bash
set -eu
old="$1"; new="$2"; work="$3"; pid="$4"; log="$5"
exec >>"$log" 2>&1
stage="${old}.new-$$.app"; backup="${old}.backup-$(date +%Y%m%d-%H%M%S)-$$"
notify() { /usr/bin/osascript -e 'on run argv' -e 'display alert (item 1 of argv) message (item 2 of argv)' -e 'end run' "$1" "$2" >/dev/null 2>&1 || true; }
restore() { if [ -e "$backup" ] && [ ! -e "$old" ]; then /bin/mv "$backup" "$old" || true; fi; }
trap 'restore; notify "Atualização interrompida" "A versão anterior foi preservada. Consulte o log em Application Support/FF Photo Control."' ERR
for i in {1..60}; do if ! /bin/kill -0 "$pid" 2>/dev/null; then break; fi; /bin/sleep 1; done
if /bin/kill -0 "$pid" 2>/dev/null; then notify "Atualização cancelada" "O aplicativo ainda está aberto."; exit 1; fi
/usr/bin/ditto "$new" "$stage"
/usr/bin/codesign --verify --deep --strict "$stage"
/bin/mv "$old" "$backup"
if ! /bin/mv "$stage" "$old"; then restore; notify "Falha" "A versão anterior foi preservada."; exit 1; fi
if ! /usr/bin/open -n "$old"; then /bin/mv "$old" "$stage"; restore; /usr/bin/open "$old" || true; notify "Falha" "A versão anterior foi restaurada."; exit 1; fi
/bin/rm -rf "$work"
notify "FF Photo Control atualizado" "A versão anterior foi guardada ao lado do aplicativo com o sufixo .backup."
'''

def launch_install(prepared):
    tmp,bundle,installed=prepared
    script=tmp/'install.sh'; script.write_text(HELPER)
    subprocess.Popen(['/bin/bash',str(script),str(installed),str(bundle),str(tmp),str(os.getpid()),str(SUPPORT/'update.log')],env=external_env(),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
