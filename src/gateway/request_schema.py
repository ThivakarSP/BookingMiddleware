from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
import uuid

from pydantic import BaseModel, Field, field_validator


class BookingRequest(BaseModel):
    domain: str
    resource_id: Optional[str] = None
    resource_ids: Optional[List[str]] = None
    quantity: int = Field(default=1, ge=1, le=100)
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    provider: Optional[str] = None
    extra_data: Optional[Dict[str, Any]] = None


class BookingResponse(BaseModel):
    booking_id: uuid.UUID
    status: str
    hold_expires_at: Optional[datetime] = None


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Invalid email address")
        return cleaned


class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class UserProfileUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    password: Optional[str] = Field(default=None, min_length=6, max_length=128)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: str
    name: str
    role: str
    is_active: bool
    created_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: Optional[str] = None
    token_type: str = "bearer"
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(..., min_length=10)


class StreamTicketResponse(BaseModel):
    ticket: str
    expires_in: int = 60


class AdminUserUpdate(BaseModel):
    role: Optional[Literal["customer", "admin"]] = None
    is_active: Optional[bool] = None
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)


class PaymentRequest(BaseModel):
    payment_method: str = "card"
    card_last4: Optional[str] = "4242"
    amount: Optional[float] = Field(default=None, ge=0.0)
    currency: str = "USD"
    provider_ref: Optional[str] = None


class PaymentIntentRequest(BaseModel):
    payment_method: str = "card"
    currency: str = "USD"
    amount: Optional[float] = Field(default=None, ge=0.0)


class PaymentWebhookRequest(BaseModel):
    booking_id: uuid.UUID
    provider_ref: str = Field(..., min_length=1, max_length=255)
    status: Literal["verified", "failed"] = "verified"
    amount: Optional[float] = Field(default=None, ge=0.0)
    currency: str = "USD"


class RescheduleRequest(BaseModel):
    new_resource_id: str = Field(..., min_length=1)
    provider: Optional[str] = None


class AdminBookingActionRequest(BaseModel):
    reason: Optional[str] = None


class DomainConfigCreate(BaseModel):
    domain_name: str = Field(..., min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    unit_type: str = "unit"
    booking_type: Optional[str] = None
    display_name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    hold_duration_secs: int = Field(default=120, ge=10, le=86400)
    cancellation_rule: str = "allowed"
    capacity_mode: str = "strict"
    overbooking_tolerance_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    resource_id_regex: str = r"^[A-Za-z0-9_:-]+$"
    max_capacity: int = Field(default=1, ge=1)
    max_per_user: Optional[int] = Field(default=None, ge=1)
    payment_required: bool = False
    pricing: Optional[Dict[str, Any]] = None
    seat_layout: Optional[Dict[str, Any]] = None
    slot_config: Optional[Dict[str, Any]] = None
    resources: Optional[List[Dict[str, Any]]] = None
    inventory_items: Optional[List[Dict[str, Any]]] = None


class DomainConfigUpdate(BaseModel):
    unit_type: Optional[str] = None
    booking_type: Optional[str] = None
    display_name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    hold_duration_secs: Optional[int] = Field(default=None, ge=10, le=86400)
    cancellation_rule: Optional[str] = None
    capacity_mode: Optional[str] = None
    overbooking_tolerance_percent: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    resource_id_regex: Optional[str] = None
    max_capacity: Optional[int] = Field(default=None, ge=1)
    max_per_user: Optional[int] = Field(default=None, ge=1)
    payment_required: Optional[bool] = None
    pricing: Optional[Dict[str, Any]] = None
    seat_layout: Optional[Dict[str, Any]] = None
    slot_config: Optional[Dict[str, Any]] = None
    resources: Optional[List[Dict[str, Any]]] = None
    inventory_items: Optional[List[Dict[str, Any]]] = None


class SeatLayoutUpdateRequest(BaseModel):
    seat_layout: Dict[str, Any]


class CapacityUpdateRequest(BaseModel):
    max_capacity: Optional[int] = Field(default=None, ge=1)
    overbooking_tolerance_percent: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    capacity_mode: Optional[str] = None
    max_per_user: Optional[int] = Field(default=None, ge=1)


class SlotConfigUpdateRequest(BaseModel):
    slot_config: Dict[str, Any]


class ResourcesUpdateRequest(BaseModel):
    resources: List[Dict[str, Any]]


class InventoryUpdateRequest(BaseModel):
    inventory_items: List[Dict[str, Any]]


class RateLimitConfigUpdate(BaseModel):
    window_secs: Optional[int] = Field(default=None, ge=1, le=3600)
    strategy: Optional[Literal["static", "adaptive"]] = None
    limits: Optional[Dict[str, int]] = None


class BlacklistUpdateRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=120)
    action: Literal["add", "remove"] = "add"
    reason: Optional[str] = None


class PlatformSettingsUpdate(BaseModel):
    rate_limit_strategy: Optional[Literal["static", "adaptive"]] = None
    fraud_cancel_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    impossible_travel_threshold: Optional[float] = Field(default=None, gt=0.0)
    anomaly_min_volume: Optional[int] = Field(default=None, ge=1)
