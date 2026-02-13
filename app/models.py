from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import uuid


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
