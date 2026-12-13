import React from 'react';

const BOOKING_STATUS_STYLES = {
  confirmed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  pending: 'bg-amber-50 text-amber-700 border-amber-200',
  queued: 'bg-blue-50 text-blue-700 border-blue-200',
  processing: 'bg-blue-50 text-blue-700 border-blue-200',
  cancelled: 'bg-slate-100 text-slate-600 border-slate-200',
  expired: 'bg-rose-50 text-rose-700 border-rose-200',
  failed: 'bg-rose-50 text-rose-700 border-rose-200',
  verified: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  refunded: 'bg-slate-100 text-slate-700 border-slate-200',
};

const TYPE_LABELS = {
  seat_based: { label: 'Seat Map', cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  capacity_based: { label: 'Capacity Zone', cls: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  slot_based: { label: 'Time Slots', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  resource_based: { label: 'Resource Stay', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  inventory_based: { label: 'Ticket Tiers', cls: 'bg-slate-100 text-slate-700 border-slate-300' },
};

export function StatusBadge({ status, label }) {
  const key = (status || '').toLowerCase();
  const cls = BOOKING_STATUS_STYLES[key] || 'bg-slate-100 text-slate-700 border-slate-200';
  const dotCls =
    key === 'confirmed' || key === 'verified'
      ? 'bg-emerald-500'
      : key === 'pending'
      ? 'bg-amber-500'
      : key === 'queued' || key === 'processing'
      ? 'bg-blue-500'
      : key === 'expired' || key === 'failed'
      ? 'bg-rose-500'
      : 'bg-slate-400';

  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${cls}`}>
      <span className={`w-1.5 h-1.5 rounded-full ${dotCls}`} />
      <span>{label || (key ? key.charAt(0).toUpperCase() + key.slice(1) : 'Unknown')}</span>
    </span>
  );
}

export function BookingTypeBadge({ type }) {
  const info = TYPE_LABELS[type] || {
    label: type || 'Booking',
    cls: 'bg-slate-100 text-slate-700 border-slate-200',
  };
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium border ${info.cls}`}>
      {info.label}
    </span>
  );
}
