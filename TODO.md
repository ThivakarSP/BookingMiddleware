# Fix Plan: Booking Expiry & Commit/Cancel Workflow

## Root Causes Identified
1. **Timezone-naive datetime on SQLite read** - SQLite doesn't preserve timezone info. DateTime(timezone=True) may return naive datetime, causing JS frontend to misinterpret UTC as local time → instant expiry.
2. **Double-fetch of booking in commit route** - Creates race condition with stale data.
3. **Queue bookings have no hold_expires_at** in frontend poll handler.
4. **No server-side booking status refresh** - Frontend relies purely on client countdown.

## Steps

### [x] Step 1: Fix `src/engine/booking_engine.py`
- Add `_ensure_tz()` helper to normalize timezone on `hold_expires_at`
- Fix `commit()` to accept optional pre-fetched booking (avoid double-fetch)

### [x] Step 2: Fix `src/gateway/api.py`
- Refactor commit route to pass pre-fetched booking to engine.commit()
- Add `GET /bookings/{id}` endpoint for status checking
- Ensure response always has timezone-aware datetime in ISO format

### [x] Step 3: Fix `src/data/models.py`
- Add `@validates('hold_expires_at')` to always ensure timezone-aware on read

### [x] Step 4: Fix `apps/seat-booking-vendor/index.html`
- Fix `pollQueue()` to fetch booking status from `GET /bookings/{id}`
- Use server-side hold_expires_at for countdown
- Add periodic status refresh for all bookings

### [x] Step 5: Fix `apps/capacity-booking-vendor/index.html`
- Same frontend fixes as seat-booking vendor

### [x] Step 6: Fix `apps/admin-dashboard/index.html`
- Proper timezone display for hold_expires_at

### [x] Step 7: Apply Alembic migration for timezone column if needed
- Ensure migration handles timezone properly

