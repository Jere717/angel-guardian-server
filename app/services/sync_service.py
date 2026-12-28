"""
Servicio de Sincronización Diferida - API Angel Guardian

Conecta con la API PHP de Angel Guardian para sincronizar confirmaciones de lectura.

La API expone 3 endpoints:
- GET /api/angel_guardian/confirmations/pending
- POST /api/angel_guardian/confirmations
- POST /api/angel_guardian/confirmations/acknowledge
"""

import json
import logging
import math
import requests
import time
import threading
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional
from zoneinfo import ZoneInfo
from sqlalchemy.orm import Session

from app import crud, models
from app.utils import parse_retry_after_seconds

logger = logging.getLogger(__name__)
ARGENTINA_TIMEZONE = ZoneInfo("America/Argentina/Buenos_Aires")
MAX_SYNC_BACKOFF_SECONDS = 60
MAX_SERVER_RETRY_AFTER_SECONDS = 86_400
MAX_CONFIG_ERROR_BACKOFF_SECONDS = 300
MIN_SYNC_POLL_INTERVAL_SECONDS = 15


def _parse_confirmation_timestamp(value: str) -> datetime:
    """Interpreta los DATETIME sin zona del hosting como hora argentina."""
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    timestamp = datetime.fromisoformat(raw)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=ARGENTINA_TIMEZONE)
    return timestamp.astimezone(timezone.utc)


def _retry_after_seconds(error: Exception) -> int | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    return parse_retry_after_seconds(headers.get("Retry-After"))


def _retry_policy(
    error: Exception,
    failures: int,
    interval_seconds: int,
) -> tuple[int, str, str, int | None]:
    response = getattr(error, "response", None)
    status_code = getattr(response, "status_code", None)
    retry_after = _retry_after_seconds(error)

    if status_code == 429:
        delay = min(
            MAX_SERVER_RETRY_AFTER_SECONDS,
            max(
                MIN_SYNC_POLL_INTERVAL_SECONDS,
                retry_after if retry_after is not None else MAX_CONFIG_ERROR_BACKOFF_SECONDS,
            ),
        )
        return delay, "rate_limited", "rate_limited", status_code
    if status_code == 503 and retry_after is not None:
        delay = min(
            MAX_SERVER_RETRY_AFTER_SECONDS,
            max(MIN_SYNC_POLL_INTERVAL_SECONDS, retry_after),
        )
        return delay, "rate_limited", "temporarily_unavailable", status_code
    if status_code in (401, 403, 404):
        delay = min(
            MAX_CONFIG_ERROR_BACKOFF_SECONDS,
            interval_seconds * (2 ** min(failures, 10)),
        )
        return delay, "configuration_error", "authentication_or_endpoint", status_code
    if isinstance(error, ValueError):
        delay = min(
            MAX_CONFIG_ERROR_BACKOFF_SECONDS,
            interval_seconds * (2 ** min(failures, 10)),
        )
        return delay, "response_error", "invalid_response", status_code
    if isinstance(error, requests.exceptions.RequestException):
        # Circuit Breaker: Si acumula 3+ fallos consecutivos, aplicar backoff progresivo para ahorrar recursos
        max_backoff = MAX_CONFIG_ERROR_BACKOFF_SECONDS if failures >= 3 else MAX_SYNC_BACKOFF_SECONDS
        delay = min(
            max_backoff,
            interval_seconds * (2 ** max(0, min(failures - 1, 6))),
        )
        return delay, "degraded", "network_or_http", status_code
    delay = min(
        MAX_CONFIG_ERROR_BACKOFF_SECONDS,
        interval_seconds * (2 ** min(failures, 10)),
    )
    return delay, "response_error", "invalid_response", status_code


class SyncService:
    """Sincroniza confirmaciones desde API PHP Angel Guardian."""
    
    def __init__(self, api_base_url: str, api_key: str = "", interval_seconds: int = 30):
        """
        Args:
            api_base_url: URL base del servidor (ej: "http://192.168.1.100")
            api_key: API key para autenticación en el hosting
            interval_seconds: Segundos entre polls (default 30)
        """
        self.api_base_url = api_base_url.rstrip('/')
        self.api_key = api_key
        self.interval_seconds = max(MIN_SYNC_POLL_INTERVAL_SECONDS, int(interval_seconds))
        self.session = requests.Session()
        self.running = False
        self._stop_event = threading.Event()
        self._health_lock = threading.Lock()
        self._health = {
            "state": "starting",
            "last_attempt_at": None,
            "last_success_at": None,
            "consecutive_failures": 0,
            "consecutive_local_failures": 0,
            "retry_at_monotonic": None,
            "last_error_category": None,
            "last_error_code": None,
        }
        self._last_request_error: Exception | None = None
        self._last_purge_time: datetime | None = None

        # Headers con autenticación y User-Agent real para evitar bloqueos de hosting
        self.headers = {
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36 AngelGuardianServer/1.1"
        }
        if self.api_key:
            self.headers["X-API-Key"] = self.api_key
        
        # Lógica de Endpoints inteligente:
        # Si la URL base ya apunta a una versión específica (ej: /api/angel_guardian_v2),
        # usamos esa base directamente. Si no, usamos el path por defecto.
        if "/api/" in self.api_base_url:
            base = self.api_base_url
        else:
            base = f"{self.api_base_url}/api/angel_guardian_v2"

        # Endpoints normalizados
        self.endpoint_pending = f"{base}/confirmations/pending"
        self.endpoint_acknowledge = f"{base}/confirmations/acknowledge"
        self.endpoint_create = f"{base}/confirmations"
        self.endpoint_activations_pending = f"{base}/activations/pending"
        self.endpoint_activations_acknowledge = f"{base}/activations/acknowledge"
        self.endpoint_alerts_pending = f"{base}/alerts/pending"
        self.endpoint_alerts_acknowledge = f"{base}/alerts/acknowledge"

    def get_health_status(self) -> dict:
        with self._health_lock:
            health = dict(self._health)
        retry_at = health.pop("retry_at_monotonic")
        health["retry_in_seconds"] = (
            max(0, math.ceil(retry_at - time.monotonic())) if retry_at is not None else 0
        )
        return health

    def _update_health(self, **updates) -> None:
        with self._health_lock:
            self._health.update(updates)

    def _has_messages_today(self, db: Session) -> bool:
        db.expire_all()
        local_now = datetime.now().astimezone()
        local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        local_end = local_start + timedelta(days=1)
        utc_start = local_start.astimezone(timezone.utc)
        utc_end = local_end.astimezone(timezone.utc)
        return (
            db.query(models.Message.id)
            .filter(models.Message.created_at >= utc_start)
            .filter(models.Message.created_at < utc_end)
            .first()
            is not None
        )

    def _sleep_without_hosting_poll(
        self,
        db: Session,
        total_seconds: int,
        check_interval_seconds: int = 10,
    ) -> None:
        remaining = max(1, int(total_seconds))
        step = max(1, int(check_interval_seconds))
        while self.running and remaining > 0:
            nap = min(step, remaining)
            time.sleep(nap)
            remaining -= nap
            if self._has_messages_today(db):
                return
    
    @staticmethod
    def _safe_json_list(response: requests.Response) -> List[Dict]:
        text = response.text.lstrip('\ufeff \t\r\n').strip()
        if not text or not (text.startswith('[') or text.startswith('{')):
            return []
        try:
            data = json.loads(text)
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def get_pending_confirmations(self) -> Optional[List[Dict]]:
        """Consulta confirmaciones de lectura pendientes en el hosting."""
        try:
            response = requests.get(
                self.endpoint_pending,
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            response.raise_for_status()
            return self._safe_json_list(response)
        except requests.exceptions.RequestException as e:
            self._last_request_error = e
            logger.warning(f"Consulta de confirmaciones a Nube PHP falló: {e}")
            return None
        except Exception as e:
            self._last_request_error = e
            logger.warning(f"Error GET pending confirmations: {e}")
            return None

    def get_pending_activations(self) -> Optional[List[Dict]]:
        """Consulta activaciones híbridas pendientes en el hosting."""
        try:
            response = requests.get(
                self.endpoint_activations_pending,
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            response.raise_for_status()
            return self._safe_json_list(response)
        except requests.exceptions.RequestException as e:
            self._last_request_error = e
            logger.warning(f"Consulta de activaciones a Nube PHP falló: {e}")
            return None
        except Exception as e:
            self._last_request_error = e
            logger.warning(f"Error GET activations: {e}")
            return None

    def get_pending_alerts(self) -> Optional[List[Dict]]:
        """Consulta alertas disparadas remotamente en el hosting."""
        try:
            response = requests.get(
                self.endpoint_alerts_pending,
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            response.raise_for_status()
            return self._safe_json_list(response)
        except json.JSONDecodeError as e:
            logger.warning(f"Respuesta no JSON al consultar alertas en Nube PHP: {e}")
            return []
        except requests.exceptions.RequestException as e:
            self._last_request_error = e
            logger.warning(f"Consulta de alertas a Nube PHP falló: {e}")
            return None
        except Exception as e:
            self._last_request_error = e
            logger.warning(f"Error GET alerts: {e}")
            return None

    def get_remote_alert_by_id(self, message_id: str) -> Optional[Dict]:
        """Consulta el título, cuerpo y categoría exactos de una alerta en la Nube PHP."""
        try:
            url = f"{self.endpoint_alerts_pending.replace('/pending', '/get')}?message_id={message_id}"
            response = requests.get(url, headers=self.headers, timeout=(5.0, 10.0), verify=True)
            if response.status_code == 200:
                data = response.json()
                return data.get("alert")
        except Exception as e:
            logger.warning(f"Error consultando detalle de alerta remota {message_id}: {e}")
        return None

    def acknowledge_activations(self, activation_ids: List[str]) -> bool:
        """Marca activaciones como procesadas en el hosting."""
        if not activation_ids: return False
        try:
            res = requests.post(
                self.endpoint_activations_acknowledge,
                json={"activation_ids": activation_ids},
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            res.raise_for_status()
            logger.info(f"✅ Acknowledge activaciones OK para IDs: {activation_ids}")
            return True
        except Exception as e:
            self._last_request_error = e
            logger.warning(f"❌ Error acknowledge activations ({self.endpoint_activations_acknowledge}): {str(e)}")
            return False

    def acknowledge_alerts(self, message_ids: List[str]) -> bool:
        """Marca alertas como sincronizadas en el hosting."""
        if not message_ids: return False
        try:
            response = self.session.post(
                self.endpoint_alerts_acknowledge,
                json={"message_ids": message_ids},
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True,
            )
            response.raise_for_status()
            return True
        except Exception as e:
            self._last_request_error = e
            logger.warning(f"❌ Error acknowledge alerts: {str(e)}")
            return False

    def acknowledge_confirmations(self, confirmation_ids: List[str]) -> bool:
        """
        POST /api/angel_guardian_v2/confirmations/acknowledge
        
        Marca confirmaciones como procesadas.
        
        Args:
            confirmation_ids: Lista de IDs a reconocer
        
        Returns:
            True si success, False si error
        """
        if not confirmation_ids:
            return False
        
        try:
            payload = {
                "confirmation_ids": confirmation_ids
            }
            
            logger.debug(f"[POST] {self.endpoint_acknowledge} - {len(confirmation_ids)} IDs")
            response = self.session.post(
                self.endpoint_acknowledge,
                json=payload,
                timeout=(5.0, 15.0),
                headers=self.headers
            )
            response.raise_for_status()
            
            text = response.text.lstrip('\ufeff \t\r\n').strip()
            acknowledged = len(confirmation_ids)
            if text:
                try:
                    data = json.loads(text)
                    if isinstance(data, dict):
                        acknowledged = data.get('acknowledged', len(confirmation_ids))
                except Exception:
                    pass

            logger.info(f"✅ {acknowledged} confirmaciones reconocidas")
            return True
            
        except Exception as e:
            self._last_request_error = e
            logger.warning(f"❌ Error acknowledge: {str(e)}")
            return False
    
    def create_confirmation(
        self,
        dni: str,
        id_alerta: str,
        timestamp: str,
        metodo: str = "FCM"
    ) -> Optional[str]:
        """
        POST /api/angel_guardian_v2/confirmations
        
        Crea nueva confirmación (si la app móvil la envía directamente).
        
        Args:
            dni: DNI del usuario
            id_alerta: ID de la alerta
            timestamp: ISO 8601 timestamp
            metodo: Método de comunicación (FCM, LAN, HOSTING)
        
        Returns:
            confirmation_id si success, None si error
        """
        try:
            payload = {
                "header": {
                    "version": "1.0",
                    "tipo": "ACK_LECTURA"
                },
                "payload": {
                    "dni": dni,
                    "id_alerta": id_alerta,
                    "timestamp": timestamp,
                    "metodo": metodo
                }
            }
            
            logger.debug(f"[POST] {self.endpoint_create}")
            response = self.session.post(
                self.endpoint_create,
                json=payload,
                timeout=15,
                headers=self.headers
            )
            response.raise_for_status()
            
            data = response.json()
            confirmation_id = data.get('confirmation_id')
            logger.info(f"✅ Confirmación creada: {confirmation_id}")
            
            return confirmation_id
            
        except Exception as e:
            logger.warning(f"❌ Error create confirmation: {str(e)}")
            return None
    
    def process_confirmation(
        self,
        db: Session,
        dni: Optional[str],
        message_id: str,
        timestamp_str: str,
        communication_method: str,
        status: Optional[int] = None,
        location: Optional[str] = None,
        uid: Optional[str] = None,
        sector: Optional[str] = None,
        estudiantes_cargo: Optional[int] = None,
        battery: Optional[int] = None, # v7.4
    ) -> tuple:
        """
        Procesa una confirmación de lectura del buzón.
        
        1. Busca el usuario por UID o DNI en la BD local
        2. Si existe, vincula la confirmación con el usuario
        3. Registra la confirmación en la tabla ReadingConfirmation
        4. Actualiza estadísticas
        
        Args:
            db: Sesión de BD
            dni: DNI del usuario
            message_id: ID del mensaje/alerta
            timestamp_str: Timestamp ISO 8601 del momento de lectura
            communication_method: "LAN", "FCM" o "HOSTING"
            status: Código de estado (1, 2, 3)
            location: Coordenadas "lat,long"
            uid: UID del usuario (Nuevo estándar)
            battery: Nivel de batería (v7.4)

        Returns:
            Tupla (success, error_msg)
        """
        try:
            # Parsear timestamp
            try:
                timestamp = _parse_confirmation_timestamp(timestamp_str)
            except ValueError as e:
                logger.warning(f"Timestamp inválido '{timestamp_str}': {e}")
                timestamp = datetime.now(timezone.utc)
            
            # Buscar usuario (UID primero, luego DNI)
            user = None
            if uid:
                user = crud.get_user_by_uid(db, uid)
            if not user and dni:
                user = crud.get_user_by_dni(db, dni)

            user_id = user.id if user else None

            # Auto-recuperar el mensaje local consultando a la Nube PHP para que tenga título y mensaje exactos
            msg_existing = db.query(models.Message).filter(models.Message.message_id == message_id).first()
            if not msg_existing:
                remote_info = self.get_remote_alert_by_id(message_id)
                title_val = (remote_info.get("title") if remote_info else None) or "🔴 Alerta de Gatillador Móvil"
                body_val = (remote_info.get("body") if remote_info else None) or "Alerta emitida externamente desde dispositivo Gatillador Móvil."
                category_val = (remote_info.get("category") if remote_info else None) or "EMERGENCY"
                type_val = remote_info.get("type") if remote_info else None

                stub_msg = models.Message(
                    message_id=message_id,
                    title=title_val,
                    body=body_val,
                    category=category_val,
                    message_type=type_val,
                    source="GATILLADOR_MOBILE",
                    created_at=timestamp
                )
                db.add(stub_msg)
                db.commit()
                logger.info(f"📥 Auto-recuperada alerta remota de gatillador '{title_val}' para vincular lecturas: {message_id}")

            # Crear confirmación
            confirmation = crud.create_reading_confirmation(
                db=db,
                message_id=message_id,
                dni=dni,
                timestamp=timestamp,
                communication_method=communication_method,
                user_id=user_id,
                status=status,
                location=location,
                uid=uid,
                sector=sector,
                estudiantes_cargo=estudiantes_cargo,
                battery=battery, # v7.4
            )
            
            if user is None:
                logger.warning(
                    f"Usuario {uid or dni} no encontrado en BD local (mensaje: {message_id})"
                )
            else:
                logger.info(
                    f"Confirmación procesada: {user.name} ({uid or dni}) leyó {message_id}"
                )
            
            # Marcar como procesada
            crud.process_reading_confirmation(db, confirmation, user_id)
            
            # Actualizar estadísticas
            try:
                crud.update_message_read_statistics(db, message_id)
            except Exception as e:
                logger.warning(f"Error al actualizar estadísticas: {e}")
            
            return True, None
            
        except Exception as e:
            # Ensure the session is usable for the next confirmation
            try:
                db.rollback()
            except Exception:
                pass
            logger.exception(f"Error procesando confirmación (DNI: {dni}, msg: {message_id}): {e}")
            return False, str(e)
    
    @staticmethod
    def get_iso_timestamp() -> str:
        """Retorna timestamp actual en ISO 8601"""
        return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    
    def sync_loop(
        self,
        db_factory: callable,
        poll_interval_seconds: int = 30,
        max_iterations: Optional[int] = None,
    ) -> None:
        """
        Sincroniza prioritariamente lecturas y aplica reintentos adaptativos.
        """
        poll_interval_seconds = max(
            MIN_SYNC_POLL_INTERVAL_SECONDS,
            int(poll_interval_seconds),
        )
        iteration = 0
        consecutive_failures = 0
        consecutive_local_failures = 0
        current_sleep = poll_interval_seconds

        while self.running:
            if max_iterations is not None and iteration >= max_iterations:
                break
            
            iteration += 1
            self._last_request_error = None
            self._update_health(
                state="checking",
                last_attempt_at=datetime.now(timezone.utc).isoformat(),
                retry_at_monotonic=None,
                last_error_category=None,
                last_error_code=None,
            )

            db: Session | None = None
            try:
                # La sesión puede fallar antes de iniciar cualquier solicitud de red.
                db = db_factory()
                local_processing_failures = 0
                # Las lecturas son prioritarias: se procesan antes que tareas administrativas.
                confirmations = self.get_pending_confirmations()
                if confirmations is None:
                    raise requests.exceptions.ConnectionError(
                        "Sin acceso a Nube PHP (confirmations)"
                    )
                elif confirmations:
                    logger.info(
                        "Recibidas %s confirmaciones de lectura desde la Nube PHP",
                        len(confirmations),
                    )
                    processed_ids = []
                    for conf in confirmations:
                        dni = conf.get("dni")
                        uid = conf.get("uid")
                        message_id = conf.get("id_alerta")
                        timestamp_str = conf.get("timestamp")
                        method = conf.get("metodo", "HOSTING")
                        status = conf.get("status")
                        location = conf.get("location")
                        sector = conf.get("sector")
                        cargo = conf.get("estudiantes_cargo")
                        battery = conf.get("battery")
                        conf_id = conf.get("id")

                        if not (dni or uid) or not message_id or not timestamp_str:
                            logger.warning(
                                "Confirmación de Nube PHP ignorada: faltan identificador, alerta o timestamp"
                            )
                            local_processing_failures += 1
                            continue

                        success, error = self.process_confirmation(
                            db=db,
                            dni=dni,
                            message_id=message_id,
                            timestamp_str=timestamp_str,
                            communication_method=method,
                            status=status,
                            location=location,
                            uid=uid,
                            sector=sector,
                            estudiantes_cargo=cargo,
                            battery=battery,
                        )
                        if success and conf_id:
                            processed_ids.append(conf_id)
                        elif not success:
                            local_processing_failures += 1

                    if processed_ids and not self.acknowledge_confirmations(processed_ids):
                        raise requests.exceptions.ConnectionError(
                            "No se pudieron reconocer confirmaciones procesadas en Nube PHP"
                        )
                if local_processing_failures:
                    raise RuntimeError(
                        f"{local_processing_failures} confirmaciones no pudieron procesarse localmente"
                    )

                # --- 1. PROCESAR ACTIVACIONES HÍBRIDAS (Radar Siempre Activo) ---
                activations = self.get_pending_activations()
                activation_retry_needed = False
                if activations is None:
                    raise requests.exceptions.ConnectionError("Sin acceso a Nube PHP (activations)")
                elif activations:
                    logger.info(f"📡 Radar Nube: Detectadas {len(activations)} solicitudes de activación pendientes.")
                    from app.services.activation_service import ActivationService
                    processed_act_ids = []
                    for act in activations:
                        identifier = act.get('uid') or act.get('dni')
                        activation_id = act.get("id")
                        if not identifier:
                            logger.warning("❌ Activación ignorada: falta UID y DNI en la solicitud.")
                            if activation_id:
                                processed_act_ids.append(activation_id)
                            else:
                                activation_retry_needed = True
                            continue
                        if not activation_id:
                            logger.warning(
                                "Activación remota ignorada: falta identificador de solicitud."
                            )
                            activation_retry_needed = True
                            continue

                        logger.info(f"⏳ Procesando activación local para ID: {identifier}...")
                        res = ActivationService.process_activation(
                            db, identifier, act['code'], act['device_uuid'], act['fcm_token'], act['role'], is_remote_sync=True
                        )

                        if res.get("status") == "success":
                            processed_act_ids.append(activation_id)
                            logger.info(f"✅ ÉXITO: Dispositivo vinculado localmente para {identifier}.")
                        elif res.get("retryable"):
                            activation_retry_needed = True
                            logger.warning(
                                "Activación remota %s queda pendiente para reintento: %s",
                                activation_id,
                                res.get("message", "error local"),
                            )
                        elif res.get("message") == "Usuario no encontrado":
                            logger.warning(
                                "Activación remota %s descartada y reconocida: "
                                "UID/DNI %s no existe en la base local.",
                                activation_id,
                                identifier,
                            )
                            processed_act_ids.append(activation_id)
                        else:
                            logger.warning(f"❌ FALLO local para {identifier}: {res.get('message')}")
                            processed_act_ids.append(activation_id)

                    if processed_act_ids:
                        logger.info(f"📤 Notificando a la nube el procesamiento de {len(processed_act_ids)} registros...")
                        if not self.acknowledge_activations(processed_act_ids):
                            raise requests.exceptions.ConnectionError(
                                "No se pudieron reconocer activaciones procesadas en Nube PHP"
                            )

                # --- 1.5 PROCESAR ALERTAS REMOTAS (Sincronización Bidireccional de Gatilladores) ---
                remote_alerts = self.get_pending_alerts()
                if remote_alerts is None:
                    raise requests.exceptions.ConnectionError("Sin acceso a Nube PHP (alerts)")
                elif remote_alerts:
                    synced_alert_ids = []
                    for ra in remote_alerts:
                        msg_id = ra.get('message_id')
                        if not msg_id: continue

                        # Verificar si ya existe en local
                        existing = db.query(models.Message).filter(models.Message.message_id == msg_id).first()
                        if not existing:
                            # Crear el mensaje localmente
                            new_msg = models.Message(
                                message_id=msg_id,
                                title=ra.get('title', 'Alerta Remota'),
                                body=ra.get('body', ''),
                                category=ra.get('category', 'EMERGENCY'),
                                message_type=ra.get('type'),
                                source='GATILLADOR_MOBILE',
                                created_at=datetime.fromisoformat(ra.get('created_at').replace('Z', '+00:00')) if ra.get('created_at') else datetime.now(timezone.utc)
                            )
                            db.add(new_msg)
                            logger.info(f"📥 Sincronizada alerta remota de gatillador: {msg_id}")

                        synced_alert_ids.append(msg_id)

                    if synced_alert_ids:
                        db.commit()
                        if not self.acknowledge_alerts(synced_alert_ids):
                            raise requests.exceptions.ConnectionError(
                                "No se pudieron reconocer alertas sincronizadas en Nube PHP"
                            )

                # Mantenimiento automático semanal (cada 7 días / 604,800 s, retención de 180 días)
                now_utc = datetime.now(timezone.utc)
                if self._last_purge_time is None or (now_utc - self._last_purge_time).total_seconds() >= 604800:
                    try:
                        deleted_conf = crud.delete_old_confirmations(db, days=180)
                        deleted_act = crud.delete_old_activations(db, days=180)
                        deleted_sched = crud.delete_old_scheduled_notifications(db, days=180)
                        self._last_purge_time = now_utc
                        if deleted_conf > 0 or deleted_act > 0 or deleted_sched > 0:
                            logger.info(
                                f"Mantenimiento automático (180 días): eliminadas {deleted_conf} confirmaciones, "
                                f"{deleted_act} activaciones y {deleted_sched} programadas antiguas."
                            )
                    except Exception as e:
                        logger.warning(f"Error en mantenimiento automático semanal: {e}")

                if activation_retry_needed:
                    raise RuntimeError(
                        "Hay activaciones remotas pendientes de procesamiento local"
                    )

            except KeyboardInterrupt:
                logger.info("Sync loop interrumpido")
                break
            except requests.exceptions.RequestException as loop_error:
                e = self._last_request_error or loop_error
                consecutive_failures += 1
                current_sleep, state, category, status_code = _retry_policy(
                    e,
                    consecutive_failures,
                    poll_interval_seconds,
                )
                retry_at = time.monotonic() + current_sleep
                self._update_health(
                    state=state,
                    consecutive_failures=consecutive_failures,
                    retry_at_monotonic=retry_at,
                    last_error_category=category,
                    last_error_code=status_code,
                )
                logger.warning(
                    "Sincronización Nube PHP en estado %s (%s%s); reintento en %ss "
                    "(fallos consecutivos: %s)",
                    state,
                    type(e).__name__,
                    f", HTTP {status_code}" if status_code else "",
                    current_sleep,
                    consecutive_failures,
                )
            except Exception:
                consecutive_local_failures += 1
                current_sleep = min(
                    MAX_CONFIG_ERROR_BACKOFF_SECONDS,
                    poll_interval_seconds
                    * (2 ** min(consecutive_local_failures - 1, 10)),
                )
                self._update_health(
                    state="local_error",
                    consecutive_local_failures=consecutive_local_failures,
                    retry_at_monotonic=time.monotonic() + current_sleep,
                    last_error_category="local_processing",
                )
                logger.exception(
                    "Error local en el ciclo de sincronización; "
                    "se reintentará en %ss (fallos locales consecutivos: %s)",
                    current_sleep,
                    consecutive_local_failures,
                )
            else:
                consecutive_failures = 0
                consecutive_local_failures = 0
                current_sleep = poll_interval_seconds
                self._update_health(
                    state="connected",
                    last_success_at=datetime.now(timezone.utc).isoformat(),
                    consecutive_failures=0,
                    consecutive_local_failures=0,
                    retry_at_monotonic=None,
                    last_error_category=None,
                    last_error_code=None,
                )
            finally:
                if db is not None:
                    try:
                        db.close()
                    except Exception:
                        logger.exception("No se pudo cerrar la sesión de sincronización")

            if self._stop_event.wait(current_sleep):
                break
    
    def start(self, db_factory: callable, interval_seconds: int = 30):
        """
        Inicia el servicio en un thread daemon.
        """
        self.running = True
        self._stop_event.clear()
        interval_seconds = max(MIN_SYNC_POLL_INTERVAL_SECONDS, int(interval_seconds))
        thread = threading.Thread(
            target=self.sync_loop,
            args=(db_factory, interval_seconds),
            daemon=True
        )
        thread.start()
        logger.info(f"✅ Polling iniciado: {self.endpoint_pending}")
        return thread
    
    def stop(self):
        """Detiene el servicio"""
        self.running = False
        self._stop_event.set()
        self._update_health(state="stopped", retry_at_monotonic=None)
        logger.info("⏹️  Servicio detenido")
