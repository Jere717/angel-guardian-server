from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class UserRole(str, Enum):
    estudiante = "estudiante"
    personal = "personal"
    familia = "familia"
    familiar = "familiar"


class UserCreate(BaseModel):
    dni: str = Field(..., min_length=6, max_length=32)
    uid: Optional[str] = Field(default=None, max_length=64)
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    role: UserRole
    rank: Optional[str] = Field(default=None, max_length=50)
    initial_grade: Optional[str] = Field(default=None, max_length=3)


class UserUpdate(BaseModel):
    dni: Optional[str] = Field(default=None, min_length=6, max_length=32)
    uid: Optional[str] = Field(default=None, max_length=64)
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    role: Optional[UserRole] = None
    rank: Optional[str] = Field(default=None, max_length=50)
    initial_grade: Optional[str] = Field(default=None, max_length=3)
    active: Optional[bool] = None
    is_gatillador: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=4)


class UserCreated(BaseModel):
    user_id: int
    uid: str


class ActivationCreated(BaseModel):
    code: str
    expires_at: str


class ActivationCodeOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ttl_minutes: int | None = Field(default=None, ge=0, le=525600, strict=True)
    auto_approve: bool = Field(default=True, strict=True)


class FamilyLinkRequest(BaseModel):
    identifiers: List[str] = Field(..., min_length=1)



class ActivationRequest(BaseModel):
    uid: str = Field(..., min_length=4, max_length=120)  # Solo UID
    code: str = Field(..., min_length=4, max_length=32)
    device_uuid: str = Field(..., min_length=4, max_length=120)
    device_name: Optional[str] = Field(default=None, max_length=100)
    fcm_token: str = Field(..., min_length=6, max_length=512)


class ActivationResult(BaseModel):
    device_id: int
    uid: str
    subscribed_topics: List[str]


class FcmStatusUpdate(BaseModel):
    device_uuid: str = Field(..., min_length=4, max_length=120)
    fcm_enabled: bool
    fcm_token: Optional[str] = Field(default=None, min_length=6, max_length=512)
    device_name: Optional[str] = Field(default=None, max_length=100) # v7.9.6
    last_error: Optional[str] = Field(default=None, max_length=500)


class SendNotification(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field(..., min_length=1, max_length=500)
    category: Optional[str] = Field(default=None, max_length=32)
    sender_name: Optional[str] = Field(default=None, alias="senderName", max_length=120)
    sender_role: Optional[str] = Field(default=None, alias="senderRole", max_length=80)
    message_id: Optional[str] = Field(default=None, alias="messageId", min_length=4, max_length=40)
    topics: List[str] = Field(default_factory=list)
    send_lan: bool = Field(default=False, alias="sendLAN")
    send_fcm: Optional[bool] = Field(default=True, alias="sendFCM")
    lan_ports: List[int] = Field(default_factory=list, alias="lanPorts")
    model_config = ConfigDict(populate_by_name=True)


class SendResult(BaseModel):
    message_id: str


class TriggerAlertContent(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    message: str = Field(..., min_length=1, max_length=500)
    category: Optional[str] = Field(default=None, max_length=32)
    sender_name: Optional[str] = Field(default=None, alias="senderName", max_length=120)
    sender_role: Optional[str] = Field(default=None, alias="senderRole", max_length=80)
    event_id: Optional[str] = Field(default=None, alias="eventId")
    message_id: Optional[str] = Field(default=None, alias="messageId", min_length=4, max_length=40)
    model_config = ConfigDict(populate_by_name=True)


class TriggerAlertRequest(BaseModel):
    auth_token: Optional[str] = Field(default=None, min_length=4, max_length=128)
    targets: List[str] = Field(..., min_length=1)
    modes: List[str] = Field(..., min_length=1)
    title: Optional[str] = Field(default=None, min_length=1, max_length=160)
    message: Optional[str] = Field(default=None, min_length=1, max_length=500)
    category: Optional[str] = Field(default=None, max_length=32)
    sender_name: Optional[str] = Field(default=None, alias="senderName", max_length=120)
    sender_role: Optional[str] = Field(default=None, alias="senderRole", max_length=80)
    event_id: Optional[str] = Field(default=None, alias="eventId")
    message_id: Optional[str] = Field(default=None, alias="messageId", min_length=4, max_length=40)
    alert: Optional[TriggerAlertContent] = None
    model_config = ConfigDict(populate_by_name=True)


class ReadRequest(BaseModel):
    device_uuid: str = Field(..., min_length=4, max_length=120)
    message_id: str = Field(..., min_length=4, max_length=40)
    status: Optional[int] = Field(default=None)
    location: Optional[str] = Field(default=None, max_length=60)
    sector: Optional[str] = Field(default=None, max_length=30)
    estudiantes_cargo: Optional[int] = Field(default=None)


class ReadResult(BaseModel):
    user_id: int
    message_id: str
    read_at: datetime


class ScheduleNotification(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field(..., min_length=1, max_length=500)
    category: Optional[str] = Field(default=None, max_length=32)
    sender_name: Optional[str] = Field(default=None, alias="senderName", max_length=120)
    sender_role: Optional[str] = Field(default=None, alias="senderRole", max_length=80)
    send_at: datetime = Field(..., alias="sendAt")
    topics: List[str] = Field(default_factory=list)
    lan_ports: List[int] = Field(default_factory=list, alias="lanPorts")
    send_lan: bool = Field(default=False, alias="sendLAN")
    send_fcm: Optional[bool] = Field(default=True, alias="sendFCM")
    send_all: bool = Field(default=False, alias="sendAll")
    model_config = ConfigDict(populate_by_name=True)


class ConfirmationPayloadHeader(BaseModel):
    """Header del protocolo de confirmación de lectura"""
    version: str = Field(default="1.0")
    tipo: str = Field(default="ACK_LECTURA")


class ConfirmationPayloadBody(BaseModel):
    """Payload del protocolo de confirmación de lectura"""
    dni: Optional[str] = Field(default=None, min_length=6, max_length=32)
    uid: Optional[str] = Field(default=None, max_length=64)
    id_alerta: str = Field(..., min_length=1, max_length=40, alias="idAlerta")
    timestamp: str = Field(...)
    metodo: str = Field(default="FCM")  # FCM, LAN, HOSTING
    status: Optional[int] = Field(default=None)
    location: Optional[str] = Field(default=None, max_length=60)
    sector: Optional[str] = Field(default=None, max_length=30)
    estudiantes_cargo: Optional[int] = Field(default=None)
    model_config = ConfigDict(populate_by_name=True)


class ReadingConfirmationRequest(BaseModel):
    """Request para registrar una confirmación de lectura (desde Hosting PHP o App)"""
    header: ConfirmationPayloadHeader
    payload: ConfirmationPayloadBody


class GatilladorLoginRequest(BaseModel):
    uid: str = Field(..., min_length=4, max_length=64)
    password: str = Field(..., min_length=4)
    device_uuid: str = Field(..., min_length=4, max_length=120)
    device_name: Optional[str] = Field(default=None, max_length=100)


class GatilladorLoginResponse(BaseModel):
    status: str
    token: str
    is_authorized: bool
    name: str
    role: str

class DeviceDTO(BaseModel):
    id: int
    device_uuid: str
    device_name: Optional[str]
    activated_at: datetime
    is_authorized_gatillador: bool
    fcm_enabled: Optional[bool]
    model_config = ConfigDict(from_attributes=True)


class ReadingConfirmationDTO(BaseModel):
    """DTO para una confirmación de lectura procesada"""
    id: int
    message_id: str
    dni: Optional[str]
    uid: Optional[str]
    user_id: Optional[int]
    status: Optional[int]
    location: Optional[str]
    sector: Optional[str]
    estudiantes_cargo: Optional[int]
    timestamp: datetime
    communication_method: str
    received_at: datetime
    processed: bool
    processed_at: Optional[datetime]


class UserReadInfo(BaseModel):
    """Información de un usuario que leyó una alerta"""
    user_id: int
    dni: str
    uid: Optional[str]
    first_name: str
    last_name: str
    read_at: datetime
    communication_method: str
    status: Optional[int] = None
    location: Optional[str] = None
    sector: Optional[str] = None
    estudiantes_cargo: Optional[int] = None


class MessageReadersResponse(BaseModel):
    """Respuesta con lista de usuarios que leyeron una alerta"""
    message_id: str
    title: str
    total_readers: int
    total_confirmations: int
    readers: List[UserReadInfo]
