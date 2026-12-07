#!/bin/bash
cd "$(dirname "$0")" || exit 1
if ! command -v python3 >/dev/null; then echo 'Instale Python 3.11 ou superior em https://www.python.org/downloads/macos/'; read -r; exit 1; fi
python3 -c 'import sys, tkinter; assert sys.version_info >= (3,10)' || { echo 'Instale Python 3.10+ com Tkinter pelo python.org.'; read -r; exit 1; }
[ -x .venv/bin/python ] || python3 -m venv .venv || exit 1
.venv/bin/python -c 'import PIL, numpy, certifi' 2>/dev/null || .venv/bin/python -m pip install -r requirements.txt || exit 1
.venv/bin/python ff_photo_control.py
