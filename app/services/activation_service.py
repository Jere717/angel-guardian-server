import logging
from datetime import timezone
from sqlalchemy.orm import Session
from app import crud, fcm, models, schemas, utils

logger = logging.getLogger(__name__)

class ActivationService:
    @staticmethod
    def _topic_for_role(role: str, settings) -> str:
        normalized = (role or "").strip().lower()
        if normalized == "estudiante": return settings.fcm_topic_students
        if normalized == "personal": return settings.fcm_topic_staff
        if normalized in ("familia", "familiar", "familias"): return settings.fcm_topic_families
        return settings.fcm_topic_students

    @staticmethod
    def process_activation(db: Session, identifier: str, code: str, device_uuid: str, fcm_token: str, role: str, device_name: str | None = None, is_remote_sync: bool = False) -> dict:
        """
        Lógica centralizada para activar un dispositivo.
        Soporta DNI o UID como identifier.
        """
        settings = utils.load_settings()

        # Primero intentamos por UID (Nuevo estándar)
        user = crud.get_user_by_uid(db, identifier)

        # Fallback a DNI
        if not user:
            user = crud.get_user_by_dni(db, identifier)

        if not user:
            return {
                "status": "error",
                "message": "Usuario no encontrado",
                "retryable": False,
            }
        if not user.active:
            return {
                "status": "error",
                "message": "Cuenta inactiva",
                "retryable": is_remote_sync,
            }

        activation = crud.get_activation(db, user.id, code)
        if activation:
            if activation.used and not is_remote_sync:
                return {"status": "error", "message": "Código de activación ya utilizado previamente"}
            crud.mark_activation_used(db, activation)
        else:
            logger.info(f"📡 Radar Nube: Sincronizando activación/re-activación remota para {user.uid} (código {code}).")

        # FCM Logic
        topics = [ActivationService._topic_for_role(user.role, settings)]
        cleanup_topics = [settings.fcm_topic_students, settings.fcm_topic_staff, settings.fcm_topic_families]

        try:
            if settings.enable_fcm and fcm.is_available():
                fcm.unsubscribe_token_from_topics(fcm_token, cleanup_topics, settings.firebase_credentials_path)
                fcm.subscribe_token_to_topics(fcm_token, topics, settings.firebase_credentials_path)
        except Exception as e:
            logger.warning(f"Error en suscripción FCM durante activación: {e}")

        try:
            device, removed_uuids = crud.upsert_device_with_limit(db, user.id, device_uuid, fcm_token, settings.max_devices_per_user, device_name=device_name)

            if activation:
                crud.mark_activation_used(db, activation)
            crud.update_device_fcm_status(db, device_uuid, True, fcm_token=fcm_token)

            db.commit() # <<< FORZAMOS COMMIT AQUÍ para asegurar que los datos se guarden
            logger.info(f"💾 Base de Datos: Dispositivo {device_uuid} guardado para {user.name}")

            # Sincronizar con hosting (actualiza fcm_state a 'active')
            from app.services.status_sync import sync_user_status_to_hosting, delete_device_from_hosting
            sync_user_status_to_hosting(user, db, settings)

            # Borrar dispositivos excedentes de la nube (Kill-Switch Multisesión)
            for old_uuid in removed_uuids:
                delete_device_from_hosting(old_uuid, settings)

            # Enviar mensaje FCM de confirmación y bienvenida al dispositivo activado (Deduplicación Unificada)
            if settings.enable_fcm and fcm.is_available() and fcm_token:
                try:
                    fcm.send_notification_to_token(
                        title="¡Sincronización Exitosa!",
                        body=f"Bienvenido al sistema institucional, {user.first_name}.",
                        message_id="ACT-WELCOME-" + user.uid,
                        source="server",
                        token=fcm_token,
                        credentials_path=settings.firebase_credentials_path,
                        extra_data={
                            "type": "ACTIVATION_SUCCESS", # UNIFICADO
                            "category": "SISTEMA",        # CATEGORÍA CORRECTA
                            "user_name": user.name,
                            "user_role": user.role,
                            "rank": user.rank or user.role,
                            "is_gatillador": "true" if user.is_gatillador else "false",
                            "is_authorized": "true" if user.is_gatillador else "false",
                            "uid": user.uid
                        }
                    )
                except Exception as e:
                    logger.warning(f"No se pudo enviar notificación de éxito desde servidor local: {e}")

            return {"status": "success", "device_id": device.id}
        except Exception as e:
            db.rollback()
            logger.exception("Error persistiendo dispositivo en local")
            return {"status": "error", "message": str(e), "retryable": True}
