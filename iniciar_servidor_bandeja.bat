@echo off
cd /d "%~dp0"
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
if exist .venv\Scripts\pythonw.exe (
    start .venv\Scripts\pythonw.exe main.py --gui --minimized
) else (
    start pythonw.exe main.py --gui --minimized 2>nul || start python main.py --gui --minimized
)
