from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field


class UserRole(str, Enum):
    student = "student"
    staff = "staff"
    family = "family"
    families = "familias"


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


class SendNotification(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field(..., min_length=1)
    topics: List[str] = Field(default_factory=list)
    send_lan: bool = Field(default=False, alias="sendLAN")
    send_fcm: Optional[bool] = Field(default=True, alias="sendFCM")
    lan_ports: List[int] = Field(default_factory=list, alias="lanPorts")
    model_config = ConfigDict(populate_by_name=True)


class SendResult(BaseModel):
    message_id: str


class TriggerAlertContent(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    message: str = Field(..., min_length=1)
    event_id: Optional[str] = Field(default=None, alias="eventId")
    model_config = ConfigDict(populate_by_name=True)


class TriggerAlertRequest(BaseModel):
    auth_token: Optional[str] = Field(default=None, min_length=4, max_length=128)
    targets: List[str] = Field(..., min_length=1)
    modes: List[str] = Field(..., min_length=1)
    alert: TriggerAlertContent


class ReadRequest(BaseModel):
    device_uuid: str = Field(..., min_length=4, max_length=120)
    message_id: str = Field(..., min_length=4, max_length=40)


class ReadResult(BaseModel):
    user_id: int
    message_id: str
    read_at: datetime


class ScheduleNotification(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    body: str = Field(..., min_length=1)
    send_at: datetime = Field(..., alias="sendAt")
    topics: List[str] = Field(default_factory=list)
    lan_ports: List[int] = Field(default_factory=list, alias="lanPorts")
    send_lan: bool = Field(default=False, alias="sendLAN")
    send_fcm: Optional[bool] = Field(default=True, alias="sendFCM")
    send_all: bool = Field(default=False, alias="sendAll")
    model_config = ConfigDict(populate_by_name=True)
