# Angel Guardian - Servidor (GUI + API)

Servidor Python con FastAPI + PostgreSQL para el sistema de alertas escolares. Incluye:

- API REST para activación de dispositivos.
- GUI para envío de alertas (LAN/FCM).
- Base de datos con usuarios, activaciones, dispositivos, lecturas y mensajes.

---

## Requisitos

- Python 3.10+ (probado con 3.12)
- PostgreSQL 13+
- Acceso a internet si usas FCM
- En Linux: `python3-tk` para GUI

---

## Instalación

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
- `low_resource_mode`: aplica limites conservadores de RAM/latencia para equipos de 4GB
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

El servidor **no modifica tablas existentes**. Para agregar campos nuevos:

#### 1) Agregar columnas faltantes (si no existen)

```sql
ALTER TABLE users ADD COLUMN dni VARCHAR(32);
ALTER TABLE users ADD COLUMN first_name VARCHAR(80);
ALTER TABLE users ADD COLUMN last_name VARCHAR(80);
ALTER TABLE users ADD COLUMN initial_grade INTEGER;
CREATE UNIQUE INDEX IF NOT EXISTS users_dni_unique ON users (dni);
```

#### 2) Si ya tenías la columna `grade`, renombrar

```sql
ALTER TABLE users RENAME COLUMN grade TO initial_grade;
```

Podés verificar columnas con:

```sql
\d users
```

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

Estados posibles: `scheduled`, `sending`, `sent`, `expired`, `failed`, `cancelled`.

Nota: los envios programados se procesan cuando la API esta en ejecucion.

---

## Escalabilidad y Optimización de Base de Datos

Para asegurar que la BD soporte crecimiento a largo plazo (miles de usuarios, millones de alertas) sin problemas en pruebas o producción:

### Aplicar Mejoras
Después de actualizar el código, ejecuta el script para aplicar índices y triggers a la BD existente:

```bash
python3 apply_db_improvements.py
```

Esto creará índices, la tabla `audit_log` y triggers de auditoría sin afectar datos existentes.

### Auditoría y Recuperación
- Tabla `audit_log` para trackear cambios (INSERT/UPDATE/DELETE) en tablas críticas.
- Triggers automáticos para logging (ver `db_scalability.sql`).

### Mejoras de Rendimiento
- Ejecuta `db_scalability.sql` en PostgreSQL para triggers de auditoría.
- Configura VACUUM automático para mantener la BD optimizada.
- Monitorea queries lentas habilitando logs en `postgresql.conf`.

### Backups y Recuperación
- Backups diarios con `pg_dump`.
- Pruebas de restauración periódicas.
- Replicación (master-slave) para alta disponibilidad.

### Escalabilidad Futura
- Particionamiento por fecha en tablas grandes (e.g., `scheduled_notifications` por mes).
- Normalización de columnas JSON si el crecimiento lo requiere.
- Migración a PostgreSQL en la nube (RDS/Aurora) para auto-scaling.

Si la BD crece mucho, considera sharding o read replicas.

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

1) En la PC del servidor:

```bash
python3 main.py
```

2) En el activador:
   usar la IP privada del servidor, por ejemplo:

```
http://192.168.1.106:8000
```

Para ver IP del servidor:

```bash
ip a | rg "inet "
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
