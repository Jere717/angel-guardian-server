# Configuracion General (Servidor + Activador) - Directo y corto

Todo se configura en **JSON externos** al `.exe`. No tocas codigo.

---

## 1) Regla clave (URL)

`127.0.0.1` **es solo cuando todo esta en la misma PC**.  
Si el Activador esta en otra PC, debe usar la **IP real del servidor**.

---

## 2) Encontrar la IP del servidor (rapido)

### Windows
`ipconfig` -> busca `IPv4 Address`

### Ubuntu / Linux
`ip a` o `hostname -I`

### macOS
`ifconfig`

Esa IP es la que usan los otros equipos.

---

## 3) Caso 1 (TODO en la misma PC)

### Servidor `config.json`
```json
{
  "database_url": "postgresql+psycopg2://angel_guardian_user:CLAVE@localhost:5432/angel_guardian",
  "broadcast_address": "auto",
  "enable_lan": true,
  "enable_fcm": true,
  "api_base_url": "http://127.0.0.1:8000"
}
```

### Activador `settings.json`
```json
{
  "base_url": "http://127.0.0.1:8000",
  "auto_refresh": true,
  "refresh_seconds": 30,
  "window_geometry": ""
}
```

---

## 4) Caso 2 (Servidor en PC A, Activador en PC B)

### PC A (Servidor)
`config.json`:
```json
{
  "database_url": "postgresql+psycopg2://angel_guardian_user:CLAVE@localhost:5432/angel_guardian",
  "broadcast_address": "auto",
  "enable_lan": true,
  "enable_fcm": true,
  "api_base_url": "http://127.0.0.1:8000"
}
```

### PC B (Activador)
`settings.json`:
```json
{
  "base_url": "http://IP_REAL_DEL_SERVIDOR:8000",
  "auto_refresh": true,
  "refresh_seconds": 30,
  "window_geometry": ""
}
```

**No uses `127.0.0.1` en el Activador si esta en otra PC.**

---

## 5) Base de datos (PostgreSQL) - imprescindible

La BD **NO viene en el programa**. Debes instalar PostgreSQL.

### Instalar

#### Windows
Instalador oficial de PostgreSQL.

#### Ubuntu / Debian
```bash
sudo apt update
sudo apt install -y postgresql postgresql-contrib
sudo systemctl enable --now postgresql
```

#### macOS
```bash
brew install postgresql
brew services start postgresql
```

### Crear usuario y base
```sql
CREATE USER angel_guardian_user WITH PASSWORD 'CLAVE';
CREATE DATABASE angel_guardian OWNER angel_guardian_user;
GRANT ALL PRIVILEGES ON DATABASE angel_guardian TO angel_guardian_user;
```

### Importante (credenciales)
El `database_url` en `config.json` **debe usar el mismo usuario y clave** que creaste en PostgreSQL en **esa PC**.  
Si cambiaste usuario/clave o nombre de la BD, **actualiza `database_url`** para que coincida.

> El servidor crea **tablas automaticamente**, pero **no crea la BD**.
> Esto significa: **primero debes crear la BD**, luego ejecutas el servidor.
> Si ejecutas el servidor sin BD creada, **la API no puede conectar y falla**.

---

## 6) Puertos / Firewall

Permite:
- TCP `8000` (API)
- UDP `5005/5006/5007` (LAN)

---

## 7) Nota final

Si no usas `.exe`, instala dependencias:
```bash
pip install -r requirements.txt
```

---

## 8) Orden de ejecucion (muy simple)

1. **Inicia PostgreSQL** (y crea la BD si es la primera vez).
2. **Inicia el Servidor** (API + GUI).  
   - Si usas `python main.py`, arranca ambos.  
   - Si usas `.exe`, simplemente abrilo.
3. **Inicia el Activador** (cuando necesites generar activaciones).  
   - El activador **solo funciona** si la API del servidor esta encendida.

> Si el servidor esta apagado, el activador no se puede conectar.
