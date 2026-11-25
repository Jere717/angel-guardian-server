@echo off
cd /d C:\AngelGuardian\PanelAlertasEscolares
call .venv\Scripts\activate.bat
start .venv\Scripts\pythonw.exe main.py --gui --minimized
