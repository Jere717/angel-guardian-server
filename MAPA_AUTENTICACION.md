# Mapa de Autenticacion

Este documento resume que componente llama a que endpoint y con que credencial.

## Credenciales actuales

### 1. Token HTTP del sistema

Se envia como:

```http
Authorization: Bearer <token>
```

En este proyecto el servidor lo toma desde:

- `config.json` -> `trigger_auth_token`
- o variables de entorno `TRIGGER_AUTH_TOKEN` / `GATILLADOR_AUTH_TOKEN`

Hoy ese token lo usan:

- `Activation Programa`
- GUI local del servidor
- app movil Android

### 2. API Key del hosting PHP

Se envia como:

```http
X-API-Key: <api_key>
```

En este proyecto el servidor/hosting la toman desde:

- `api_hosting_php/config.php` -> `API_KEY`
- `config.json` -> `hosting_api_key`

## Mapa por componente

### Activation Programa -> Servidor Python

Usa `Authorization: Bearer <token>`.

Endpoints:

- `POST /api/users`
- `GET /api/users`
- `GET /api/users/{user_id}`
- `PATCH /api/users/{user_id}`
- `DELETE /api/users/{user_id}`
- `POST /api/users/{user_id}/activation`

### GUI del servidor -> Servidor Python

Usa `Authorization: Bearer <token>`.

Endpoints administrativos protegidos:

- `POST /api/send`
- `POST /api/schedules`
- `GET /api/schedules`
- `GET /api/schedules/{schedule_id}`
- `DELETE /api/schedules/{schedule_id}`
- `POST /api/schedules/cancel`
- `GET /api/v1/dashboard/today-readings`
- `GET /api/v1/readings/{message_id}`
- `GET /api/v1/confirmations/pending`

### App movil Android -> Servidor Python

Usa `Authorization: Bearer <token>`.

Endpoints:

- `POST /api/activate`
- `POST /api/devices/fcm-status`
- `POST /api/read`
- `GET /api/v1/users/status`
- `POST /api/v1/trigger_alert`
- `POST /api/v1/confirmations/webhook` cuando se intenta primero la via LAN/Python

### App movil Android -> Hosting PHP

Usa `X-API-Key: <api_key>`.

Flujo:

- si falla el envio al webhook Python por LAN, la app intenta el hosting PHP por Internet

Endpoint:

- `POST /api/angel_guardian/confirmations`

### Hosting PHP -> Servidor Python

Usa `X-API-Key: <api_key>`.

Endpoint:

- `POST /api/v1/confirmations/webhook`

El servidor Python acepta en ese webhook:

- `X-API-Key` del hosting
- o `Authorization: Bearer <token>`

Esto permite:

- app movil por LAN con Bearer
- hosting PHP por Internet con API Key

## Endpoint que puede seguir abierto

- `GET /api/v1/status`

Es solo de estado general y no modifica datos.

## Regla practica para no confundirse

- Si el cliente habla con el servidor Python: normalmente usa `Bearer`.
- Si el cliente habla con el hosting PHP: usa `X-API-Key`.

## Si algun dia cambias secretos

Debes revisar al menos estos lugares:

- `config.json` del servidor
- `Activation Programa/settings.json`
- configuracion de la app Android
- `api_hosting_php/config.php`

## Objetivo de este esquema

Evitar falsos positivos y operaciones no autorizadas en:

- activacion de cuentas
- estado FCM
- lecturas y confirmaciones
- administracion de usuarios
- envios y programaciones
