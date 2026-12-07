@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (set "PY=python") else (set "PY=py -3")
%PY% -c "import sys, tkinter; assert sys.version_info >= (3,10)" || goto erro
if not exist .venv\Scripts\python.exe %PY% -m venv .venv || goto erro
.venv\Scripts\python.exe -c "import PIL, numpy, certifi" 2>nul || .venv\Scripts\python.exe -m pip install -r requirements.txt || goto erro
.venv\Scripts\python.exe ff_photo_control.py
if errorlevel 1 goto erro
exit /b 0
:erro
echo Instale Python 3.10 ou superior em https://www.python.org/downloads/ e tente novamente.
pause
exit /b 1
