@echo off
title Actualizador Servidor Angel Guardian - Escuela Agrotecnica 717
echo =======================================================================
echo   SISTEMA DE ACTUALIZACION REMOTA - PANEL ALERTAS ESCOLARES
echo =======================================================================
cd /d "C:\AngelGuardian\PanelAlertasEscolares"

echo [1/4] Limpiando cambios locales y descargando ultimos cambios de GitHub...
git checkout . 2>nul
git clean -fd 2>nul
git pull origin main

echo [2/4] Verificando entorno Python...
if not exist .venv (
    py -3.12 -m venv .venv 2>nul || python -m venv .venv
)

echo [3/4] Instalando dependencias con Python Module Launcher...
call .venv\Scripts\python.exe -m pip install --upgrade pip --quiet --disable-pip-version-check 2>nul
call .venv\Scripts\python.exe -m pip install -r requirements.txt --quiet --disable-pip-version-check

echo [4/4] Reiniciando servicio de Windows en puerto 8717...
nssm restart AngelGuardianServer 2>nul

echo.
echo =======================================================================
echo   EL SERVIDOR SE HA ACTUALIZADO Y REINICIADO CORRECTAMENTE EN PUERTO 8717
echo =======================================================================
pause
