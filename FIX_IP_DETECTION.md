# Fix de Detección de IP - Multiplataforma (Linux/Windows)

## 🎯 Problema Solucionado

Tu servidor detectaba IPs incorrectas en Windows (como 192.168.0.103 en redes domésticas) en lugar de la IP correcta de la red escolar (10.0.20.x), lo que causaba que la app Android no pudiera conectarse.

**Error típico que recibías:**
```
Error: failed to connect to /192.168.0.103 (port 8000) 
from /10.0.4.208 (port 44068) after 5000ms
```

## ✅ Cambios Implementados

### 1. **Servidor (PanelAlertasEscolares/app/utils.py)**

#### Función mejorada: `get_ip_local()`

**Antes:** 
- 1️⃣ Intentaba resolver hostname (`socket.gethostname()`) ❌ Fallaba en redes complejas
- 2️⃣ Iteraba interfaces activas
- 3️⃣ Socket UDP a 8.8.8.8 como ÚLTIMO recurso

**Ahora:**
- 1️⃣ **Socket UDP a 8.8.8.8** (PRIMERO) ✅ Más confiable
- 2️⃣ Itera interfaces activas (descartando virtuales)
- 3️⃣ Fallback a hostname como último recurso

#### Nueva función: `_is_virtual_interface()`
```python
def _is_virtual_interface(iface_name: str) -> bool:
    """Detecta y descarta interfaces virtuales"""
    virtual_patterns = {
        'vmware', 'virtualbox', 'vbox', 'docker', 'br-', 'veth',
        'tap', 'tun', 'vlan', 'vpn', 'tappan', 'wg', 'utun',
        'lo', 'localhost', 'virt', 'hyperv'
    }
```

### 2. **Bloque de Detección de Entorno - Servidor (PanelAlertasEscolares/app/main.py)**

Al iniciar el servidor, ahora verás:
```
======================================================================
  Angel Guardian Server - Environment Detection
======================================================================
Operating System: Linux 5.15.0
Python Version: 3.10.12
Detected Server IP: 10.0.20.232

✓ Server will be accessible at: http://10.0.20.232:8000

======================================================================
```

**Si hay un problema (IP es 127.0.0.1):**
```
⚠️  WARNING: Server IP is 127.0.0.1 (localhost)
    - App will NOT be reachable from other devices on the network
    - QR codes may be invalid for mobile apps
    - Check network configuration if this is not intentional
```

### 3. **Activador (Activation Programa/activator/utils.py) - NUEVO**

Creé un nuevo archivo de utilidades con:

```python
def get_local_ip() -> Optional[str]:
    """Obtiene IP local de forma robusta (igual método que servidor)"""
    # Socket UDP a 8.8.8.8 para detectar IP real

def detect_server_ip_from_qr_or_url(url: str) -> Optional[str]:
    """Extrae IP del servidor desde URL/QR"""
```

### 4. **Bloque de Detección de Entorno - Activador (Activation Programa/main.py)**

Al iniciar el activador, verás:
```
======================================================================
  Angel Guardian - User Activation Program
======================================================================
Operating System: Windows 10
Python Version: 3.10.12
Local Network IP: 10.0.20.232
======================================================================
```

## 🔧 Cómo Funciona el Método UDP Socket

El "truco" que ahora usamos:

```python
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
try:
    sock.connect(("8.8.8.8", 80))  # NO envía datos, solo consulta la tabla de ruteo
    ip = sock.getsockname()[0]      # El OS revela la IP que usaría
finally:
    sock.close()
```

**¿Por qué funciona?**
- ✅ Consulta la tabla de ruteo del SO (Linux/Windows igual)
- ✅ Fuerza al OS a elegir la interfaz con salida a internet
- ✅ NO depende de `gethostname()` ni archivos de configuración
- ✅ NO depende de resolución DNS
- ✅ Ignora automáticamente interfaces virtuales y loopback

## 📋 Requisitos Cumplidos

- ✅ Evitar `gethostname()` - Ahora es fallback, no primero intento
- ✅ Método conexión UDP a 8.8.8.8 - Implementado como método primario
- ✅ Compatibilidad Multi-NIC - Filtra interfaces virtuales (VMware, VirtualBox, Docker, VPN)
- ✅ Binding correcto - Servidor sigue usando `0.0.0.0` (desde antes)
- ✅ Detección de Entorno - Bloque informativo al inicio de ambos programas

## 🧪 Pruebas Recomendadas

### En Linux (Servidor):
```bash
cd /path/to/PanelAlertasEscolares
python main.py
# Deberías ver la IP correcta (10.0.x.x o la de tu red escolar)
```

### En Windows (Servidor o Activador):
```cmd
cd path\to\PanelAlertasEscolares
python main.py
# Deberías ver la IP correcta de tu red escolar, NO 192.168.x.x
```

## 🔍 Logging

Si necesitas debug, busca en los logs líneas como:
```
DEBUG: IP detectada via socket UDP method: 10.0.20.232
DEBUG: Skipping virtual interface: docker0
DEBUG: Skipping inactive interface: eth1
```

## ❓ FAQ

**P: ¿Qué pasa si hay múltiples redes activas?**  
R: Se usa la tabla de ruteo del SO, que elige la que tiene salida a internet por defecto.

**P: ¿Funciona en hotspots/tethering?**  
R: Sí, usa el mismo método que cualquier app nativa de Android/iOS.

**P: ¿Y si 8.8.8.8 no está disponible (red corporativa bloqueada)?**  
R: Fallback a iterar interfaces y luego a `gethostname()`. Mejora respecto a antes donde dependía de eso primero.

**P: ¿Se envían datos a Google (8.8.8.8)?**  
R: NO. Solo se consulta la tabla de ruteo local, no se envía ningún paquete.
