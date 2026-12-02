from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, field_serializer


class MemeImageSchema(BaseModel):
    id: UUID
    filename: str
    size: int
    media_type: str
    created_time: datetime

    @field_serializer("created_time")
    def serialize_created_time(self, value: datetime) -> str:
        return value.isoformat()


class MemeListItemSchema(MemeImageSchema):
    thumbnail: str | None = None
