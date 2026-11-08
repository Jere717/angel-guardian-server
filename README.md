# Angel Guardian - Servidor (GUI + API)

Servidor Python con FastAPI + PostgreSQL para el sistema de alertas escolares. Incluye:

- API REST para activación de dispositivos.
- GUI para envío de alertas (LAN/FCM).
- Base de datos con usuarios, activaciones, dispositivos, lecturas y mensajes.

---

## Requisitos

- Python 3.12 de 64 bits recomendado (la suite se desarrolla en Linux; Windows no se ha ejecutado en este entorno)
- PostgreSQL 13+
- Acceso a internet si usas FCM
- Tkinter (incluido en el instalador oficial de Python para Windows; en Linux puede requerir `python3-tk`)

---

## Instalación

### Windows 10/11 (64 bits)

Instala Python 3.12 de 64 bits desde python.org, incluyendo Tcl/Tk, y PostgreSQL 13 o posterior.
En PowerShell, desde la carpeta del proyecto:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Configura la base PostgreSQL en `config.json` con el driver `postgresql+psycopg2://...`.
Permite la aplicación en el Firewall de Windows solo en redes privadas; para el uso LAN se
requieren TCP 8000 y UDP 5005–5008. La confirmación del firewall y el acceso a la red deben
validarse en el equipo de destino. No instales la aplicación dentro de `C:\Program Files` si
necesitas guardar configuración o respaldos junto al programa.

El modo de bajo recurso no limita la memoria del proceso. En el servidor evita generar un log de
depuración de autenticación; no cambia la sincronización ni acelera los reintentos LAN. En equipos
de 4 GB se recomienda mantener PostgreSQL en otro equipo y verificar el consumo sostenido en
Windows con las funciones reales antes de producción.

La bandeja de Windows ofrece restaurar el Centro de Operaciones, abrir el editor de alerta y salir
con confirmación. Cerrar la ventana la oculta y mantiene activa la API; salir desde la bandeja
detiene la API y las tareas programadas. «Preparar alerta» nunca despacha directamente. La bandeja se habilita solo en Windows 10/11;
en Ubuntu el cierre de ventana conserva el comportamiento normal hasta validar un backend
compatible con su entorno gráfico.

### Empaquetar como ejecutable Windows

El proyecto incluye un spec de PyInstaller en modo **onedir** (una carpeta de distribución,
no un único archivo), que conserva los archivos estáticos del mapa y recoge dependencias con
carga dinámica. La compilación debe hacerse en Windows con Python 3.12 de 64 bits; compilar en
Linux no genera un ejecutable Windows. Desde PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\build_windows.ps1
```

El resultado queda en `dist\AngelGuardianServidor\`; distribuye la carpeta completa. El script
copia allí `config.example.json` como plantilla, no como configuración activa. La configuración
de cada usuario se guarda en
`%LOCALAPPDATA%\AngelGuardian\Servidor\config.json`, y los logs rotativos en su subcarpeta
`logs`. Copia `config.example.json` a esa ruta y completa la configuración fuera de la carpeta
del ejecutable. No incluyas `config.json`, tokens, credenciales Firebase ni secretos dentro de
la distribución. Una ruta relativa de credenciales Firebase se interpreta desde la carpeta del
archivo de configuración. También puede indicarse otra configuración con `AG_CONFIG_PATH`.

El build no inicia el servidor ni envía alertas. Antes de instalarlo en la escuela, hay que
probar la carpeta compilada en Windows y confirmar GUI, bandeja, permisos de Firewall,
PostgreSQL, credenciales y recursos en el equipo de destino.

### Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Si falta Tkinter (GUI):

```bash
sudo apt install -y python3-tk
```

---

## Configuración

Copia `config.example.json` a `config.json` y edita según tu entorno:

- `database_url`: conexión a PostgreSQL
- `firebase_credentials_path`: credenciales FCM (JSON)
- `broadcast_address`: `auto` para detectar broadcast
- `low_resource_mode`: reduce el registro de depuración de autenticación; no limita RAM ni modifica la sincronización
- `api_base_url`: URL de la API usada por la GUI para programar envios
- `trigger_auth_token`: token para autorizar el gateway remoto (`/api/v1/trigger_alert`)

Ejemplo mínimo:

```json
{
  "database_url": "postgresql+psycopg2://angel_guardian_user:CLAVE@localhost:5432/angel_guardian",
  "firebase_credentials_path": "firebase/serviceAccountKey.json",
  "low_resource_mode": false,
  "enable_fcm": true,
  "enable_lan": true
}
```

Variables de entorno opcionales:

```
DATABASE_URL=...
FIREBASE_CREDENTIALS_PATH=...
LAN_PORT=5005
BROADCAST_ADDRESS=auto
ENABLE_FCM=true|false
ENABLE_LAN=true|false
LOW_RESOURCE_MODE=true|false
TRIGGER_AUTH_TOKEN=...
```

En **Configuración** puedes exportar o importar un paquete ZIP con `config.json`,
`quick_messages.json` y `test_quick_messages.json`. El paquete contiene secretos de
configuración; guárdalo de forma privada. Las credenciales Firebase indicadas por
`firebase_credentials_path` no se incluyen y deben copiarse por separado.

Si ejecutas la GUI/dispatcher local con `app/config.py`, también puedes sobrescribirlo con `SAE_LOW_RESOURCE_MODE=true|false`.

---

## Base de datos

### A) Si es una instalación nueva

1) Crear usuario y base:

```bash
sudo -u postgres psql
```

```sql
CREATE USER angel_guardian_user WITH PASSWORD 'CLAVE';
CREATE DATABASE angel_guardian OWNER angel_guardian_user;
GRANT ALL PRIVILEGES ON DATABASE angel_guardian TO angel_guardian_user;
\q
```

2) Configurar `database_url` en `config.json`.

3) Al iniciar el servidor, **las tablas se crean automáticamente**.

---

### B) Si la base ya existía

Antes de actualizar, realiza y verifica un respaldo de PostgreSQL. Al iniciar, el servidor
crea tablas faltantes y aplica un conjunto limitado de cambios de compatibilidad para columnas,
índices y zonas geográficas. No es un gestor de migraciones versionadas: no asumas que cualquier
esquema antiguo puede actualizarse automáticamente. Si la verificación o actualización falla,
el servidor ahora se detiene y deja el error en su registro; no sigas forzando el inicio ni
elimines datos para resolverlo.

Prueba la actualización primero sobre una restauración de la base en un entorno de ensayo.
Comprueba que el servicio inicia y que los datos anteriores siguen accesibles antes de actualizar
la base de producción. Para un cambio de esquema nuevo, agrega una migración versionada y su
procedimiento de reversión/recuperación antes del despliegue; no dependas de editar tablas
manualmente durante una jornada escolar.

---

## Ejecutar servidor

### GUI + API (modo recomendado)

```bash
python3 main.py
```

### Solo API

```bash
python3 main.py --api
```

### Solo GUI

```bash
python3 main.py --gui
```

API disponible en:

```
http://<IP_DEL_SERVIDOR>:8000/docs
```

---

## Gateway remoto (App Android)

Endpoints:

- `GET /api/v1/status` Estado del servidor.
- `POST /api/v1/trigger_alert` Dispara una alerta (LAN/FCM) desde la app.

La respuesta de estado incluye `data.hosting_sync` para supervisar el sondeo de Nube PHP. El
sincronizador mantiene una cadencia mínima de 15 segundos; ante fallos transitorios aumenta
gradualmente la espera hasta 60 segundos. Para errores de configuración o respuestas inválidas
la pausa puede alcanzar 5 minutos. Ante HTTP 429 respeta `Retry-After` (hasta 24 horas) para no
agravar un límite del hosting. Estas pausas afectan solo la sincronización con PHP, no el envío
local por LAN ni la API del servidor. El dashboard del Centro de Operaciones muestra el estado,
los fallos consecutivos y el próximo intento. El sincronizador secundario de estados también
respeta `Retry-After` ante HTTP 429/503.

Autenticación:

- Header obligatorio: `Authorization: Bearer <token>` (o `Authorization: <token>`)
- Compatibilidad: también se acepta `X-Auth-Token`, `X-Gatillador-Token` o `auth_token` en el JSON, **pero actualmente el servidor igual exige `Authorization`**.

Payload ejemplo:

```json
{
  "targets": ["estudiantes", "personal", "familiar"],
  "modes": ["lan", "fcm"],
  "alert": {
    "title": "Alerta de Emergencia",
    "message": "Evacuación inmediata al punto de encuentro.",
    "event_id": "EV-999",
    "message_id": "MSG-20240520-1234"
  }
}
```

Notas:

- `modes` acepta `lan`/`fcm` sin importar mayúsculas/minúsculas.
- `event_id` es opcional: si no se envía, el servidor genera uno.
- `message_id` es opcional: si no se envía, el servidor lo genera.

Mapping:

- `estudiantes` -> LAN `lan_port_estudiante` (default `5005`), FCM `fcm_topic_students` (default `alerts_estudiante`)
- `personal` -> LAN `lan_port_personal` (default `5006`), FCM `fcm_topic_staff` (default `alerts_personal`)
- `familiar` -> LAN `lan_port_familiar` (default `5007`), FCM `fcm_topic_families` (default `alerts_familia`)

Si queres usar otro puerto (ej. `5000`):

```bash
python3 main.py --api --port 5000
```

---

## Envios programados

La API permite programar notificaciones que se guardan en la base y se procesan en segundo plano.
Si el servidor estuvo apagado y la hora programada queda fuera de la ventana de gracia, el envio
se marca como **expirado** (no se envia).
No hay expiracion por mensaje: la ventana de gracia es global.

Estados posibles: `scheduled`, `sending`, `sent`, `partial`, `expired`, `failed`,
`cancelled`. `partial` significa que al menos un canal confirmó el despacho y otro
falló; no se reintenta automáticamente para no duplicar el canal que sí respondió.

Nota: los envios programados se procesan cuando la API esta en ejecucion.
Para una operación escolar de 08:00 a 16:00, el equipo debe permanecer encendido hasta que
se despachen las tareas previstas. Una tarea cuya hora pase mientras la API está apagada expira
al superar la ventana de gracia; no se enviará automáticamente al reiniciar ni durante un feriado
si el servidor permanece apagado. Revisar la cola al inicio de cada jornada y reprogramar
explícitamente cualquier tarea expirada. La API no impone un horario de despacho: si sigue activa,
enviará las tareas programadas también fuera de 08:00–16:00. No dejar tareas fuera de horario o de
feriados sin una decisión operativa explícita.

La portada de la GUI reúne el editor de despacho inmediato, las confirmaciones de lectura y la
programación. Su tabla distingue el origen **Python** de **Nube PHP** y permite cancelar una
programación seleccionada en la cola correspondiente. La cola remota se consulta mediante
`GET schedules/cloud/list` y admite cancelación individual mediante `POST schedules/cloud/cancel`.
Si la consulta PHP falla, las filas locales siguen disponibles y la interfaz indica que la cola
remota no pudo verificarse.

La GUI ofrece dos despachadores mutuamente excluyentes:

- **Local (Python):** la programacion queda en la base local y utiliza los canales seleccionados
  (LAN y/o FCM). Aparece en el historial local y requiere que la API/scheduler Python este activo
  a la hora del envio.
- **Nube PHP (FCM unicamente):** crea solamente una programacion en el hosting PHP; no crea una
  tarea de despacho local, no utiliza LAN y no aparece en el historial local de Python. La GUI la
  muestra en la tabla combinada mientras siga pendiente. Depende de que el cron del hosting procese
  la cola; el endpoint remoto no expone en esta lista las tareas ya procesadas.

Si la GUI no logra confirmar la respuesta de Nube PHP, comprueba la cola remota antes de volver
a programar: el hosting podria haber aceptado la solicitud aunque se haya perdido la respuesta.
La opcion Nube no es un failover automatico ni una copia adicional de la programacion local.

## Diagnóstico operativo

La portada muestra recomendaciones ante API inaccesible, credenciales Firebase ausentes,
rechazos HTTP, límites del hosting y fallos de sincronización. La sincronización informa el
último resultado, los fallos consecutivos y el próximo reintento; una desconexión transitoria no
debe resolverse creando una segunda cola ni repitiendo un despacho cuyo resultado sea incierto.

Una configuración JSON mal formada, tipos incompatibles, intervalos fuera de rango o puertos LAN
duplicados se reportan con el nombre del archivo/ajuste y el rango esperado. Corrige el ajuste
señalado y reinicia. Si la API no inicia por credenciales o PostgreSQL, consulta el registro de
inicio: el sistema no cambia a una base de respaldo ni considera saludable una sincronización que
no haya confirmado procesamiento.

Para envios inmediatos, la confirmacion muestra el contenido, la audiencia y los canales
exactos. El resultado distingue despacho completo, parcial y no confirmado. Una respuesta
exitosa del canal no demuestra que cada dispositivo haya recibido, mostrado o leido la alerta.
Ante un timeout no se reintenta ni se hace fallback automatico: verifica Actividad antes de
decidir. Solo ante una conexion rechazada puede elegirse explicitamente el despacho local; este
puede quedar fuera del registro central. Los rechazos de autenticacion o configuracion no habilitan
el fallback.

El cierre global solo se procesa cuando la API detecta una emergencia o simulacro activo y
reutiliza los canales y destinatarios registrados para esa alerta; no amplia silenciosamente la
audiencia a toda la institucion. Los cierres se registran como pendientes durante el despacho y
solo pasan a `ALL_CLEAR` con resultado completo. Si el resultado queda parcial o fallido, la crisis
sigue activa y se puede reintentar el mismo cierre con el mismo identificador y audiencia; un cierre
completo, pendiente o en curso no se vuelve a despachar.

---

## Respaldo de Base de Datos

La sección **Configuración** permite exportar la base operativa con `pg_dump` en formato
custom y valida el archivo con `pg_restore --list`. Para importar, verifica primero el archivo,
crea y valida un respaldo de seguridad de la base destino y luego restaura los objetos del
archivo en una sola transacción. Si la base destino no está vacía, los objetos incluidos en el
respaldo pueden ser eliminados o reemplazados; los objetos que no estén en el archivo pueden
permanecer. La operación necesita `pg_dump` y `pg_restore` instalados y permisos PostgreSQL
suficientes. Evita escrituras desde otras instancias durante la restauración.

Antes de reinstalar Ubuntu, exporta el `.dump` a un medio externo. Conserva también el paquete
ZIP de configuración y las credenciales Firebase en un lugar seguro. La restauración desde la
GUI no sustituye a un plan de respaldo automático ni a una prueba periódica de recuperación en
una instancia separada.

## Respaldo de mapas tácticos

En **Situación geográfica** abre el editor y usa **Respaldo del mapa táctico** para exportar
el perfil seleccionado a un archivo `.agmap.json` o importar uno. La importación crea un perfil
nuevo y lo activa; los perfiles ya existentes y sus zonas se conservan. El formato incluye el
nombre del perfil y las geometrías de sus zonas, y se valida antes de guardarlo. El editor vuelve
a cargar el perfil importado inmediatamente; el mapa táctico abierto actualiza sus zonas en un
máximo aproximado de 30 segundos, sin reiniciar el servidor.

Al importar un paquete de configuración se actualizan inmediatamente los controles y plantillas
de la GUI, pero los servicios que cargan settings al iniciar requieren reiniciar el servidor para
usar valores nuevos. Tras restaurar PostgreSQL, reinicia el servidor antes de continuar operando.

## Crear y actualizar la aplicación Windows

**Herramienta recomendada: PyInstaller en modo `onedir`.** Ya está configurado en
`angel_guardian_server.spec` y `build_windows.ps1`. Se distribuye la carpeta completa
`dist\AngelGuardianServidor\`, no solo el `.exe`. Para este proyecto es más práctico que un único
archivo: arranca sin extraer todo a una carpeta temporal y facilita diagnosticar dependencias.

1. En un equipo Windows 10/11 de 64 bits, instala Python 3.12 de 64 bits y Tcl/Tk.
2. Abre PowerShell en la carpeta del proyecto y ejecuta:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\build_windows.ps1
   ```

3. Comprueba el resultado en `dist\AngelGuardianServidor\AngelGuardianServidor.exe`.
   Prueba el paquete en una PC de ensayo con la misma versión de Windows y arquitectura
   de la escuela. La compilación no valida PostgreSQL, Firebase, red, Firewall ni envía alertas.
4. Distribuye la carpeta completa mediante un canal controlado. No distribuyas configuración
   activa, claves, credenciales Firebase ni archivos de la base.

### Publicar una actualización

1. Detén el servidor y respalda PostgreSQL; verifica que el respaldo se pueda restaurar.
2. Construye una carpeta nueva con el script anterior y pruébala contra una copia de ensayo de
   la base. No uses la base de producción para probar despachos.
3. En el equipo escolar, conserva `%LOCALAPPDATA%\AngelGuardian\Servidor\` (configuración y
   registros) y reemplaza solo la carpeta del programa por la nueva versión. No sobrescribas
   ni borres la configuración del usuario.
4. Inicia y verifica el diagnóstico, la conexión a PostgreSQL y el estado de sincronización.
   Si el código actualizó el esquema, no vuelvas a una versión anterior sin restaurar/verificar
   la base o aplicar un procedimiento de reversión compatible.

No hay actualizador automático: cada versión se compila, prueba y distribuye de forma controlada.
El proyecto aún no fija todas las dependencias con un archivo de bloqueo; para builds repetibles
en el tiempo, registra las versiones de Python y paquetes usadas en cada publicación.

## Estado real de preparación para producción

**Todavía no se puede certificar como listo para producción.** Las pruebas automatizadas locales
no reemplazan la compilación ni la operación real en Windows 10/11. Antes de activar el sistema,
hay que validar en ensayo el paquete, el Firewall, la base restaurada, Firebase, el mecanismo de
sincronización y recuperación, los respaldos y la operación diaria en la PC final. Los envíos
reales quedan fuera de estas verificaciones.

La base PostgreSQL local requiere cambios de compatibilidad en el arranque cuando viene de
versiones anteriores. La base PHP se define por separado en `api_hosting_php/database.sql`;
esta revisión no requirió ni ejecutó cambios en MySQL/MariaDB ni en PostgreSQL. Consulta también
`api_hosting_php/README.md` antes de actualizar el hosting.

Si usas la GUI para programar, ajusta `api_base_url` en `config.json`
o la variable `SAE_API_BASE_URL` para que apunte a la API correcta.

En la GUI ahora hay un panel para programar fecha/hora y ver el historial de envios.

### Endpoints

- `POST /api/schedules` Crear envio programado.
- `GET /api/schedules` Listar envios programados (con historial).
- `GET /api/schedules/{id}` Ver detalle.
- `DELETE /api/schedules/{id}` Cancelar (solo estado `scheduled`).
- `POST /api/schedules/cancel` Cancelar todos los `scheduled`.

Payload basico:

```json
{
  "title": "Simulacro",
  "body": "Evacuar por salida principal",
  "sendAt": "2026-02-17T14:30:00Z",
  "topics": ["school_alerts"],
  "sendLAN": true,
  "sendFCM": true
}
```

`sendAt` debe ser ISO 8601 con zona horaria; si es naive se asume UTC.

Para enviar a todos:

```json
{
  "title": "Alerta general",
  "body": "Mensaje para todos",
  "sendAt": "2026-02-17T15:00:00Z",
  "sendAll": true,
  "sendLAN": true,
  "sendFCM": true
}
```

Opcionalmente podes definir `lanPorts`.
La ventana de gracia es global y se controla con `SCHEDULE_GRACE_SECONDS`.

### Variables de entorno (API)

```
SCHEDULE_POLL_SECONDS=5
SCHEDULE_GRACE_SECONDS=60
SCHEDULE_MAX_BATCH=25
```

## Uso en la misma PC

- Servidor + Activador en la misma PC:
  - API: `http://localhost:8000`

---

## Uso en PCs separadas (misma red)

El Activador rechaza HTTP para direcciones remotas. `main.py` sirve HTTP sin TLS, así que para
conectar otra PC se requiere publicar la API mediante un proxy inverso con TLS y certificado
confiable; configurar el Activador con esa URL HTTPS. No usar la IP privada con HTTP para
autenticarse desde otra PC.

1) En la PC del servidor, iniciar la API según la configuración del proxy inverso:

```bash
python3 main.py
```

2) En el activador, configurar la URL HTTPS del proxy, por ejemplo:

```
https://servidor-escuela.example
```

---

## Campos de usuario

- `dni`
- `first_name`
- `last_name`
- `role`: estudiante | personal | familiar
- `initial_grade`: **solo para estudiante (1–7)**

---

## Notas

- FCM requiere credenciales válidas.
- LAN usa broadcast detectado automáticamente (`broadcast_address = auto`).
