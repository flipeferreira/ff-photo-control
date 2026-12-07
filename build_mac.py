import subprocess,sys,plistlib
from pathlib import Path
from updater import VERSION,BUNDLE_ID
root=Path(__file__).resolve().parent
# Generate a spec so the bundle metadata carries the semantic release version.
subprocess.run([str(Path(sys.executable).parent/'pyi-makespec'),'--windowed','--onedir','--name','FF Photo Control','--osx-bundle-identifier',BUNDLE_ID,'--icon',str(root/'FF.icns'),str(root/'ff_photo_control.py')],cwd=root,check=True)
spec=root/'FF Photo Control.spec'
s=spec.read_text(); marker='bundle_identifier='
if marker not in s: raise RuntimeError('BUNDLE spec not generated')
s=s.replace(marker,f'version={VERSION!r},\n    '+marker,1); spec.write_text(s)
subprocess.run([sys.executable,'-m','PyInstaller','--clean','--noconfirm',str(spec)],cwd=root,check=True)
app=root/'dist'/'FF Photo Control.app'
with (app/'Contents'/'Info.plist').open('rb') as f: info=plistlib.load(f)
assert info['CFBundleShortVersionString']==VERSION
subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(app)],check=True)
