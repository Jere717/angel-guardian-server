"""
Servicio de Sincronización Diferida - API Angel Guardian

Conecta con la API PHP de Angel Guardian para sincronizar confirmaciones de lectura.

La API expone 3 endpoints:
- GET /api/angel_guardian/confirmations/pending
- POST /api/angel_guardian/confirmations
- POST /api/angel_guardian/confirmations/acknowledge
"""

import logging
import requests
import time
import threading
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional
from sqlalchemy.orm import Session

from app import crud, models

logger = logging.getLogger(__name__)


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
        self.interval_seconds = interval_seconds
        self.session = requests.Session()
        self.running = False
        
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
    
    def get_pending_confirmations(self) -> List[Dict]:
        """
        GET /api/angel_guardian_v2/confirmations/pending
        
        Obtiene confirmaciones sin procesar.
        
        Returns:
            Lista de confirmaciones:
            [
                {"id": "uuid", "dni": "44123456", "id_alerta": "ALERTA_001", 
                 "timestamp": "2026-02-17T10:30:00Z", "metodo": "FCM"},
                ...
            ]
        """
        try:
            logger.debug(f"[GET] {self.endpoint_pending}")
            response = requests.get(
                self.endpoint_pending,
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            response.raise_for_status()
            data = response.json()
            
            if not isinstance(data, list):
                logger.warning("API retornó formato inválido (no es lista)")
                return []
            
            logger.info(f"✅ Obtenidas {len(data)} confirmaciones pendientes")
            return data
            
        except requests.exceptions.Timeout:
            logger.warning("❌ Timeout conectando a API")
            return []
        except requests.exceptions.ConnectionError:
            logger.warning("❌ No se puede conectar a API")
            return []
        except Exception as e:
            logger.warning(f"❌ Error GET pending: {str(e)}")
            return []

    def get_pending_activations(self) -> List[Dict]:
        """Consulta activaciones híbridas pendientes en el hosting."""
        try:
            response = requests.get(
                self.endpoint_activations_pending,
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException:
            logger.info("📡 Radar Nube: Sin conexión a Internet temporal (reintentando en el próximo ciclo...)")
            return []
        except Exception as e:
            logger.warning(f"❌ Error GET activations: {str(e)}")
            return []

    def get_pending_alerts(self) -> List[Dict]:
        """Consulta alertas disparadas remotamente en el hosting."""
        try:
            response = requests.get(
                self.endpoint_alerts_pending,
                headers=self.headers,
                timeout=(5.0, 15.0),
                verify=True
            )
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException:
            return []
        except Exception as e:
            logger.warning(f"❌ Error GET alerts: {str(e)}")
            return []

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
            logger.warning(f"❌ Error acknowledge activations ({self.endpoint_activations_acknowledge}): {str(e)}")
            return False

    def acknowledge_alerts(self, message_ids: List[str]) -> bool:
        """Marca alertas como sincronizadas en el hosting."""
        if not message_ids: return False
        try:
            self.session.post(self.endpoint_alerts_acknowledge, json={"message_ids": message_ids}, headers=self.headers, timeout=15)
            return True
        except Exception as e:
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
                timeout=15,
                headers=self.headers
            )
            response.raise_for_status()
            
            data = response.json()
            acknowledged = data.get('acknowledged', 0)
            logger.info(f"✅ {acknowledged} confirmaciones reconocidas")
            
            return True
            
        except Exception as e:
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
                if timestamp_str.endswith("Z"):
                    timestamp = datetime.fromisoformat(timestamp_str.replace("Z", "+00:00"))
                else:
                    timestamp = datetime.fromisoformat(timestamp_str)
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)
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
    
    def sync_loop(self, db_factory: callable, poll_interval_seconds: int = 30, max_iterations: Optional[int] = None) -> None:
        """
        Bucle de sincronización.
        Cada ciclo abre y cierra su propia sesión de BD para evitar conexiones muertas.
        """
        iteration = 0
        idle_poll_interval_seconds = 3600
        while self.running:
            if max_iterations is not None and iteration >= max_iterations:
                break
            
            iteration += 1
            logger.info(f"📡 [Radar Nube] Ciclo #{iteration} - Buscando actividad en internet...")

            # Abrimos sesión para esta iteración
            db: Session = db_factory()
            try:
                # --- 1. PROCESAR ACTIVACIONES HÍBRIDAS (Radar Siempre Activo) ---
                activations = self.get_pending_activations()
                if activations:
                    logger.info(f"📡 Radar Nube: Detectadas {len(activations)} solicitudes de activación pendientes.")
                    from app.services.activation_service import ActivationService
                    processed_act_ids = []
                    for act in activations:
                        identifier = act.get('uid') or act.get('dni')
                        if not identifier:
                            logger.warning("❌ Activación ignorada: falta UID y DNI en la solicitud.")
                            processed_act_ids.append(act['id'])
                            continue

                        logger.info(f"⏳ Procesando activación local para ID: {identifier}...")
                        res = ActivationService.process_activation(
                            db, identifier, act['code'], act['device_uuid'], act['fcm_token'], act['role'], is_remote_sync=True
                        )

                        if res['status'] == 'success':
                            processed_act_ids.append(act['id'])
                            logger.info(f"✅ ÉXITO: Dispositivo vinculado localmente para {identifier}.")
                        else:
                            logger.warning(f"❌ FALLO local para {identifier}: {res.get('message')}")
                            # Si el error es 'Código ya utilizado' o 'Usuario no encontrado',
                            # lo marcamos como procesado para no trabar el radar.
                            processed_act_ids.append(act['id'])

                    if processed_act_ids:
                        logger.info(f"📤 Notificando a la nube el procesamiento de {len(processed_act_ids)} registros...")
                        self.acknowledge_activations(processed_act_ids)

                # --- 1.5 PROCESAR ALERTAS REMOTAS (Sincronización Bidireccional) ---
                remote_alerts = self.get_pending_alerts()
                if remote_alerts:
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
                                source='CLOUD_RELAY',
                                created_at=datetime.fromisoformat(ra.get('created_at').replace('Z', '+00:00')) if ra.get('created_at') else datetime.now(timezone.utc)
                            )
                            db.add(new_msg)
                            logger.info(f"📥 Sincronizada alerta remota: {msg_id}")

                        synced_alert_ids.append(msg_id)

                    if synced_alert_ids:
                        db.commit()
                        self.acknowledge_alerts(synced_alert_ids)

                # --- 2. PROCESAR CONFIRMACIONES DE LECTURA (Aquí sí ahorramos energía) ---
                if self._has_messages_today(db):
                    # Solo preguntamos por confirmaciones si hay alertas reales hoy
                    confirmations = self.get_pending_confirmations()
                    if confirmations:
                        logger.info(f"Recibidas {len(confirmations)} confirmaciones")
                        processed_ids = []
                        for conf in confirmations:
                            dni = conf.get("dni"); uid = conf.get("uid"); message_id = conf.get("id_alerta")
                            timestamp_str = conf.get("timestamp"); method = conf.get("metodo", "HOSTING")
                            status = conf.get("status"); location = conf.get("location")
                            sector = conf.get("sector"); cargo = conf.get("estudiantes_cargo")
                            battery = conf.get("battery") # v7.4
                            conf_id = conf.get("id")

                            if not (dni or uid) or not message_id or not timestamp_str: continue

                            success, error = self.process_confirmation(
                                db=db, dni=dni, message_id=message_id,
                                timestamp_str=timestamp_str, communication_method=method,
                                status=status, location=location, uid=uid,
                                sector=sector, estudiantes_cargo=cargo,
                                battery=battery # v7.4
                            )
                            if success and conf_id: processed_ids.append(conf_id)
                        
                        if processed_ids: self.acknowledge_confirmations(processed_ids)
                else:
                    logger.debug("Sin alertas hoy; saltando radar de confirmaciones para ahorrar.")

                # Limpiar confirmaciones antiguas (cada 100 iteraciones)
                if iteration % 100 == 0:
                    try:
                        deleted = crud.delete_old_confirmations(db, days=30)
                        if deleted > 0:
                            logger.info(f"Se eliminaron {deleted} confirmaciones antiguas")
                    except Exception as e:
                        logger.warning(f"Error limpiando confirmaciones: {e}")

            except KeyboardInterrupt:
                logger.info("Sync loop interrumpido")
                break
            except Exception as e:
                logger.exception(f"Error en sync loop: {e}")
            finally:
                db.close() # Cerramos sesión siempre al final del ciclo

            time.sleep(poll_interval_seconds)
    
    def start(self, db_factory: callable, interval_seconds: int = 30):
        """
        Inicia el servicio en un thread daemon.
        """
        self.running = True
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
        logger.info("⏹️  Servicio detenido")
