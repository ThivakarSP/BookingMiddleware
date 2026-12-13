export function fmtDateTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleTimeString(undefined, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

export function fmtRelative(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  const diffSec = Math.round((d.getTime() - Date.now()) / 1000);
  const abs = Math.abs(diffSec);
  if (abs < 60) return diffSec >= 0 ? `in ${abs}s` : `${abs}s ago`;
  const mins = Math.round(abs / 60);
  if (mins < 60) return diffSec >= 0 ? `in ${mins}m` : `${mins}m ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 48) return diffSec >= 0 ? `in ${hrs}h` : `${hrs}h ago`;
  const days = Math.round(hrs / 24);
  return diffSec >= 0 ? `in ${days}d` : `${days}d ago`;
}

export function fmtNumber(val, fallback = '0') {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return fallback;
  return Number(val).toLocaleString();
}

export function fmtPercent(val, digits = 1) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '0%';
  return `${Number(val).toFixed(digits)}%`;
}

export function fmtCurrency(val, currency = 'USD') {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency: currency || 'USD',
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(Number(val));
  } catch {
    return `${currency || '$'} ${Number(val).toFixed(2)}`;
  }
}

export function shortId(id, len = 8) {
  if (!id) return '—';
  const s = String(id);
  return s.length > len ? `${s.slice(0, len)}…` : s;
}

export function safeArray(val) {
  return Array.isArray(val) ? val : [];
}
