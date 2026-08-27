from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class UserRole(str, Enum):
    estudiante = "estudiante"
    personal = "personal"
    familiar = "familiar"


class UserCreate(BaseModel):
    dni: str = Field(..., min_length=6, max_length=32)
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    role: UserRole
    initial_grade: Optional[int] = Field(default=None, ge=1, le=7)


class UserUpdate(BaseModel):
    dni: Optional[str] = Field(default=None, min_length=6, max_length=32)
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    role: Optional[UserRole] = None
    initial_grade: Optional[int] = Field(default=None, ge=1, le=7)
    active: Optional[bool] = None


class UserCreated(BaseModel):
    user_id: int


class ActivationCreated(BaseModel):
    code: str
    expires_at: str


class ActivationRequest(BaseModel):
    dni: str = Field(..., min_length=6, max_length=32)
    code: str = Field(..., min_length=4, max_length=32)
    device_uuid: str = Field(..., min_length=4, max_length=120)
    fcm_token: str = Field(..., min_length=6, max_length=512)


class ActivationResult(BaseModel):
    device_id: int
    subscribed_topics: List[str]


class FcmStatusUpdate(BaseModel):
    device_uuid: str = Field(..., min_length=4, max_length=120)
    fcm_enabled: bool
    fcm_token: Optional[str] = Field(default=None, min_length=6, max_length=512)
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
    dni: str = Field(..., min_length=6, max_length=32)
    id_alerta: str = Field(..., min_length=1, max_length=40, alias="idAlerta")
    timestamp: str = Field(...)
    metodo: str = Field(default="FCM")  # FCM, LAN, HOSTING
    model_config = ConfigDict(populate_by_name=True)


class ReadingConfirmationRequest(BaseModel):
    """Request para registrar una confirmación de lectura (desde Hosting PHP o App)"""
    header: ConfirmationPayloadHeader
    payload: ConfirmationPayloadBody


class ReadingConfirmationDTO(BaseModel):
    """DTO para una confirmación de lectura procesada"""
    id: int
    message_id: str
    dni: str
    user_id: Optional[int]
    timestamp: datetime
    communication_method: str
    received_at: datetime
    processed: bool
    processed_at: Optional[datetime]


class UserReadInfo(BaseModel):
    """Información de un usuario que leyó una alerta"""
    user_id: int
    dni: str
    first_name: str
    last_name: str
    read_at: datetime
    communication_method: str


class MessageReadersResponse(BaseModel):
    """Respuesta con lista de usuarios que leyeron una alerta"""
    message_id: str
    title: str
    total_readers: int
    total_confirmations: int
    readers: List[UserReadInfo]
