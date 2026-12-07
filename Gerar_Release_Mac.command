#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 -c 'import platform, tkinter, sys; assert sys.version_info >= (3,10); assert platform.machine()=="arm64", "Use Python nativo ARM64"'
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -c 'import platform; assert platform.machine()=="arm64"'
.venv/bin/python -m pip install -r requirements.txt 'pyinstaller>=6.11,<7'
.venv/bin/python -m unittest discover -v
.venv/bin/python build_mac.py
"dist/FF Photo Control.app/Contents/MacOS/FF Photo Control" --self-test
# Generate atomically; leave any previously generated ZIP untouched on failure.
OUT=FF-Photo-Control-macos-arm64.zip
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
/usr/bin/ditto -c -k --norsrc --keepParent "dist/FF Photo Control.app" "$TMP/$OUT"
.venv/bin/python -c 'import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); assert z.testzip() is None' "$TMP/$OUT"
mv "$TMP/$OUT" "$OUT"
echo "Pacote pronto: $PWD/$OUT"
/usr/bin/open -R "$PWD/$OUT"
