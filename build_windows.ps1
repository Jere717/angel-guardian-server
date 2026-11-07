$ErrorActionPreference = "Stop"

if ($env:OS -ne "Windows_NT") {
    throw "La compilación del ejecutable Windows debe realizarse en Windows."
}

$ProjectRoot = $PSScriptRoot
$BuildEnvironment = Join-Path $ProjectRoot ".build-venv"
$BuildPython = Join-Path $BuildEnvironment "Scripts\python.exe"

if (-not (Test-Path $BuildPython)) {
    py -3.12 -m venv $BuildEnvironment
    if ($LASTEXITCODE -ne 0) {
        throw "No se pudo crear el entorno virtual de compilación."
    }
}

& $BuildPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "No se pudo actualizar pip en el entorno de compilación."
}
& $BuildPython -m pip install -r (Join-Path $ProjectRoot "requirements.txt") `
    -r (Join-Path $ProjectRoot "requirements-build.txt")
if ($LASTEXITCODE -ne 0) {
    throw "No se pudieron instalar las dependencias de compilación."
}
& $BuildPython -c "import struct, sys; assert sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8"
if ($LASTEXITCODE -ne 0) {
    throw "Se requiere Python 3.12 de 64 bits para compilar."
}

Push-Location $ProjectRoot
try {
    & $BuildPython -m PyInstaller --clean --noconfirm angel_guardian_server.spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller no pudo compilar el servidor."
    }
    Copy-Item -LiteralPath (Join-Path $ProjectRoot "config.example.json") `
        -Destination (Join-Path $ProjectRoot "dist\AngelGuardianServidor\config.example.json") `
        -Force
}
finally {
    Pop-Location
}

Write-Host "Ejecutable listo en dist\AngelGuardianServidor\AngelGuardianServidor.exe"
