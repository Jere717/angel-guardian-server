# Base de datos - Windows

## 1. Crear la base de datos en PostgreSQL

1) Abre PowerShell o el símbolo del sistema.

2) Ejecuta `psql` con el usuario `postgres`:

```powershell
psql -U postgres
```

3) Crea la base de datos y el usuario:

```sql
CREATE USER angel_guardian_user WITH PASSWORD 'CLAVE';
CREATE DATABASE angel_guardian OWNER angel_guardian_user;
GRANT ALL PRIVILEGES ON DATABASE angel_guardian TO angel_guardian_user;
\q
```

4) En `config.json`, ajusta `database_url` con tus credenciales:

```json
{
  "database_url": "postgresql+psycopg2://angel_guardian_user:CLAVE@localhost:5432/angel_guardian"
}
```

## 2. ¿Qué falta después de crear la BD?

- No es necesario crear tablas manualmente.
- Al iniciar el servidor Python, las tablas se generan automáticamente.

## 3. Eliminar la base de datos completamente

```powershell
psql -U postgres
```

```sql
DROP DATABASE IF EXISTS angel_guardian;
DROP ROLE IF EXISTS angel_guardian_user;
\q
```

Luego crea la base y el usuario otra vez como en el paso 1.

## 4. Borrar solo los datos de la base de datos

```powershell
psql -U postgres -d angel_guardian
```

```sql
TRUNCATE TABLE users RESTART IDENTITY CASCADE;
TRUNCATE TABLE devices RESTART IDENTITY CASCADE;
TRUNCATE TABLE activations RESTART IDENTITY CASCADE;
TRUNCATE TABLE messages RESTART IDENTITY CASCADE;
TRUNCATE TABLE reads RESTART IDENTITY CASCADE;
TRUNCATE TABLE message_audiences RESTART IDENTITY CASCADE;
TRUNCATE TABLE reading_confirmations RESTART IDENTITY CASCADE;
TRUNCATE TABLE message_read_statistics RESTART IDENTITY CASCADE;
TRUNCATE TABLE operational_alert_credits RESTART IDENTITY CASCADE;
TRUNCATE TABLE scheduled_notifications RESTART IDENTITY CASCADE;
TRUNCATE TABLE audit_log RESTART IDENTITY CASCADE;
\q
```

> Ajusta los nombres de tabla si tu esquema cambia.

## 5. Notas rápidas

- El servidor genera tablas automáticamente si la base de datos existe.
- Necesitas que la base de datos `angel_guardian` exista antes de correr la aplicación.
- Si usas otro usuario o nombre de BD, cambia `database_url` en `config.json`.
