from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class BatchIntake(BaseModel):
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,31}$")
    sponsor: str = Field(min_length=2, max_length=100)
    recorded_on: date
    lane: Literal["reference", "production"]


class BellIntake(BaseModel):
    serial: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,31}$")
    striker: Literal["spring", "thumb"]
    material: Literal["aluminium", "brass", "steel"]


class Reading(BaseModel):
    pitch_hz: float = Field(ge=300, le=9000, allow_inf_nan=False)
    sustain_ms: float = Field(ge=10, le=3000, allow_inf_nan=False)
    level_db: float = Field(ge=20, le=115, allow_inf_nan=False)
