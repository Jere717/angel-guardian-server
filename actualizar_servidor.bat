@echo off
title Actualizador Servidor Angel Guardian - Escuela Agrotecnica 717
echo =======================================================================
echo   SISTEMA DE ACTUALIZACION REMOTA - PANEL ALERTAS ESCOLARES
echo =======================================================================
cd /d "C:\AngelGuardian\PanelAlertasEscolares"

echo [1/4] Descargando ultimos cambios de GitHub...
git pull origin main

echo [2/4] Verificando entorno Python...
if not exist .venv (
    python -m venv .venv
)
call .venv\Scripts\activate.bat

echo [3/4] Instalando dependencias...
pip install -r requirements.txt --quiet

echo [4/4] Reiniciando servicio de Windows en puerto 8717...
nssm restart AngelGuardianServer

echo.
echo =======================================================================
echo   EL SERVIDOR SE HA ACTUALIZADO Y REINICIADO CORRECTAMENTE EN PUERTO 8717
echo =======================================================================
pause
