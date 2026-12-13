export function StatCard({ label, value, sublabel, tone = 'default' }) {
  const valueTone = {
    default: 'text-[#0F172A]',
    emerald: 'text-emerald-700',
    amber: 'text-amber-700',
    rose: 'text-rose-700',
    blue: 'text-blue-700',
  }[tone] || 'text-[#0F172A]';

  return (
    <div className="bg-white border border-[#E2E8F0] rounded-lg px-4 py-3.5">
      <div className="text-[11px] font-medium uppercase tracking-wider text-slate-500">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tracking-tight tabular-nums ${valueTone}`}>
        {value}
      </div>
      {sublabel && <div className="mt-1 text-xs text-slate-500 tabular-nums truncate">{sublabel}</div>}
    </div>
  );
}
