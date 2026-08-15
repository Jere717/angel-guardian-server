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

## 6.5) IP FIJA (RECOMENDADO para Servidor)

**¿Por qué?** Sin IP fija, puede cambiar después de reiniciar y romper la conexión del Activador.

### Paso 1: Obtener datos de tu red

Abre `CMD` (Windows) y ejecuta:
```
ipconfig
```

Busca en tu WiFi actual:
```
IPv4 Address . . . . . . . . . . . . : 10.0.20.232    ← IP ACTUAL
Máscara de subred . . . . . . . . . . : 255.255.255.0  ← Esto necesitas
Puerta de enlace predeterminada . . . : 10.0.20.1      ← Esto necesitas
```

### Paso 2: Calcular rango seguro

**La máscara te dice cuántos números puedes cambiar.**

| Máscara | Último número puede ser |
|---------|------------------------|
| `255.255.255.0` | 1-254 |
| `255.255.240.0` | Varía (escuela, ignora esta) |
| `255.255.0.0` | 1-65534 |

**Ejemplo (máscara `255.255.255.0`):**
- IP actual: `10.0.20.232`
- Puedes usar: `10.0.20.1` a `10.0.20.254`
- **Elige la última disponible para evitar conflictos:** `10.0.20.240` o `10.0.20.250`

### Paso 3: Descargar e instalar NetSetMan

1. Descarga **NetSetMan** desde: https://www.netsetman.com/download
2. Instala el programa (versión gratuita es suficiente)
3. Abre NetSetMan

### Paso 4: Crear un perfil de IP fija en NetSetMan

1. En NetSetMan, haz clic en **"Add Profile"** (o botón +)
2. Asigna un nombre: `Angel Guardian (IP Fija)` o similar
3. En la sección de **Network Settings**:
   - **IPv4 Address:** `10.0.20.240` (elige un número alto/libre)
   - **Subnet Mask:** `255.255.255.0` (la que viste en ipconfig del Paso 1)
   - **Default Gateway:** `10.0.20.1` (la que viste en ipconfig del Paso 1)
   - **DNS Server:** `8.8.8.8` (Google, o déjalo como estaba)
4. **Guarda el perfil**

## EJEMPLOS CON LOS DATOS REALES DE LAS REDES ESCOLARES:
Cómo configurar NetSetMan
# Perfil 1 — Maestros
Nombre del perfil: Maestros
IP fija: 10.0.20.240
Máscara: 255.255.255.0
Puerta de enlace: 10.0.20.1
DNS: usa los que te dé la red o deja automáticos si no los necesitas manualmente
# Perfil 2 — Estudiantes / Familias
Nombre del perfil: Estudiantes
IP fija: 10.0.10.100
Máscara: 255.255.240.0
Puerta de enlace: 10.0.0.1
DNS: igual que en la red, o automático si la escuela lo provee

### Paso 5: Activar el perfil manualmente (opcional)

1. Selecciona el perfil que acabas de crear: `Angel Guardian (IP Fija)`
2. Haz clic en **"Apply"** (o el botón de activación)
3. NetSetMan aplicará la IP fija automáticamente

### Paso 5b: Automatizar el cambio de perfil según la red (RECOMENDADO)

NetSetMan puede **cambiar automáticamente el perfil** cuando se conecta a tu red específica:

1. En NetSetMan, ve a **Preferences** (o Configuración)
2. Busca **"Auto-Switch"** o **"Auto Switching"**
3. Habilita **Auto-Switch**
4. Configura la regla:
   - **Conectarse automáticamente a este perfil cuando la red sea:** `[Tu WiFi actual]`
   - Selecciona el perfil: `Angel Guardian (IP Fija)`
5. **Guarda y cierra**

Ahora, **cada vez que te conectes a esa red**, NetSetMan aplicará automáticamente la IP fija sin que hagas nada.

> **Ventaja:** No tienes que acordarte de cambiar el perfil manualmente cada vez que reinicias o te desconectas de WiFi.

### Paso 6: Verificar

Abre `CMD` y ejecuta:
```
ipconfig
```

Debe mostrar tu nueva IP fija (`10.0.20.240`). Si ves "DHCP habilitado: No" = ✓ Funcionó.

### Paso 7: Actualizar Activador (si está en otra PC)

```json
{
  "base_url": "http://10.0.20.240:8000",  ← Usa tu nueva IP
  "auto_refresh": true
}
```

---

### ⚠️ Números a EVITAR:

- **No uses .1 a .10** → Reservados para equipos de red
- **No uses .255** → Broadcast
- **No uses .254 y más** → Suele estar ocupado

**Recomendación:** Usa números **entre .100 y .200** para estar seguro.

### Ejemplo seguro:
- Máscara: `255.255.255.0`
- Rango seguro: `10.0.20.100` a `10.0.20.200`
- Elige: `10.0.20.150` (está en mitad, libre)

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
