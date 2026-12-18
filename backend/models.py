"""Pydantic schemas for chat, enquiries, appointments, and admin APIs."""

import datetime as dt
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

from backend.config import COUNSELING_TIME_SLOTS

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
PHONE_REGEX = re.compile(r"^\+?[0-9][0-9\-\s]{7,18}$")
SESSION_ID_REGEX = re.compile(r"^[A-Za-z0-9_\-]{4,80}$")

EnquiryStatus = Literal["new", "contacted", "resolved"]
AppointmentStatus = Literal["scheduled", "completed", "cancelled"]
CounselingMode = Literal["phone", "video", "campus"]


def _validate_session_id_value(value: str) -> str:
    cleaned = value.strip()
    if not SESSION_ID_REGEX.match(cleaned):
        raise ValueError("Invalid session_id format")
    return cleaned


class HistoryTurn(BaseModel):
    """Single message turn in the active voice/text conversation."""

    role: Literal["user", "model"]
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Turn text cannot be blank")
        return cleaned


class ChatRequest(BaseModel):
    """Request body for POST /api/chat."""

    session_id: str = Field(min_length=4, max_length=80)
    message: str = Field(min_length=1, max_length=1000)
    history: list[HistoryTurn] = Field(default_factory=list, max_length=40)
    system_prompt: Optional[str] = Field(default=None, max_length=3000)
    model: Optional[str] = Field(default=None, max_length=64)

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str) -> str:
        return _validate_session_id_value(value)

    @field_validator("message")
    @classmethod
    def strip_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty")
        return cleaned


class ChatResponse(BaseModel):
    """Response returned from POST /api/chat."""

    reply: str
    session_id: str
    model: str
    demo_mode: bool = False
    sources: list[dict[str, str]] = Field(default_factory=list)


class CallEndRequest(BaseModel):
    """Payload sent when a call session terminates."""

    session_id: str = Field(min_length=4, max_length=80)
    turn_count: Optional[int] = Field(default=None, ge=0, le=500)

    @field_validator("session_id")
    @classmethod
    def validate_session_id(cls, value: str) -> str:
        return _validate_session_id_value(value)


class StudentContactBase(BaseModel):
    """Shared student contact fields and validation for enquiries and appointments."""

    session_id: Optional[str] = Field(default=None, max_length=80)
    student_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=160)
    phone: str = Field(min_length=10, max_length=24)
    program_interest: str = Field(min_length=2, max_length=160)

    @field_validator("session_id")
    @classmethod
    def validate_optional_session_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        return _validate_session_id_value(value)

    @field_validator("student_name", "program_interest")
    @classmethod
    def trim_required_strings(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Field must contain at least 2 characters")
        return cleaned

    @field_validator("email")
    @classmethod
    def check_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_REGEX.match(cleaned):
            raise ValueError("Please provide a valid email address")
        return cleaned

    @field_validator("phone")
    @classmethod
    def check_phone(cls, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value.strip())
        digits_only = re.sub(r"\D", "", cleaned)
        if not PHONE_REGEX.match(cleaned) or len(digits_only) < 10 or len(digits_only) > 15:
            raise ValueError("Please provide a valid 10-15 digit phone number")
        return cleaned


class EnquiryCreate(StudentContactBase):
    """Payload to create a new student admission enquiry."""

    qualification: str = Field(default="", max_length=120)
    message: str = Field(default="", max_length=1500)

    @field_validator("qualification", "message")
    @classmethod
    def trim_optional_strings(cls, value: str) -> str:
        return value.strip()


class AppointmentCreate(StudentContactBase):
    """Payload to book a counseling appointment slot."""

    preferred_date: dt.date
    preferred_time: str = Field(min_length=4, max_length=20)
    counseling_mode: CounselingMode = "phone"
    notes: str = Field(default="", max_length=1000)

    @field_validator("notes")
    @classmethod
    def trim_notes(cls, value: str) -> str:
        return value.strip()

    @field_validator("preferred_date")
    @classmethod
    def check_not_past_date(cls, value: dt.date) -> dt.date:
        if value < dt.date.today():
            raise ValueError("Preferred date cannot be in the past")
        return value

    @field_validator("preferred_time")
    @classmethod
    def check_slot(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned not in COUNSELING_TIME_SLOTS:
            raise ValueError(f"Preferred time must be one of: {', '.join(COUNSELING_TIME_SLOTS)}")
        return cleaned


class EnquiryStatusUpdate(BaseModel):
    """Admin status update for an enquiry."""

    status: EnquiryStatus


class AppointmentStatusUpdate(BaseModel):
    """Admin status update for an appointment."""

    status: AppointmentStatus
