from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator

_UNIT_TYPE_TO_BOOKING_TYPE = {
    "seat": "seat_based",
    "general_admission": "capacity_based",
    "capacity": "capacity_based",
    "zone": "capacity_based",
    "time_slot": "slot_based",
    "slot": "slot_based",
    "room": "resource_based",
    "resource": "resource_based",
    "suite": "resource_based",
    "ticket_tier": "inventory_based",
    "inventory": "inventory_based",
    "sku": "inventory_based",
}


class DomainConfig(BaseModel):
    domain_name: str = Field(description="Name of the domain, e.g. seat_booking")
    unit_type: str = Field(description="Type of the booking unit, e.g. seat, time_slot")
    hold_duration_secs: int = Field(description="How long a pending hold lasts in seconds")
    cancellation_rule: str = Field(description="Rule dictating cancellation behavior")
    capacity_mode: str = Field(description="strict or overbooking_allowed")
    overbooking_tolerance_percent: float = Field(default=0.0)
    resource_id_regex: str = Field(description="Regex for valid resource IDs")
    max_capacity: int = Field(default=1, description="Base capacity for a resource")

    # Extended metadata & strategy fields (backward-compatible)
    booking_type: Optional[str] = Field(
        default=None,
        description="seat_based | capacity_based | slot_based | resource_based | inventory_based",
    )
    display_name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    pricing: Optional[Dict[str, Any]] = None
    max_per_user: Optional[int] = None
    payment_required: bool = False
    seat_layout: Optional[Dict[str, Any]] = None
    slot_config: Optional[Dict[str, Any]] = None
    resources: Optional[List[Dict[str, Any]]] = None
    inventory_items: Optional[List[Dict[str, Any]]] = None

    @model_validator(mode="after")
    def _infer_booking_type(self) -> "DomainConfig":
        if not self.booking_type:
            self.booking_type = _UNIT_TYPE_TO_BOOKING_TYPE.get(self.unit_type, "capacity_based")
        return self
