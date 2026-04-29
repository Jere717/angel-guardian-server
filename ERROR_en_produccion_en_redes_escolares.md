# Contexto
En las redes de mi escuela, probe 3 redes:
- Red 1: "Maestros"
- Red 2: "Estudiantes"
- Red 3: "Pots717"

En 2 salio error de activacion de cuenta por problemas de IP que desconozco la raiz del problema, en la unica red en la que funcionaba la activacion de una cuenta era en la red de maestros no se porque.

El programa activador y servidor estaban en la misma computadora corriendo.
Estos son los resultados que me tiro ipconfig desde W10 en cada red:
RED ESTUDIANTES IPCONFIG

 

C:\Windows\System32>ipconfig

 

Configuración IP de Windows

 

 

Adaptador de Ethernet Ethernet:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Conexión de área local* 9:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Conexión de área local* 10:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Wi-Fi 2:

 

   Sufijo DNS específico para la conexión. . : miescuela.local

   Vínculo: dirección IPv6 local. . . : fe80::b4b6:777e:e950:5216%13

   Dirección IPv4. . . . . . . . . . . . . . : 10.0.10.65

   Máscara de subred . . . . . . . . . . . . : 255.255.240.0

   Puerta de enlace predeterminada . . . . . : 10.0.0.1

 

C:\Windows\System32>

RED DE MAESTROS IPCONFIG

C:\Windows\System32>ipconfig

 

Configuración IP de Windows

 

 

Adaptador de Ethernet Ethernet:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Conexión de área local* 9:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Conexión de área local* 10:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Wi-Fi 2:

 

   Sufijo DNS específico para la conexión. . : miescuela.local

   Vínculo: dirección IPv6 local. . . : fe80::b4b6:777e:e950:5216%13

   Dirección IPv4. . . . . . . . . . . . . . : 10.0.20.232

   Máscara de subred . . . . . . . . . . . . : 255.255.255.0

   Puerta de enlace predeterminada . . . . . : 10.0.20.1

 

 

 

RED POSTS717 ipconfig

C:\Windows\System32>ipconfig

 

Configuración IP de Windows

 

 

Adaptador de Ethernet Ethernet:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Conexión de área local* 9:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Conexión de área local* 10:

 

   Estado de los medios. . . . . . . . . . . : medios desconectados

   Sufijo DNS específico para la conexión. . :

 

Adaptador de LAN inalámbrica Wi-Fi 2:

 

   Sufijo DNS específico para la conexión. . : miescuela.local

   Vínculo: dirección IPv6 local. . . : fe80::b4b6:777e:e950:5216%13

   Dirección IPv4. . . . . . . . . . . . . . : 10.0.20.232

   Máscara de subred . . . . . . . . . . . . : 255.255.255.0

   Puerta de enlace predeterminada . . . . . : 10.0.20.1

Los archivos de configuracion de cada programa se veia asi:
Activador:
{
  "base_url": "http://10.0.10.65:8000",
  "auth_token": "b39c097ad66041d7b3bbccb7b90dde5795ee1c1ffd77cd6a6c100b7569511a1f",
  "auto_refresh": false,
  "refresh_seconds": 13,
  "window_geometry": "1366x720+-8+-8",
  "discovered_ip": "10.0.10.65"
}

Servidor:
{
  "database_url": "postgresql+psycopg2://angel_guardian_user:angelguardian717@localhost:5432/angel_guardian",
  "firebase_credentials_path": "firebase/serviceAccountKey.json",
  "fcm_topic": "alerts_estudiante",
  "fcm_topic_students": "alerts_estudiante",
  "fcm_topic_staff": "alerts_personal",
  "fcm_topic_families": "alerts_familia",
  "lan_port": 5005,
  "lan_port_estudiante": 5005,
  "lan_port_personal": 5006,
  "lan_port_familiar": 5007,
  "broadcast_address": "auto",
  "lan_retries": 1,
  "lan_retry_delay_ms": 150,
  "lan_secret_key": "e07ae586affa247ba279b6d93f0e1c8ac41afc14b02c2cc23a1e8a3cbbf0075a",
  "default_event_id": "evento-12345",
  "default_title": "Alerta General",
  "default_message": "Se requiere atencion inmediata en el punto de encuentro.",
  "enable_lan": true,
  "enable_fcm": true,
  "default_source": "server",
  "trigger_auth_token": "b39c097ad66041d7b3bbccb7b90dde5795ee1c1ffd77cd6a6c100b7569511a1f",
  "hosting_base_url": "https://agrotecnica717.edu.ar",
  "hosting_api_key": "angel_guardian_api_717",
  "hosting_sync_interval_seconds": 30,
  "hosting_sync_enabled": true,
  "hosting_user_status_sync_interval_seconds": 900
}


Los errores que tiraba la app en las redes de estudiantes y otras como posts717 era como el siguiente:

EJEMPLO:

DNI: 52000100
Server IP: 192.168.0.103:8000
UUID: 71112a05-ca69-4253-9bcc-ece4cc52fd73
Token Status: CONFIGURADO
Error: failed to connect to /192.168.0.103 (port 8000) from /10.0.4.208 (port 44068) after 5000ms
Tipo: SocketTimeoutException