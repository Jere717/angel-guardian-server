# Registra el Servidor Python como un Servicio de Windows con inicio automatico en puerto 8717
$nssmPath = "C:\AngelGuardian\tools\nssm.exe"
$workDir = "C:\AngelGuardian\PanelAlertasEscolares"
$pythonExe = "$workDir\.venv\Scripts\python.exe"
$mainScript = "$workDir\main.py"

echo "Instalando Servicio AngelGuardianServer en puerto 8717..."
& $nssmPath install AngelGuardianServer "$pythonExe" "$mainScript --api --port 8717"
& $nssmPath set AngelGuardianServer AppDirectory "$workDir"
& $nssmPath set AngelGuardianServer DisplayName "Angel Guardian - Servidor Central 24/7 (Puerto 8717)"
& $nssmPath set AngelGuardianServer Description "Servicio de alertas e interconexion con la app movil"
& $nssmPath set AngelGuardianServer Start SERVICE_AUTO_START
& $nssmPath start AngelGuardianServer

echo "Servicio instalado e iniciado con exito en http://127.0.0.1:8717."
