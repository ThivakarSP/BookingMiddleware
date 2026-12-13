from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
import re
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from src.data.models import Booking
from src.engine import state_store
from src.engine.domain_adapter import DomainConfig


def _ensure_tz(dt: Optional[datetime]) -> Optional[datetime]:
    """Ensure datetime is timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _compute_summary(items: List[Dict[str, Any]]) -> Dict[str, int]:
    return {
        "total": sum(int(item.get("total", 0)) for item in items),
        "available": sum(int(item.get("available", 0)) for item in items),
        "locked": sum(int(item.get("locked", 0)) for item in items),
        "confirmed": sum(int(item.get("confirmed", 0)) for item in items),
    }


class BookingStrategy(ABC):
    """Abstract base strategy for domain-specific booking rules and availability."""

    def __init__(self, config: DomainConfig):
        self.config = config

    def _effective_capacity(self, base_capacity: Optional[int] = None) -> int:
        cap = int(base_capacity if base_capacity is not None else self.config.max_capacity)
        if self.config.capacity_mode == "overbooking_allowed":
            cap += int(cap * (self.config.overbooking_tolerance_percent / 100.0))
        return cap

    def resource_capacity(self, resource_id: str) -> int:
        return self._effective_capacity()

    def _validate_resource_id(self, resource_id: str) -> None:
        if not re.match(self.config.resource_id_regex, resource_id):
            raise ValueError(f"Invalid resource_id format for domain {self.config.domain_name}")

    def _resolve_quantity(self, quantity: Optional[int], extra_data: Optional[Dict[str, Any]]) -> int:
        if quantity is not None and quantity != 1:
            qty = int(quantity)
        elif extra_data and extra_data.get("quantity") is not None:
            qty = int(extra_data["quantity"])
        else:
            qty = int(quantity) if quantity is not None else 1
        if qty < 1:
            raise ValueError("Quantity must be at least 1")
        return qty

    def _new_hold_expiry(self) -> datetime:
        return datetime.now(timezone.utc) + timedelta(seconds=self.config.hold_duration_secs)

    def _check_idempotency(
        self, session: Session, idempotency_key: Optional[str]
    ) -> Optional[Booking]:
        if not idempotency_key:
            return None
        state_store.acquire_scope_lock(session, "idempotency", self.config.domain_name, idempotency_key)
        existing = state_store.get_by_idempotency_key(
            session, self.config.domain_name, idempotency_key
        )
        if existing and existing.status in ("pending", "confirmed"):
            return existing
        return None

    @abstractmethod
    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        ...

    def reserve_batch(
        self,
        session: Session,
        resource_ids: List[str],
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> List[Booking]:
        raise ValueError(
            f"Batch reservation is not supported for booking_type '{self.config.booking_type}'"
        )

    def reschedule(
        self,
        session: Session,
        booking_id: uuid.UUID,
        new_resource_id: str,
        provider: Optional[str] = None,
        extra_data: Optional[Dict[str, Any]] = None,
    ) -> Booking:
        raise ValueError(
            f"Rescheduling is not supported for booking_type '{self.config.booking_type}'"
        )

    @abstractmethod
    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        ...

    def commit(
        self, session: Session, booking_id: uuid.UUID, booking: Optional[Booking] = None
    ) -> Booking:
        if booking is None:
            booking = state_store.get_booking_for_update(session, booking_id)
        if not booking:
            raise ValueError("Booking not found")

        if booking.status == "pending":
            now = datetime.now(timezone.utc)
            expires = _ensure_tz(booking.hold_expires_at)
            if expires and expires <= now:
                booking.status = "expired"
                raise ValueError("Hold has expired")
            booking.status = "confirmed"
        elif booking.status != "confirmed":
            raise ValueError(f"Cannot commit booking in status {booking.status}")
        return booking

    def cancel(
        self, session: Session, booking_id: uuid.UUID, booking: Optional[Booking] = None
    ) -> Booking:
        if booking is None:
            booking = state_store.get_booking_for_update(session, booking_id)
        if not booking:
            raise ValueError("Booking not found")

        if (
            self.config.cancellation_rule == "strict_no_refunds"
            and booking.status == "confirmed"
        ):
            raise ValueError("Cancellations are not allowed for this domain")

        booking.status = "cancelled"
        return booking

    def expire_stale_holds(self, session: Session) -> int:
        return state_store.expire_stale_holds(session, domain=self.config.domain_name)


class SeatBasedStrategy(BookingStrategy):
    """Per-seat locking strategy with interactive seat map & atomic multi-seat batch holds."""

    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        existing = self._check_idempotency(session, idempotency_key)
        if existing:
            return existing

        self._validate_resource_id(resource_id)
        qty = self._resolve_quantity(quantity, extra_data)
        max_allowed = self._effective_capacity()

        new_booking = Booking(
            domain=self.config.domain_name,
            resource_id=resource_id,
            user_id=user_id,
            status="pending",
            hold_expires_at=self._new_hold_expiry(),
            extra_data=extra_data or {},
            quantity=qty,
            idempotency_key=idempotency_key,
        )
        success = state_store.create_booking_atomic(
            session, new_booking, max_allowed, max_per_user=self.config.max_per_user
        )
        if not success:
            raise ValueError("Capacity limit reached")
        return new_booking

    def reserve_batch(
        self,
        session: Session,
        resource_ids: List[str],
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        idempotency_key: Optional[str] = None,
    ) -> List[Booking]:
        if not resource_ids:
            raise ValueError("At least one seat resource_id is required")

        for rid in resource_ids:
            self._validate_resource_id(rid)

        max_allowed = self._effective_capacity()
        if idempotency_key:
            replay = {rid: self._check_idempotency(session, f"{idempotency_key}:{rid}")
                      for rid in sorted(set(resource_ids))}
            if any(replay.values()):
                if not all(replay.values()):
                    raise ValueError("Incomplete batch replay")
                return [replay[rid] for rid in resource_ids]
        expires_at = self._new_hold_expiry()
        base_extra = dict(extra_data or {})

        bookings = [
            Booking(
                domain=self.config.domain_name,
                resource_id=rid,
                user_id=user_id,
                status="pending",
                hold_expires_at=expires_at,
                extra_data=dict(base_extra),
                quantity=1,
                idempotency_key=f"{idempotency_key}:{rid}" if idempotency_key else None,
            )
            for rid in resource_ids
        ]
        return state_store.create_batch_bookings_atomic(
            session, bookings, max_allowed, max_per_user=self.config.max_per_user
        )

    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        active = state_store.get_active_bookings(session, self.config.domain_name)
        status_by_seat: Dict[str, str] = {}
        for b in active:
            if b.status == "confirmed":
                status_by_seat[b.resource_id] = "confirmed"
            elif status_by_seat.get(b.resource_id) != "confirmed":
                status_by_seat[b.resource_id] = "locked"

        layout = self.config.seat_layout or {}
        rows = layout.get("rows", ["A", "B", "C", "D", "E", "F", "G", "H"])
        columns = int(layout.get("columns", 12))
        sections = layout.get("sections", [])
        base_price = float((self.config.pricing or {}).get("base_price", 0.0))

        row_section: Dict[str, Dict[str, Any]] = {}
        for sec in sections:
            for r in sec.get("rows", []):
                row_section[r] = sec

        all_items: List[Dict[str, Any]] = []
        for r in rows:
            sec = row_section.get(r, {})
            sec_name = sec.get("name", "Standard")
            sec_tier = sec.get("tier", "standard")
            sec_price = float(sec.get("price", base_price))
            for col in range(1, columns + 1):
                rid = f"{r}-{col}"
                seat_status = status_by_seat.get(rid, "available")
                all_items.append(
                    {
                        "resource_id": rid,
                        "row": r,
                        "number": col,
                        "section": sec_name,
                        "tier": sec_tier,
                        "price": sec_price,
                        "status": seat_status,
                        "total": 1,
                        "available": 1 if seat_status == "available" else 0,
                        "locked": 1 if seat_status == "locked" else 0,
                        "confirmed": 1 if seat_status == "confirmed" else 0,
                    }
                )

        summary = _compute_summary(all_items)
        filtered_items = all_items
        if filters.get("row"):
            filtered_items = [i for i in filtered_items if i["row"] == filters["row"]]
        if filters.get("section"):
            filtered_items = [
                i for i in filtered_items if i["section"].lower() == str(filters["section"]).lower()
            ]
        if filters.get("status"):
            filtered_items = [i for i in filtered_items if i["status"] == filters["status"]]

        return {
            "domain": self.config.domain_name,
            "booking_type": "seat_based",
            "summary": summary,
            "items": filtered_items,
            "seat_layout": layout,
        }


class CapacityBasedStrategy(BookingStrategy):
    """Zone/GA capacity strategy supporting quantity & overbooking tolerance."""

    def resource_capacity(self, resource_id: str) -> int:
        for res in self.config.resources or []:
            if res.get("id") == resource_id and res.get("capacity") is not None:
                return self._effective_capacity(int(res["capacity"]))
        return self._effective_capacity()

    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        existing = self._check_idempotency(session, idempotency_key)
        if existing:
            return existing

        self._validate_resource_id(resource_id)
        qty = self._resolve_quantity(quantity, extra_data)
        max_allowed = self.resource_capacity(resource_id)

        new_booking = Booking(
            domain=self.config.domain_name,
            resource_id=resource_id,
            user_id=user_id,
            status="pending",
            hold_expires_at=self._new_hold_expiry(),
            extra_data=extra_data or {},
            quantity=qty,
            idempotency_key=idempotency_key,
        )
        success = state_store.create_booking_atomic(
            session, new_booking, max_allowed, max_per_user=self.config.max_per_user
        )
        if not success:
            raise ValueError("Capacity limit reached")
        return new_booking

    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        active = state_store.get_active_bookings(session, self.config.domain_name)
        locked_by_rid: Dict[str, int] = {}
        confirmed_by_rid: Dict[str, int] = {}
        for b in active:
            qty = state_store._booking_qty(b)
            if b.status == "confirmed":
                confirmed_by_rid[b.resource_id] = confirmed_by_rid.get(b.resource_id, 0) + qty
            else:
                locked_by_rid[b.resource_id] = locked_by_rid.get(b.resource_id, 0) + qty

        configured = list(self.config.resources or [])
        known_ids = {r.get("id") for r in configured if r.get("id")}
        for rid in sorted(set(locked_by_rid.keys()) | set(confirmed_by_rid.keys())):
            if rid not in known_ids:
                configured.append({"id": rid, "name": rid})

        base_price = float((self.config.pricing or {}).get("base_price", 0.0))
        items: List[Dict[str, Any]] = []
        for res in configured:
            rid = res["id"]
            if filters.get("resource_id") and rid != filters["resource_id"]:
                continue
            total = self._effective_capacity(res.get("capacity"))
            locked = locked_by_rid.get(rid, 0)
            confirmed = confirmed_by_rid.get(rid, 0)
            available = max(0, total - locked - confirmed)
            items.append(
                {
                    "resource_id": rid,
                    "name": res.get("name", rid),
                    "description": res.get("description", ""),
                    "price": float(res.get("price", base_price)),
                    "total": total,
                    "available": available,
                    "locked": locked,
                    "confirmed": confirmed,
                    "status": "available" if available > 0 else "full",
                }
            )

        return {
            "domain": self.config.domain_name,
            "booking_type": "capacity_based",
            "summary": _compute_summary(items),
            "items": items,
        }


class InventoryBasedStrategy(BookingStrategy):
    """Tiered/SKU inventory allocation strategy with atomic quantity deduction."""

    def resource_capacity(self, resource_id: str) -> int:
        for item in self.config.inventory_items or []:
            if item.get("id") == resource_id and item.get("total_stock") is not None:
                return self._effective_capacity(int(item["total_stock"]))
        return self._effective_capacity()

    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        existing = self._check_idempotency(session, idempotency_key)
        if existing:
            return existing

        self._validate_resource_id(resource_id)
        qty = self._resolve_quantity(quantity, extra_data)
        max_allowed = self.resource_capacity(resource_id)

        new_booking = Booking(
            domain=self.config.domain_name,
            resource_id=resource_id,
            user_id=user_id,
            status="pending",
            hold_expires_at=self._new_hold_expiry(),
            extra_data=extra_data or {},
            quantity=qty,
            idempotency_key=idempotency_key,
        )
        success = state_store.create_booking_atomic(
            session, new_booking, max_allowed, max_per_user=self.config.max_per_user
        )
        if not success:
            raise ValueError("Capacity limit reached")
        return new_booking

    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        active = state_store.get_active_bookings(session, self.config.domain_name)
        locked_by_rid: Dict[str, int] = {}
        confirmed_by_rid: Dict[str, int] = {}
        for b in active:
            qty = state_store._booking_qty(b)
            if b.status == "confirmed":
                confirmed_by_rid[b.resource_id] = confirmed_by_rid.get(b.resource_id, 0) + qty
            else:
                locked_by_rid[b.resource_id] = locked_by_rid.get(b.resource_id, 0) + qty

        configured = list(self.config.inventory_items or [])
        known_ids = {i.get("id") for i in configured if i.get("id")}
        for rid in sorted(set(locked_by_rid.keys()) | set(confirmed_by_rid.keys())):
            if rid not in known_ids:
                configured.append({"id": rid, "name": rid})

        base_price = float((self.config.pricing or {}).get("base_price", 0.0))
        items: List[Dict[str, Any]] = []
        for inv in configured:
            rid = inv["id"]
            if filters.get("resource_id") and rid != filters["resource_id"]:
                continue
            total = self._effective_capacity(inv.get("total_stock"))
            locked = locked_by_rid.get(rid, 0)
            confirmed = confirmed_by_rid.get(rid, 0)
            available = max(0, total - locked - confirmed)
            items.append(
                {
                    "resource_id": rid,
                    "name": inv.get("name", rid),
                    "description": inv.get("description", ""),
                    "price": float(inv.get("price", base_price)),
                    "perks": inv.get("perks", []),
                    "total": total,
                    "available": available,
                    "locked": locked,
                    "confirmed": confirmed,
                    "status": "available" if available > 0 else "sold_out",
                }
            )

        return {
            "domain": self.config.domain_name,
            "booking_type": "inventory_based",
            "summary": _compute_summary(items),
            "items": items,
        }


class SlotBasedStrategy(BookingStrategy):
    """Time-slot appointment strategy supporting providers and atomic rescheduling."""

    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        existing = self._check_idempotency(session, idempotency_key)
        if existing:
            return existing

        self._validate_resource_id(resource_id)
        qty = self._resolve_quantity(quantity, extra_data)
        max_allowed = self._effective_capacity()

        new_booking = Booking(
            domain=self.config.domain_name,
            resource_id=resource_id,
            user_id=user_id,
            status="pending",
            hold_expires_at=self._new_hold_expiry(),
            extra_data=extra_data or {},
            quantity=qty,
            idempotency_key=idempotency_key,
        )
        success = state_store.create_booking_atomic(
            session, new_booking, max_allowed, max_per_user=self.config.max_per_user
        )
        if not success:
            raise ValueError("Capacity limit reached")
        return new_booking

    def reschedule(
        self,
        session: Session,
        booking_id: uuid.UUID,
        new_resource_id: str,
        provider: Optional[str] = None,
        extra_data: Optional[Dict[str, Any]] = None,
    ) -> Booking:
        self._validate_resource_id(new_resource_id)
        max_allowed = self._effective_capacity()
        return state_store.reschedule_booking_atomic(
            session=session,
            booking_id=booking_id,
            domain=self.config.domain_name,
            new_resource_id=new_resource_id,
            max_allowed=max_allowed,
            provider=provider,
            extra_data=extra_data,
        )

    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        slot_cfg = self.config.slot_config or {}
        date_str = str(filters.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        try:
            datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("Invalid date format, expected YYYY-MM-DD") from exc

        start_hour = int(slot_cfg.get("start_hour", 9))
        end_hour = int(slot_cfg.get("end_hour", 17))
        duration_mins = int(slot_cfg.get("duration_minutes", 30))
        providers = slot_cfg.get("providers", [])
        base_price = float((self.config.pricing or {}).get("base_price", 0.0))

        active = state_store.get_active_bookings(session, self.config.domain_name)
        booking_by_slot: Dict[str, Booking] = {}
        for b in active:
            existing = booking_by_slot.get(b.resource_id)
            if existing is None or b.status == "confirmed":
                booking_by_slot[b.resource_id] = b

        provider_filter = filters.get("provider")
        items: List[Dict[str, Any]] = []
        current_dt = datetime.strptime(f"{date_str} {start_hour:02d}:00", "%Y-%m-%d %H:%M")
        end_dt = datetime.strptime(f"{date_str} {end_hour:02d}:00", "%Y-%m-%d %H:%M")

        while current_dt < end_dt:
            rid = current_dt.strftime("%Y-%m-%dT%H:%M")
            booked = booking_by_slot.get(rid)
            if booked:
                slot_status = "confirmed" if booked.status == "confirmed" else "locked"
                booked_provider = (booked.extra_data or {}).get("provider")
            else:
                slot_status = "available"
                booked_provider = None

            if provider_filter and booked_provider and booked_provider != provider_filter:
                pass

            items.append(
                {
                    "resource_id": rid,
                    "date": date_str,
                    "time": current_dt.strftime("%H:%M"),
                    "duration_minutes": duration_mins,
                    "provider": booked_provider,
                    "price": base_price,
                    "status": slot_status,
                    "total": 1,
                    "available": 1 if slot_status == "available" else 0,
                    "locked": 1 if slot_status == "locked" else 0,
                    "confirmed": 1 if slot_status == "confirmed" else 0,
                }
            )
            current_dt += timedelta(minutes=duration_mins)

        return {
            "domain": self.config.domain_name,
            "booking_type": "slot_based",
            "date": date_str,
            "duration_minutes": duration_mins,
            "providers": providers,
            "summary": _compute_summary(items),
            "items": items,
        }


class ResourceBasedStrategy(BookingStrategy):
    """Date-range resource/room strategy with overlap conflict detection."""

    def reserve(
        self,
        session: Session,
        resource_id: str,
        user_id: str,
        extra_data: Optional[Dict[str, Any]] = None,
        quantity: int = 1,
        idempotency_key: Optional[str] = None,
    ) -> Booking:
        existing = self._check_idempotency(session, idempotency_key)
        if existing:
            return existing

        self._validate_resource_id(resource_id)
        qty = self._resolve_quantity(quantity, extra_data)
        max_allowed = self._effective_capacity()
        extra = dict(extra_data or {})
        start_date = extra.get("start_date")
        end_date = extra.get("end_date")

        if (start_date and not end_date) or (end_date and not start_date):
            raise ValueError("Both start_date and end_date are required")

        new_booking = Booking(
            domain=self.config.domain_name,
            resource_id=resource_id,
            user_id=user_id,
            status="pending",
            hold_expires_at=self._new_hold_expiry(),
            extra_data=extra,
            quantity=qty,
            idempotency_key=idempotency_key,
        )

        if start_date and end_date:
            success = state_store.create_resource_booking_atomic(
                session,
                new_booking,
                start_date=str(start_date),
                end_date=str(end_date),
                max_allowed=max_allowed,
                max_per_user=self.config.max_per_user,
            )
            if not success:
                raise ValueError("Resource is not available for the selected date range")
        else:
            success = state_store.create_booking_atomic(
                session, new_booking, max_allowed, max_per_user=self.config.max_per_user
            )
            if not success:
                raise ValueError("Capacity limit reached")

        return new_booking

    def get_availability(self, session: Session, **filters: Any) -> Dict[str, Any]:
        start_date = filters.get("start_date")
        end_date = filters.get("end_date")
        if (start_date and not end_date) or (end_date and not start_date):
            raise ValueError("Both start_date and end_date must be provided together")

        nights: Optional[int] = None
        if start_date and end_date:
            s_dt = state_store._parse_iso_dt(str(start_date))
            e_dt = state_store._parse_iso_dt(str(end_date))
            if e_dt <= s_dt:
                raise ValueError("end_date must be after start_date")
            nights = max(1, (e_dt - s_dt).days)

        active = state_store.get_active_bookings(session, self.config.domain_name)
        active_by_rid: Dict[str, List[Booking]] = {}
        for b in active:
            active_by_rid.setdefault(b.resource_id, []).append(b)

        configured = list(self.config.resources or [])
        known_ids = {r.get("id") for r in configured if r.get("id")}
        for rid in sorted(active_by_rid.keys()):
            if rid not in known_ids:
                configured.append({"id": rid, "name": rid})

        resource_type = filters.get("type")
        min_guests = filters.get("guests")
        base_price = float((self.config.pricing or {}).get("base_price", 0.0))

        items: List[Dict[str, Any]] = []
        for res in configured:
            if resource_type and str(res.get("type", "")).lower() != str(resource_type).lower():
                continue
            if min_guests is not None and int(res.get("guests", 1)) < int(min_guests):
                continue

            rid = res["id"]
            res_bookings = active_by_rid.get(rid, [])
            booked_ranges = [
                {
                    "start_date": (b.extra_data or {}).get("start_date"),
                    "end_date": (b.extra_data or {}).get("end_date"),
                    "status": "confirmed" if b.status == "confirmed" else "locked",
                }
                for b in res_bookings
            ]

            if start_date and end_date:
                relevant = []
                for b in res_bookings:
                    extra = b.extra_data or {}
                    b_start, b_end = extra.get("start_date"), extra.get("end_date")
                    if not b_start or not b_end or state_store.dates_overlap(
                        str(start_date), str(end_date), str(b_start), str(b_end)
                    ):
                        relevant.append(b)
            else:
                relevant = res_bookings

            if any(b.status == "confirmed" for b in relevant):
                status = "confirmed"
            elif relevant:
                status = "locked"
            else:
                status = "available"

            price_per_night = float(res.get("price_per_night", base_price))
            item_data: Dict[str, Any] = {
                "resource_id": rid,
                "name": res.get("name", rid),
                "type": res.get("type", "Standard"),
                "beds": res.get("beds", 1),
                "guests": res.get("guests", 2),
                "floor": res.get("floor", 1),
                "price_per_night": price_per_night,
                "amenities": res.get("amenities", []),
                "booked_ranges": booked_ranges,
                "status": status,
                "total": 1,
                "available": 1 if status == "available" else 0,
                "locked": 1 if status == "locked" else 0,
                "confirmed": 1 if status == "confirmed" else 0,
            }
            if nights is not None:
                item_data["nights"] = nights
                item_data["estimated_total"] = round(price_per_night * nights, 2)
            items.append(item_data)

        return {
            "domain": self.config.domain_name,
            "booking_type": "resource_based",
            "summary": _compute_summary(items),
            "items": items,
        }


_STRATEGY_MAP = {
    "seat_based": SeatBasedStrategy,
    "capacity_based": CapacityBasedStrategy,
    "slot_based": SlotBasedStrategy,
    "resource_based": ResourceBasedStrategy,
    "inventory_based": InventoryBasedStrategy,
}


def get_strategy(config: DomainConfig) -> BookingStrategy:
    """Return the BookingStrategy instance matching config.booking_type."""
    booking_type = config.booking_type or "capacity_based"
    strategy_cls = _STRATEGY_MAP.get(booking_type)
    if strategy_cls is None:
        raise ValueError(f"Unsupported booking_type: {booking_type}")
    return strategy_cls(config)
