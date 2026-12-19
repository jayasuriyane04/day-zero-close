"""Validated boundaries for operator input and snapshot settings."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Settings(BaseModel):
    asof: date
    month: str = Field(default="", pattern=r"^(?:[0-9]{4}-(?:0[1-9]|1[0-2]))?$")


class Review(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    action: Literal["Lock", "Approve", "Reject", "Save case"]
    actor: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=600)
    scope: str = Field(min_length=1, max_length=200)
    expected: Literal["EXCEPTION", "PENDING", "CLOSED", "NOT_COVERED"] | None = None
