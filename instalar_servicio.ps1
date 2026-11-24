# Ejecutar como Administrador
$nssmPath = "C:\AngelGuardian\tools\nssm.exe"
$workDir = "C:\AngelGuardian\PanelAlertasEscolares"
$pythonExe = "$workDir\.venv\Scripts\python.exe"
$logDir = "$workDir\logs"

# Crear carpeta de logs si no existe
if (!(Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }

Write-Host "Instalando Servicio AngelGuardianServer en puerto 8717..." -ForegroundColor Cyan

# 1. Instalar apuntando solo al ejecutable
& $nssmPath install AngelGuardianServer "$pythonExe"

# 2. Definir carpeta de trabajo y argumentos limpios (-u evita retraso en logs)
& $nssmPath set AngelGuardianServer AppDirectory "$workDir"
& $nssmPath set AngelGuardianServer AppParameters "-u main.py --api --port 8717"

# 3. Metadatos e inicio automático
& $nssmPath set AngelGuardianServer DisplayName "Angel Guardian - Servidor Central 24/7 (Puerto 8717)"
& $nssmPath set AngelGuardianServer Description "Servicio de alertas e interconexion con la app movil"
& $nssmPath set AngelGuardianServer Start SERVICE_AUTO_START

# 4. Guardar logs y rotarlos automáticamente (evita discos llenos)
& $nssmPath set AngelGuardianServer AppStdout "$logDir\service_out.log"
& $nssmPath set AngelGuardianServer AppStderr "$logDir\service_err.log"
& $nssmPath set AngelGuardianServer AppRotateFiles 1
& $nssmPath set AngelGuardianServer AppRotateOnline 1
& $nssmPath set AngelGuardianServer AppRotateBytes 5242880 # Rota al llegar a 5 MB

# 5. Iniciar servicio
& $nssmPath start AngelGuardianServer

Write-Host "Servicio instalado e iniciado con exito en http://127.0.0.1:8717" -ForegroundColor Green
