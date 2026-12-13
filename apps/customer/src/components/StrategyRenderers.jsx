import React, { useMemo } from 'react';
import {
  IconAlert,
  IconBuilding,
  IconCalendar,
  IconCheck,
  IconSeat,
  IconTicket,
  IconUsers,
} from './Icons';

function getItemStatus(item) {
  if (item.status) return String(item.status).toLowerCase();
  if (typeof item.available === 'number') {
    if (item.available <= 0) return item.locked > 0 ? 'locked' : 'confirmed';
    return 'available';
  }
  if (item.is_available === false) return 'confirmed';
  return 'available';
}

function getPrice(item, domainConfig) {
  if (typeof item?.price === 'number') return item.price;
  if (typeof item?.price_per_night === 'number') return item.price_per_night;
  if (typeof item?.unit_price === 'number') return item.unit_price;
  const tier = item?.category || item?.tier;
  if (tier && domainConfig?.pricing?.tiers?.[tier] !== undefined) {
    return Number(domainConfig.pricing.tiers[tier]);
  }
  if (domainConfig?.pricing?.base_price !== undefined) {
    return Number(domainConfig.pricing.base_price);
  }
  return 0;
}

export function SeatBasedRenderer({
  domainConfig,
  availability,
  selection,
  onSelect,
}) {
  const items = availability?.items || [];
  const currency = domainConfig?.pricing?.currency || 'USD';
  const selectedIds = useMemo(
    () => new Set((selection?.resourceIds || []).map(String)),
    [selection]
  );

  const groupedRows = useMemo(() => {
    const map = new Map();
    for (const item of items) {
      const id = String(item.resource_id || item.id);
      const row = item.row || (id.includes('-') ? id.split('-')[0] : id.charAt(0) || 'A');
      if (!map.has(row)) map.set(row, []);
      map.get(row).push(item);
    }
    const sorted = Array.from(map.entries()).sort((a, b) => a[0].localeCompare(b[0]));
    sorted.forEach(([, seats]) => {
      seats.sort((a, b) => {
        const na = parseInt(String(a.resource_id || a.id).split('-')[1] || a.col || 0, 10);
        const nb = parseInt(String(b.resource_id || b.id).split('-')[1] || b.col || 0, 10);
        return na - nb;
      });
    });
    return sorted;
  }, [items]);

  const categories = useMemo(() => {
    const seen = new Map();
    for (const item of items) {
      const cat = item.section || item.category || item.tier || 'Standard';
      if (!seen.has(cat)) {
        seen.set(cat, getPrice(item, domainConfig));
      }
    }
    return Array.from(seen.entries());
  }, [items, domainConfig]);

  const toggleSeat = (item) => {
    const status = getItemStatus(item);
    if (status !== 'available') return;
    const id = String(item.resource_id || item.id);
    const current = selection?.items || [];
    const exists = current.some((s) => String(s.resource_id || s.id) === id);
    const maxPerUser = domainConfig?.max_per_user || 10;

    let nextItems;
    if (exists) {
      nextItems = current.filter((s) => String(s.resource_id || s.id) !== id);
    } else {
      if (current.length >= maxPerUser) return;
      nextItems = [...current, item];
    }

    onSelect({
      resourceIds: nextItems.map((s) => String(s.resource_id || s.id)),
      items: nextItems,
      quantity: nextItems.length,
      totalPrice: nextItems.reduce((sum, s) => sum + getPrice(s, domainConfig), 0),
    });
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-slate-200">
        <div className="flex flex-wrap items-center gap-4 text-xs text-slate-600">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded border border-slate-300 bg-white inline-block" />
            Available
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded bg-[#2563EB] inline-block" />
            Selected
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded bg-amber-100 border border-amber-300 inline-block" />
            Hold (Locked)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3.5 h-3.5 rounded bg-slate-200 border border-slate-300 inline-block" />
            Booked
          </span>
        </div>

        {categories.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            {categories.map(([cat, price]) => (
              <span
                key={cat}
                className="px-2.5 py-1 rounded-md bg-slate-50 border border-slate-200 text-xs text-slate-700 tabular-nums"
              >
                {cat}: {price > 0 ? `${currency} ${price.toFixed(2)}` : 'Included'}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Stage / Screen indicator */}
      <div className="max-w-2xl mx-auto">
        <div className="h-2 rounded-full bg-slate-200 mb-1.5" />
        <p className="text-center text-[11px] font-medium uppercase tracking-widest text-slate-400">
          Stage / Front View
        </p>
      </div>

      {groupedRows.length === 0 ? (
        <div className="py-12 text-center text-sm text-slate-500">
          No seats configured for this venue yet.
        </div>
      ) : (
        <div className="overflow-x-auto pb-2">
          <div className="min-w-[540px] space-y-2.5 max-w-3xl mx-auto">
            {groupedRows.map(([rowLabel, seats]) => (
              <div key={rowLabel} className="flex items-center gap-3">
                <span className="w-6 text-xs font-mono font-semibold text-slate-500 text-right shrink-0">
                  {rowLabel}
                </span>
                <div className="flex-1 flex items-center justify-center gap-1.5 flex-wrap">
                  {seats.map((seat) => {
                    const id = String(seat.resource_id || seat.id);
                    const status = getItemStatus(seat);
                    const isSelected = selectedIds.has(id);
                    const price = getPrice(seat, domainConfig);
                    const labelNum = id.includes('-') ? id.split('-')[1] : id;

                    let btnCls =
                      'bg-white border-slate-300 text-slate-700 hover:border-[#2563EB] hover:text-[#2563EB]';
                    if (isSelected) {
                      btnCls = 'bg-[#2563EB] border-[#2563EB] text-white shadow-sm';
                    } else if (status === 'locked' || status === 'pending') {
                      btnCls = 'bg-amber-50 border-amber-300 text-amber-700 cursor-not-allowed';
                    } else if (status !== 'available') {
                      btnCls = 'bg-slate-100 border-slate-200 text-slate-400 cursor-not-allowed';
                    }

                    return (
                      <button
                        key={id}
                        type="button"
                        disabled={status !== 'available'}
                        onClick={() => toggleSeat(seat)}
                        title={`${id} · ${seat.section || seat.category || 'Standard'}${price > 0 ? ` · ${currency} ${price}` : ''} (${status})`}
                        className={`w-10 h-9 rounded-md border text-xs font-mono font-medium tabular-nums transition-colors flex flex-col items-center justify-center ${btnCls}`}
                      >
                        <span>{labelNum}</span>
                      </button>
                    );
                  })}
                </div>
                <span className="w-6 text-xs font-mono font-semibold text-slate-400 shrink-0">
                  {rowLabel}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="pt-3 border-t border-slate-100 flex items-center justify-between text-xs text-slate-500">
        <span className="inline-flex items-center gap-1.5">
          <IconSeat className="w-3.5 h-3.5" />
          Click multiple available seats to reserve them in one atomic batch.
        </span>
        {domainConfig?.max_per_user && (
          <span className="tabular-nums">Max {domainConfig.max_per_user} seats per customer</span>
        )}
      </div>
    </div>
  );
}

export function CapacityBasedRenderer({
  domainConfig,
  availability,
  selection,
  onSelect,
}) {
  const items = availability?.items || [];
  const currency = domainConfig?.pricing?.currency || 'USD';
  const maxPerUser = domainConfig?.max_per_user || 10;
  const selectedId = selection?.resourceIds?.[0] || '';
  const quantity = selection?.quantity || 1;

  const selectZone = (item, nextQty = 1) => {
    const availableCount = Number(item.available ?? item.remaining ?? 0);
    const clampedQty = Math.max(1, Math.min(nextQty, maxPerUser, Math.max(1, availableCount)));
    const price = getPrice(item, domainConfig);
    onSelect({
      resourceIds: [String(item.resource_id || item.id)],
      items: [item],
      quantity: clampedQty,
      totalPrice: price * clampedQty,
    });
  };

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {items.map((zone) => {
          const id = String(zone.resource_id || zone.id);
          const total = Number(zone.total ?? zone.capacity ?? domainConfig?.max_capacity ?? 50);
          const available = Math.max(0, Number(zone.available ?? zone.remaining ?? 0));
          const used = Math.max(0, total - available);
          const pct = total > 0 ? Math.min(100, Math.round((used / total) * 100)) : 0;
          const isSelected = selectedId === id;
          const price = getPrice(zone, domainConfig);
          const soldOut = available <= 0;

          return (
            <button
              key={id}
              type="button"
              disabled={soldOut}
              onClick={() => selectZone(zone, isSelected ? quantity : 1)}
              className={`text-left p-4 rounded-xl border transition-colors ${
                isSelected
                  ? 'border-[#2563EB] bg-blue-50/40 ring-1 ring-[#2563EB]'
                  : soldOut
                  ? 'border-slate-200 bg-slate-50 opacity-60 cursor-not-allowed'
                  : 'border-slate-200 bg-white hover:border-slate-300'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h4 className="text-sm font-semibold text-[#0F172A]">
                    {zone.name || zone.label || id}
                  </h4>
                  <p className="text-xs font-mono text-slate-500 mt-0.5">{id}</p>
                </div>
                <span className="text-sm font-semibold text-[#0F172A] tabular-nums">
                  {price > 0 ? `${currency} ${price.toFixed(2)}` : 'Free'}
                </span>
              </div>

              <div className="mt-4 space-y-1.5">
                <div className="flex items-center justify-between text-xs tabular-nums">
                  <span className="text-slate-600">
                    {available} of {total} spots left
                  </span>
                  <span className="font-mono text-slate-500">{pct}% full</span>
                </div>
                <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all ${
                      pct >= 90 ? 'bg-rose-500' : pct >= 70 ? 'bg-amber-500' : 'bg-[#2563EB]'
                    }`}
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            </button>
          );
        })}
      </div>

      {selectedId && (
        <div className="p-4 rounded-xl border border-slate-200 bg-[#F8FAFC] flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-white border border-slate-200 flex items-center justify-center text-slate-600">
              <IconUsers className="w-4 h-4" />
            </div>
            <div>
              <p className="text-sm font-medium text-[#0F172A]">Guest Quantity</p>
              <p className="text-xs text-slate-500 tabular-nums">
                Limit {maxPerUser} passes per customer
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                const zone = items.find((z) => String(z.resource_id || z.id) === selectedId);
                if (zone && quantity > 1) selectZone(zone, quantity - 1);
              }}
              disabled={quantity <= 1}
              className="w-8 h-8 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-40 font-medium"
            >
              −
            </button>
            <span className="w-10 text-center font-mono text-sm font-semibold tabular-nums">
              {quantity}
            </span>
            <button
              type="button"
              onClick={() => {
                const zone = items.find((z) => String(z.resource_id || z.id) === selectedId);
                const avail = Number(zone?.available ?? 0);
                if (zone && quantity < Math.min(maxPerUser, avail)) {
                  selectZone(zone, quantity + 1);
                }
              }}
              disabled={
                quantity >=
                Math.min(
                  maxPerUser,
                  Number(
                    items.find((z) => String(z.resource_id || z.id) === selectedId)?.available ?? 0
                  )
                )
              }
              className="w-8 h-8 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-40 font-medium"
            >
              +
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function SlotBasedRenderer({
  domainConfig,
  availability,
  filters,
  onFilterChange,
  selection,
  onSelect,
}) {
  const items = availability?.items || [];
  const currency = domainConfig?.pricing?.currency || 'USD';
  const durationMins =
    availability?.duration_minutes ||
    domainConfig?.slot_config?.duration_minutes ||
    domainConfig?.slot_config?.slot_duration_mins ||
    30;

  const providers = useMemo(() => {
    const raw =
      availability?.providers ||
      domainConfig?.slot_config?.providers ||
      [];
    const seen = new Map();
    for (const p of raw) {
      if (typeof p === 'string') {
        seen.set(p, { id: p, name: p, specialty: '' });
      } else if (p && typeof p === 'object') {
        const key = p.name || p.id;
        if (key) seen.set(key, { id: p.id || key, name: p.name || key, specialty: p.specialty || '' });
      }
    }
    for (const item of items) {
      if (item.provider && !seen.has(item.provider)) {
        seen.set(item.provider, { id: item.provider, name: item.provider, specialty: '' });
      }
    }
    return Array.from(seen.values());
  }, [availability, domainConfig, items]);

  const selectedId = selection?.resourceIds?.[0] || '';
  const selectedProvider = filters.provider || '';
  const activeDate = filters.date || availability?.date || new Date().toISOString().slice(0, 10);

  const visibleSlots = useMemo(() => {
    return items.filter((item) => {
      if (selectedProvider && item.provider && item.provider !== selectedProvider) {
        return false;
      }
      if (activeDate && item.date && item.date !== activeDate) {
        return false;
      }
      return true;
    });
  }, [items, selectedProvider, activeDate]);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 p-4 rounded-xl bg-[#F8FAFC] border border-slate-200">
        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1.5">Select Date</label>
          <div className="relative">
            <input
              type="date"
              value={activeDate}
              onChange={(e) => onFilterChange({ ...filters, date: e.target.value })}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm font-mono tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
            />
          </div>
        </div>

        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1.5">
            Provider / Specialist
          </label>
          <select
            value={selectedProvider}
            onChange={(e) => onFilterChange({ ...filters, provider: e.target.value })}
            className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
          >
            <option value="">Any available specialist</option>
            {providers.map((p) => (
              <option key={p.id} value={p.name}>
                {p.name}{p.specialty ? ` — ${p.specialty}` : ''}
              </option>
            ))}
          </select>
        </div>
      </div>

      <div className="flex items-center justify-between text-xs text-slate-500">
        <span className="inline-flex items-center gap-1.5">
          <IconCalendar className="w-3.5 h-3.5" />
          Slot duration: <strong className="text-slate-700 tabular-nums">{durationMins} min</strong>
        </span>
        <span className="tabular-nums">{visibleSlots.length} time slots shown</span>
      </div>

      {visibleSlots.length === 0 ? (
        <div className="p-8 rounded-xl border border-dashed border-slate-300 text-center text-sm text-slate-500">
          No time slots match this date/provider filter. Try choosing another date.
        </div>
      ) : (
        <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-3">
          {visibleSlots.map((slot) => {
            const id = String(slot.resource_id || slot.id);
            const status = getItemStatus(slot);
            const isAvailable = status === 'available';
            const isSelected = selectedId === id;
            const price = getPrice(slot, domainConfig);
            const timeLabel =
              slot.time ||
              (id.includes('T') ? id.split('T')[1].slice(0, 5) : id);

            return (
              <button
                key={id}
                type="button"
                disabled={!isAvailable}
                onClick={() =>
                  onSelect({
                    resourceIds: [id],
                    items: [slot],
                    quantity: 1,
                    provider: selectedProvider || slot.provider || providers[0]?.name || undefined,
                    totalPrice: price,
                  })
                }
                className={`p-3 rounded-xl border text-left transition-colors ${
                  isSelected
                    ? 'border-[#2563EB] bg-blue-50/50 ring-1 ring-[#2563EB]'
                    : !isAvailable
                    ? 'border-slate-200 bg-slate-50 text-slate-400 cursor-not-allowed'
                    : 'border-slate-200 bg-white hover:border-slate-300'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="font-mono text-sm font-semibold tabular-nums text-[#0F172A]">
                    {timeLabel}
                  </span>
                  {isSelected && <IconCheck className="w-4 h-4 text-[#2563EB]" />}
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px]">
                  <span className="text-slate-500 truncate">
                    {slot.provider || `${slot.duration_minutes || durationMins}m`}
                  </span>
                  <span className="font-medium tabular-nums text-slate-700">
                    {!isAvailable
                      ? status === 'locked'
                        ? 'Hold'
                        : 'Booked'
                      : price > 0
                      ? `${currency} ${price}`
                      : 'Open'}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function ResourceBasedRenderer({
  domainConfig,
  availability,
  filters,
  onFilterChange,
  selection,
  onSelect,
}) {
  const items = availability?.items || [];
  const currency = domainConfig?.pricing?.currency || 'USD';
  const today = new Date().toISOString().slice(0, 10);
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);

  const startDate = filters.start_date || today;
  const endDate = filters.end_date || tomorrow;

  const nights = useMemo(() => {
    const s = Date.parse(startDate);
    const e = Date.parse(endDate);
    if (Number.isNaN(s) || Number.isNaN(e) || e <= s) return 0;
    return Math.round((e - s) / 86400000);
  }, [startDate, endDate]);

  const invalidRange = nights <= 0;
  const selectedId = selection?.resourceIds?.[0] || '';

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 p-4 rounded-xl bg-[#F8FAFC] border border-slate-200 items-end">
        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1.5">Check-in / Start</label>
          <input
            type="date"
            value={startDate}
            onChange={(e) => {
              const nextStart = e.target.value;
              onFilterChange({ ...filters, start_date: nextStart, end_date: endDate });
            }}
            className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm font-mono tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-700 mb-1.5">Check-out / End</label>
          <input
            type="date"
            value={endDate}
            onChange={(e) => {
              const nextEnd = e.target.value;
              onFilterChange({ ...filters, start_date: startDate, end_date: nextEnd });
            }}
            className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm font-mono tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
          />
        </div>
        <div className="px-3 py-2 rounded-lg bg-white border border-slate-200 flex items-center justify-between text-sm">
          <span className="text-slate-500">Duration</span>
          <span className={`font-mono font-semibold tabular-nums ${invalidRange ? 'text-rose-600' : 'text-[#0F172A]'}`}>
            {invalidRange ? 'Invalid range' : `${nights} ${nights === 1 ? 'night' : 'nights'}`}
          </span>
        </div>
      </div>

      {invalidRange && (
        <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
          <IconAlert className="w-4 h-4 shrink-0" />
          <span>End date must be after start date to check date-range availability.</span>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {items.map((res) => {
          const id = String(res.resource_id || res.id);
          const status = getItemStatus(res);
          const hasConflict = Boolean(res.conflict) || status !== 'available';
          const nightlyRate = getPrice(res, domainConfig);
          const totalStayPrice = res.estimated_total ?? nightlyRate * Math.max(1, nights);
          const isSelected = selectedId === id;
          const amenities = Array.isArray(res.amenities) ? res.amenities : [];
          const bookedRanges = Array.isArray(res.booked_ranges) ? res.booked_ranges : [];

          return (
            <button
              key={id}
              type="button"
              disabled={hasConflict || invalidRange}
              onClick={() =>
                onSelect({
                  resourceIds: [id],
                  items: [res],
                  quantity: 1,
                  startDate,
                  endDate,
                  totalPrice: totalStayPrice,
                })
              }
              className={`text-left p-5 rounded-xl border transition-colors ${
                isSelected
                  ? 'border-[#2563EB] bg-blue-50/40 ring-1 ring-[#2563EB]'
                  : hasConflict || invalidRange
                  ? 'border-slate-200 bg-slate-50 opacity-65 cursor-not-allowed'
                  : 'border-slate-200 bg-white hover:border-slate-300'
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <div className="w-9 h-9 rounded-lg bg-slate-100 text-slate-600 flex items-center justify-center shrink-0">
                    <IconBuilding className="w-4 h-4" />
                  </div>
                  <div>
                    <h4 className="text-sm font-semibold text-[#0F172A]">
                      {res.name || res.label || id}
                    </h4>
                    <p className="text-xs font-mono text-slate-500">
                      {id} {res.type ? `· ${res.type}` : ''}
                    </p>
                  </div>
                </div>
                <span
                  className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                    hasConflict
                      ? 'bg-rose-50 text-rose-700 border-rose-200'
                      : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  }`}
                >
                  {hasConflict ? (status === 'locked' ? 'Held' : 'Date Conflict') : 'Available'}
                </span>
              </div>

              <div className="mt-3 flex flex-wrap gap-2 text-[11px] text-slate-600">
                {res.beds !== undefined && (
                  <span className="px-2 py-0.5 rounded bg-slate-100 tabular-nums">
                    {res.beds} {res.beds === 1 ? 'Bed' : 'Beds'}
                  </span>
                )}
                {res.guests !== undefined && (
                  <span className="px-2 py-0.5 rounded bg-slate-100 tabular-nums">
                    Up to {res.guests} guests
                  </span>
                )}
                {res.floor !== undefined && (
                  <span className="px-2 py-0.5 rounded bg-slate-100 tabular-nums">
                    Floor {res.floor}
                  </span>
                )}
              </div>

              {amenities.length > 0 && (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {amenities.map((a) => (
                    <span
                      key={a}
                      className="px-2 py-0.5 rounded border border-slate-200 bg-white text-slate-600 text-[11px]"
                    >
                      {a}
                    </span>
                  ))}
                </div>
              )}

              {bookedRanges.length > 0 && hasConflict && (
                <p className="mt-2.5 text-[11px] font-mono text-rose-600">
                  Existing booking: {bookedRanges.map((r) => `${r.start_date}→${r.end_date}`).join(', ')}
                </p>
              )}

              <div className="mt-4 pt-3 border-t border-slate-100 flex items-baseline justify-between">
                <span className="text-xs text-slate-500 tabular-nums">
                  {currency} {nightlyRate.toFixed(2)} / night
                </span>
                <span className="text-sm font-semibold text-[#0F172A] tabular-nums">
                  {nights > 0 ? `${currency} ${totalStayPrice.toFixed(2)} total` : '—'}
                </span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function InventoryBasedRenderer({
  domainConfig,
  availability,
  selection,
  onSelect,
}) {
  const items = availability?.items || [];
  const currency = domainConfig?.pricing?.currency || 'USD';
  const maxPerUser = domainConfig?.max_per_user || 6;
  const selectedId = selection?.resourceIds?.[0] || '';
  const quantity = selection?.quantity || 1;

  const selectSku = (sku, nextQty = 1) => {
    const available = Number(sku.available ?? sku.stock ?? 0);
    const clamped = Math.max(1, Math.min(nextQty, maxPerUser, Math.max(1, available)));
    const price = getPrice(sku, domainConfig);
    onSelect({
      resourceIds: [String(sku.resource_id || sku.id)],
      items: [sku],
      quantity: clamped,
      totalPrice: price * clamped,
    });
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3">
        {items.map((sku) => {
          const id = String(sku.resource_id || sku.id);
          const total = Number(sku.total ?? sku.stock_total ?? domainConfig?.max_capacity ?? 100);
          const available = Math.max(0, Number(sku.available ?? sku.stock ?? 0));
          const soldOut = available <= 0;
          const isSelected = selectedId === id;
          const price = getPrice(sku, domainConfig);

          return (
            <div
              key={id}
              onClick={() => !soldOut && selectSku(sku, isSelected ? quantity : 1)}
              className={`p-4 rounded-xl border transition-colors ${
                soldOut
                  ? 'border-slate-200 bg-slate-50 opacity-60 cursor-not-allowed'
                  : isSelected
                  ? 'border-[#2563EB] bg-blue-50/40 ring-1 ring-[#2563EB] cursor-pointer'
                  : 'border-slate-200 bg-white hover:border-slate-300 cursor-pointer'
              }`}
            >
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="flex items-start gap-3">
                  <div className="w-9 h-9 rounded-lg bg-slate-100 text-slate-600 flex items-center justify-center shrink-0">
                    <IconTicket className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="flex items-center gap-2">
                      <h4 className="text-sm font-semibold text-[#0F172A]">
                        {sku.name || sku.label || id}
                      </h4>
                      <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                        {id}
                      </span>
                    </div>
                    <p className="text-xs text-slate-500 mt-0.5">
                      {sku.description || `${available} of ${total} units in live inventory`}
                    </p>
                    {Array.isArray(sku.perks) && sku.perks.length > 0 && (
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {sku.perks.map((perk) => (
                          <span
                            key={perk}
                            className="px-2 py-0.5 rounded bg-slate-100 text-slate-600 text-[11px]"
                          >
                            {perk}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>

                <div className="flex items-center gap-5">
                  <div className="text-right">
                    <p className="text-sm font-semibold text-[#0F172A] tabular-nums">
                      {price > 0 ? `${currency} ${price.toFixed(2)}` : 'Free'}
                    </p>
                    <p
                      className={`text-xs font-medium tabular-nums ${
                        soldOut
                          ? 'text-rose-600'
                          : available <= 15
                          ? 'text-amber-600'
                          : 'text-emerald-600'
                      }`}
                    >
                      {soldOut ? 'Sold out' : `${available} left`}
                    </p>
                  </div>

                  {isSelected && !soldOut && (
                    <div
                      className="flex items-center gap-1.5"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        disabled={quantity <= 1}
                        onClick={() => selectSku(sku, quantity - 1)}
                        className="w-8 h-8 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-40 font-medium"
                      >
                        −
                      </button>
                      <span className="w-8 text-center font-mono text-sm font-semibold tabular-nums">
                        {quantity}
                      </span>
                      <button
                        type="button"
                        disabled={quantity >= Math.min(maxPerUser, available)}
                        onClick={() => selectSku(sku, quantity + 1)}
                        className="w-8 h-8 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 disabled:opacity-40 font-medium"
                      >
                        +
                      </button>
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
