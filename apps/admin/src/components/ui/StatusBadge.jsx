const VARIANT_STYLES = {
  confirmed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  healthy: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  ok: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  up: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  pass: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  verified: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  completed: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  acknowledged: 'bg-emerald-50 text-emerald-700 border-emerald-200',

  pending: 'bg-amber-50 text-amber-700 border-amber-200',
  locked: 'bg-amber-50 text-amber-700 border-amber-200',
  queued: 'bg-amber-50 text-amber-700 border-amber-200',
  waiting: 'bg-amber-50 text-amber-700 border-amber-200',
  processing: 'bg-blue-50 text-blue-700 border-blue-200',
  flag: 'bg-amber-50 text-amber-700 border-amber-200',
  flagged: 'bg-amber-50 text-amber-700 border-amber-200',
  medium: 'bg-amber-50 text-amber-700 border-amber-200',
  degraded: 'bg-amber-50 text-amber-700 border-amber-200',
  overbooking_allowed: 'bg-amber-50 text-amber-700 border-amber-200',

  cancelled: 'bg-rose-50 text-rose-700 border-rose-200',
  failed: 'bg-rose-50 text-rose-700 border-rose-200',
  block: 'bg-rose-50 text-rose-700 border-rose-200',
  blocked: 'bg-rose-50 text-rose-700 border-rose-200',
  high: 'bg-rose-50 text-rose-700 border-rose-200',
  critical: 'bg-rose-50 text-rose-700 border-rose-200',
  down: 'bg-rose-50 text-rose-700 border-rose-200',
  unhealthy: 'bg-rose-50 text-rose-700 border-rose-200',
  inactive: 'bg-rose-50 text-rose-700 border-rose-200',
  refunded: 'bg-slate-100 text-slate-700 border-slate-200',

  expired: 'bg-slate-100 text-slate-600 border-slate-200',
  static: 'bg-slate-100 text-slate-700 border-slate-200',
  customer: 'bg-slate-100 text-slate-700 border-slate-200',

  adaptive: 'bg-blue-50 text-blue-700 border-blue-200',
  admin: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  strict: 'bg-blue-50 text-blue-700 border-blue-200',
  seat_based: 'bg-blue-50 text-blue-700 border-blue-200',
  capacity_based: 'bg-indigo-50 text-indigo-700 border-indigo-200',
  slot_based: 'bg-cyan-50 text-cyan-700 border-cyan-200',
  resource_based: 'bg-violet-50 text-violet-700 border-violet-200',
  inventory_based: 'bg-teal-50 text-teal-700 border-teal-200',
  low: 'bg-blue-50 text-blue-700 border-blue-200',
};

export function StatusBadge({ status, label, className = '' }) {
  const key = String(status || '').toLowerCase();
  const style = VARIANT_STYLES[key] || 'bg-slate-100 text-slate-700 border-slate-200';
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium border whitespace-nowrap ${style} ${className}`}
    >
      {label ?? (status || '—')}
    </span>
  );
}
