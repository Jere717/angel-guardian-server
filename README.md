# PanelAlertasEscolares

Sistema de alertas escolares por LAN y Firebase Cloud Messaging (FCM), con interfaz grafica y modo CLI.

## Requisitos

- Python 3.10+ (probado con 3.12)
- Acceso a internet si usas FCM
- En Windows, Python suele incluir Tkinter (GUI). En Linux puede requerir `python3-tk`.

## Entorno virtual

Crear y activar el entorno virtual:

```bash
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1

# Windows (CMD)
.\.venv\Scripts\activate.bat

# Linux / macOS
source .venv/bin/activate
```

Instalar dependencias:

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Si `pip` no esta disponible:

```bash
python -m ensurepip --upgrade
```

## Configuracion

- Usa `config.example.json` como base y guardalo como `config.json`.
- Para FCM necesitas un JSON de credenciales (por defecto `firebase/serviceAccountKey.json`).
- Tambien puedes sobreescribir por variables de entorno:

```bash
SAE_FIREBASE_CREDENTIALS=...  # ruta al JSON
SAE_FCM_TOPIC=school_alerts
SAE_LAN_PORT=5005
SAE_BROADCAST_ADDRESS=<broadcast>
```

## Ejecucion

### Interfaz grafica (GUI)

```bash
python main.py --gui
```

Si no pasas argumentos, tambien abre la GUI por defecto:

```bash
python main.py
```

### Linea de comandos (CLI)

```bash
python main.py --cli --title "Alerta" --message "Mensaje" --event-id "evento-123"
```

Opciones utiles:

- `--no-fcm` o `--no-lan` para deshabilitar un canal.
- `--fcm-only` o `--lan-only` para enviar por un solo canal.
- `--credentials` para apuntar a otro JSON.
- `--config` para usar otro archivo de configuracion.

## Ejecutar en otra PC (solo Python instalado)

1. Copiar el proyecto completo (o clonar el repositorio).
2. Crear y activar el entorno virtual.
3. Instalar dependencias con `pip install -r requirements.txt`.
4. Crear `config.json` desde `config.example.json`.
5. Colocar el JSON de credenciales en `firebase/serviceAccountKey.json` (o usar `--credentials`).
6. Ejecutar con `python main.py --gui` o `python main.py --cli`.

Si no vas a usar FCM, puedes:

- Desactivar en `config.json` (`"enable_fcm": false`), o
- Ejecutar con `--no-fcm`.

## Crear .exe con interfaz grafica (PyInstaller)

Recomendacion: compilar en Windows para obtener un `.exe` nativo.

1. Crear y activar el entorno virtual.
2. Instalar dependencias y PyInstaller:

```bash
pip install -r requirements.txt
pip install pyinstaller
```

3. Generar el ejecutable (sin consola):

```bash
pyinstaller --noconsole --onefile --name PanelAlertasEscolares main.py
```

El ejecutable quedara en `dist/PanelAlertasEscolares.exe`.

### Config y credenciales junto al .exe (recomendado)

- Copia `config.json` y la carpeta `firebase/` junto al `.exe`.
- Si necesitas usar otra ruta, usa `--config` y `--credentials`.

### Incluir archivos dentro del .exe (opcional)

Si deseas empaquetar `config.json` y credenciales dentro del ejecutable:

```bash
pyinstaller --noconsole --onefile --name PanelAlertasEscolares \
  --add-data "config.json;." \
  --add-data "firebase/serviceAccountKey.json;firebase" \
  main.py
```

Nota: Esto incorpora el JSON de credenciales al `.exe`. Considera los riesgos de seguridad antes de distribuirlo.

## Notas

- `firebase_admin` es la unica dependencia externa. Si no esta instalada, el envio FCM se marca como "no disponible" y LAN sigue funcionando.
- Si la GUI no abre en Linux, instala `python3-tk`.
