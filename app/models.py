from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import uuid
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text, func, JSON, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


SCHEDULE_STATUS_SCHEDULED = "scheduled"
SCHEDULE_STATUS_SENDING = "sending"
SCHEDULE_STATUS_SENT = "sent"
SCHEDULE_STATUS_PARTIAL = "partial"
SCHEDULE_STATUS_EXPIRED = "expired"
SCHEDULE_STATUS_FAILED = "failed"
SCHEDULE_STATUS_CANCELLED = "cancelled"

ALERT_CATEGORY_EMERGENCY = "EMERGENCY"
ALERT_CATEGORY_OPERATIONAL = "OPERATIONAL"
ALERT_CATEGORY_SIMULACRO = "SIMULACRO"

OPERATIONAL_CREDIT_STATUS_RESERVED = "reserved"
OPERATIONAL_CREDIT_STATUS_CONSUMED = "consumed"
OPERATIONAL_CREDIT_STATUS_RELEASED = "released"

OPERATIONAL_CREDIT_SOURCE_TRIGGER = "trigger_alert"
OPERATIONAL_CREDIT_SOURCE_MANUAL = "manual_send"
OPERATIONAL_CREDIT_SOURCE_SCHEDULE = "schedule"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str] = mapped_column(String(64), unique=True, nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    dni: Mapped[str] = mapped_column(String(32), unique=True, nullable=True, index=True)
    first_name: Mapped[str] = mapped_column(String(80), nullable=True)
    last_name: Mapped[str] = mapped_column(String(80), nullable=True)
    initial_grade: Mapped[str | None] = mapped_column(String(3), nullable=True)
    rank: Mapped[str | None] = mapped_column(String(50), nullable=True) # v7.1.2: Cargo (Director, etc)
    role: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_gatillador: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    devices: Mapped[list["Device"]] = relationship("Device", back_populates="user")
    activations: Mapped[list["Activation"]] = relationship("Activation", back_populates="user")


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    device_uuid: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    device_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    fcm_token: Mapped[str] = mapped_column(String(512), nullable=False)
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    fcm_enabled: Mapped[bool | None] = mapped_column(Boolean, nullable=True, index=True)
    is_authorized_gatillador: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    fcm_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    fcm_last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship("User", back_populates="devices")


class Activation(Base):
    __tablename__ = "activations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    used: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    user: Mapped[User] = relationship("User", back_populates="activations")


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    message_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="server", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class MessageAudience(Base):
    __tablename__ = "message_audiences"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    targets: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    topics: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    lan_ports: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Read(Base):
    __tablename__ = "reads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    message_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True) # 1: OK, 2: HELP, 3: INJURED
    location: Mapped[str | None] = mapped_column(String(60), nullable=True) # "lat,long"
    sector: Mapped[str | None] = mapped_column(String(30), nullable=True)
    estudiantes_cargo: Mapped[int | None] = mapped_column(Integer, nullable=True)
    read_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    __table_args__ = (
        Index('idx_reads_user_message', 'user_id', 'message_id', unique=False),
    )


class ScheduledNotification(Base):
    __tablename__ = "scheduled_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    sender_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    sender_role: Mapped[str | None] = mapped_column(String(80), nullable=True)
    topics: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    lan_ports: Mapped[list[int]] = mapped_column(JSON, nullable=False, default=list)
    send_lan: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    send_fcm: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=SCHEDULE_STATUS_SCHEDULED, index=True)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    sending_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    message_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class OperationalAlertCredit(Base):
    __tablename__ = "operational_alert_credits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    credit_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    sender_key: Mapped[str] = mapped_column(String(240), nullable=False, default="unknown", index=True)
    sender_label: Mapped[str] = mapped_column(String(240), nullable=False, default="unknown")
    source_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    source_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=OPERATIONAL_CREDIT_STATUS_RESERVED,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        index=True,
    )

    __table_args__ = (
        Index("idx_operational_credit_sender_date_status", "sender_key", "credit_date", "status"),
    )


@dataclass(frozen=True)
class AlertPayload:
    event_id: str
    title: str
    message: str

    def with_channel_suffix(self, channel: str) -> "AlertPayload":
        tag = f"({channel})"
        title = self.title.strip() if self.title else "Alerta Escolar"
        if tag not in title:
            title = f"{title} {tag}".strip()
        return AlertPayload(event_id=self.event_id, title=title, message=self.message)

    def to_dict(self) -> dict:
        return {
            "eventId": self.event_id,
            "title": self.title,
            "message": self.message,
        }


def generate_event_id(prefix: str = "evento") -> str:
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    random_part = uuid.uuid4().hex[:8]
    return f"{prefix}-{timestamp}-{random_part}"


def build_channel_event_id(event_id: str, channel: str) -> str:
    if not event_id:
        return event_id
    normalized = channel.strip().lower().replace(" ", "-")
    if not normalized:
        return event_id
    suffix = f"-{normalized}"
    if event_id.endswith(suffix):
        return event_id
    return f"{event_id}{suffix}"


COMMUNICATION_METHOD_LAN = "LAN"
COMMUNICATION_METHOD_FCM = "FCM"
COMMUNICATION_METHOD_HOSTING = "HOSTING"


class ReadingConfirmation(Base):
    """
    Tabla para almacenar confirmaciones de lectura desde el "buzón" (Hosting PHP).
    
    Esta tabla es parte de la Arquitectura de Buzón con Sincronización Diferida.
    Almacena confirmaciones de lectura que:
    - Llegan del Hosting PHP (vía polling del servidor Python)
    - Vienen directamente de LAN (Socket TCP)
    - Vienen de FCM
    
    El servidor Python vincula el DNI recibido con la base de datos local
    para obtener Nombre, Apellido y otros datos del usuario.
    """
    __tablename__ = "reading_confirmations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    dni: Mapped[str] = mapped_column(String(32), nullable=True, index=True)
    uid: Mapped[str] = mapped_column(String(64), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    location: Mapped[str | None] = mapped_column(String(60), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(30), nullable=True)
    estudiantes_cargo: Mapped[int | None] = mapped_column(Integer, nullable=True)
    battery: Mapped[int | None] = mapped_column(Integer, nullable=True) # v7.4 Telemetría
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    communication_method: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    processed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    
    user: Mapped[User | None] = relationship("User")

    __table_args__ = (
        Index('idx_reading_confirmations_message_dni', 'message_id', 'dni', unique=True),
    )


class MessageReadStatistics(Base):
    """
    Tabla de estadísticas de lectura por mensaje.
    
    Proporciona un resumen rápido de quién leyó cada mensaje
    sin necesidad de hacer JOIN complicados.
    """
    __tablename__ = "message_read_statistics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    total_confirmations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_users_read: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), index=True)


class SchoolZone(Base):
    """
    Define polígonos de zonas de la escuela.
    """
    __tablename__ = "school_zones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    profile_id: Mapped[int] = mapped_column(Integer, ForeignKey("geo_profiles.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str | None] = mapped_column(String(200), nullable=True, default="")
    is_master_perimeter: Mapped[bool] = mapped_column(Boolean, default=False)
    color: Mapped[str | None] = mapped_column(String(20), nullable=True, default="#2563EB")
    coordinates: Mapped[dict] = mapped_column(JSON, nullable=False) # GeoJSON polygon
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GeoProfile(Base):
    """
    Agrupa un conjunto de zonas bajo un nombre (ej: 'Mapa Principal').
    Solo un perfil puede estar activo a la vez.
    """
    __tablename__ = "geo_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    """
    Tabla de auditoría para trackear cambios en datos críticos.
    Útil para recuperación de borrados accidentales y compliance.
    """
    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    table_name: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    record_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(10), nullable=False, index=True)  # INSERT, UPDATE, DELETE
    old_values: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_values: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    changed_by: Mapped[str | None] = mapped_column(String(100), nullable=True)  # Usuario o sistema
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class FamilyStudentLink(Base):
    """
    Asociación táctica entre un usuario Familiar (Padre/Tutor) y sus estudiantes a cargo (Hijos).
    """
    __tablename__ = "family_student_links"
    __table_args__ = (
        Index("idx_family_student_link", "family_user_id", "student_user_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    family_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    student_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    family_user: Mapped[User] = relationship("User", foreign_keys=[family_user_id])
    student_user: Mapped[User] = relationship("User", foreign_keys=[student_user_id])
