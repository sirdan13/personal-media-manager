from pydantic import BaseModel, ConfigDict, field_validator
from typing import Optional, List
from datetime import datetime
from app.core.path_security import is_valid_hex_color

class AlbumCreate(BaseModel):
    name: str
    description: Optional[str] = None

class AlbumUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None

class AlbumOut(BaseModel):
    id: str
    user_id: str
    name: str
    description: Optional[str] = None
    created_at: datetime
    media_count: int = 0
    cover_media_id: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)

class AlbumAddMedia(BaseModel):
    media_ids: List[str]

class TagCreate(BaseModel):
    name: str
    color: Optional[str] = "#38bdf8"

    @field_validator("color")
    @classmethod
    def validate_color(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return "#38bdf8"
        cleaned = v.strip()
        if not is_valid_hex_color(cleaned):
            raise ValueError("Il colore del tag deve essere un codice esadecimale valido (#RRGGBB).")
        return cleaned

class TagOut(BaseModel):
    id: str
    user_id: str
    name: str
    color: str
    created_at: datetime
    media_count: int = 0

    model_config = ConfigDict(from_attributes=True)

class TagMediaRequest(BaseModel):
    media_ids: List[str]
