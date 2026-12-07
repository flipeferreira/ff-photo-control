#!/bin/bash
set -eu
cd "$(dirname "$0")"
trap 'echo "Falha na instalação. A versão anterior foi preservada quando possível. Envie o erro acima."; read -r' ERR
python3 -c 'import sys,tkinter; assert sys.version_info >= (3,10)'
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt 'pyinstaller>=6.11,<7'
.venv/bin/python build_mac.py
"dist/FF Photo Control.app/Contents/MacOS/FF Photo Control" --self-test
DEST='/Applications/FF Photo Control.app'
if [ ! -w /Applications ]; then mkdir -p "$HOME/Applications"; DEST="$HOME/Applications/FF Photo Control.app"; fi
STAGE="${DEST}.new-$$.app"
BACKUP="${DEST}.backup-$(date +%Y%m%d-%H%M%S)"
# User must quit the old app before running this installer.
/usr/bin/ditto 'dist/FF Photo Control.app' "$STAGE"
/usr/bin/codesign --verify --deep --strict "$STAGE"
if [ -e "$DEST" ]; then /bin/mv "$DEST" "$BACKUP"; fi
if ! /bin/mv "$STAGE" "$DEST"; then if [ -e "$BACKUP" ]; then /bin/mv "$BACKUP" "$DEST"; fi; exit 1; fi
/usr/bin/open -n "$DEST"
echo "Instalado em $DEST. Versão anterior, se existente: $BACKUP"
