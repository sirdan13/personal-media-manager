from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import List, Optional, Dict, Any
from datetime import datetime
from app.core.path_security import is_valid_sha256


class ScanStartRequest(BaseModel):
    total_files_discovered: int = Field(0, ge=0)


class ScanBatchItem(BaseModel):
    filename: str = Field(..., min_length=1, max_length=1024)
    relative_path: str = Field(..., min_length=1, max_length=2048)
    extension: str = Field(..., max_length=32)
    mime_type: str = Field(..., max_length=128)
    size_bytes: int = Field(..., ge=0)
    sha256: str = Field(..., min_length=64, max_length=64)
    filesystem_modified_at: Optional[datetime] = None
    filesystem_created_at: Optional[datetime] = None
    captured_at: Optional[datetime] = None
    width: Optional[int] = None
    height: Optional[int] = None
    duration_seconds: Optional[float] = None
    metadata_json: Optional[Dict[str, Any]] = None
    thumbnail_base64: Optional[str] = Field(None, max_length=3_000_000)  # ~2.2 MB decoded cap

    @field_validator("sha256")
    @classmethod
    def validate_sha256(cls, v: str) -> str:
        cleaned = (v or "").strip().lower()
        if not is_valid_sha256(cleaned):
            raise ValueError("sha256 deve essere una stringa esadecimale valida di 64 caratteri.")
        return cleaned


class ScanBatchRequest(BaseModel):
    items: List[ScanBatchItem] = Field(..., max_length=200)
    checkpoint_path: Optional[str] = Field(None, max_length=2048)

class ScanBatchResponse(BaseModel):
    processed: int
    new_media_created: int
    duplicate_instances_associated: int
    failed: int

class ScanCompleteRequest(BaseModel):
    total_processed: int
    failed_files: int = 0
    error_message: Optional[str] = None

class ScanJobOut(BaseModel):
    id: str
    source_id: str
    source_name: Optional[str] = None
    status: str
    total_files_discovered: int
    processed_files: int
    failed_files: int
    last_checkpoint_path: Optional[str] = None
    error_message: Optional[str] = None
    started_at: datetime
    completed_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
