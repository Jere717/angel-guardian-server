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

Ejemplo mínimo:

```json
{
  "database_url": "postgresql+psycopg2://angel_guardian_user:CLAVE@localhost:5432/angel_guardian",
  "firebase_credentials_path": "firebase/serviceAccountKey.json",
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
```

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
- `role`: student | staff
- `initial_grade`: **solo para student (1–7)**

---

## Notas

- FCM requiere credenciales válidas.
- LAN usa broadcast detectado automáticamente (`broadcast_address = auto`).

