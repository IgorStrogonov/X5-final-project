from datetime import date, datetime
from typing import Annotated, Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

BookingStatus = Literal["pending", "confirmed", "cancelled"]
PositiveId = Annotated[int, Field(ge=1, le=2**63 - 1)]

class ResponseModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

class TokenRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)

class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"

class CreateResourceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    capacity: int = Field(ge=1, le=500)
    is_active: bool = True

class ResourceResponse(ResponseModel):
    id: int
    name: str
    capacity: int
    is_active: bool
    created_at: datetime

class CreateBookingRequest(BaseModel):
    resource_id: PositiveId
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    comment: str | None = Field(default=None, max_length=500)
    @field_validator("starts_at", "ends_at", mode="before")
    @classmethod
    def require_date_time_string(cls, value):
        if not isinstance(value, str) or "T" not in value.upper():
            raise ValueError("Ожидается строка date-time со смещением")
        return value

class BookingResponse(ResponseModel):
    id: int
    resource_id: int
    user_id: int
    starts_at: datetime
    ends_at: datetime
    status: BookingStatus
    comment: str | None
    created_at: datetime
    calendar_data_stale: bool = False

class Pagination(BaseModel):
    total: int
    limit: int
    offset: int
    has_more: bool

class Page[T](BaseModel):
    data: list[T]
    pagination: Pagination

def page(data, total, limit, offset):
    return {
        "data": data,
        "pagination": {"total": total, "limit": limit, "offset": offset, "has_more": offset + limit < total},
    }

class Slot(BaseModel):
    starts_at: datetime
    ends_at: datetime

class AvailabilityResponse(BaseModel):
    resource_id: int
    date: date
    slots: list[Slot]

class CreateEquipmentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")

class EquipmentResponse(ResponseModel):
    id: int
    name: str

class AssignEquipmentRequest(BaseModel):
    equipment_id: PositiveId

class AssignmentResponse(ResponseModel):
    resource_id: int
    equipment_id: int