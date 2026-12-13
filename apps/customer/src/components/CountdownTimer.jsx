import React, { useEffect, useRef, useState } from 'react';
import { IconClock } from './Icons';

function parseIsoUtc(ts) {
  if (!ts) return null;
  if (ts instanceof Date) return ts.getTime();
  const str = String(ts);
  // Backend SQLite/Python naive UTC timestamps may omit trailing 'Z'
  const normalized = /[zZ]|[+-]\d{2}:?\d{2}$/.test(str) ? str : `${str}Z`;
  const parsed = Date.parse(normalized);
  return Number.isNaN(parsed) ? null : parsed;
}

export function CountdownTimer({ expiresAt, onExpire, compact = false }) {
  const [remainingSecs, setRemainingSecs] = useState(() => {
    const target = parseIsoUtc(expiresAt);
    if (!target) return 0;
    return Math.max(0, Math.floor((target - Date.now()) / 1000));
  });
  const expiredNotifiedRef = useRef(false);

  useEffect(() => {
    expiredNotifiedRef.current = false;
    const target = parseIsoUtc(expiresAt);
    if (!target) {
      setRemainingSecs(0);
      return;
    }

    const tick = () => {
      const secs = Math.max(0, Math.floor((target - Date.now()) / 1000));
      setRemainingSecs(secs);
      if (secs <= 0 && !expiredNotifiedRef.current) {
        expiredNotifiedRef.current = true;
        if (onExpire) onExpire();
      }
    };

    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [expiresAt, onExpire]);

  const mins = Math.floor(remainingSecs / 60);
  const secs = remainingSecs % 60;
  const formatted = `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;

  const tone =
    remainingSecs <= 0
      ? 'text-rose-700 bg-rose-50 border-rose-200'
      : remainingSecs <= 15
      ? 'text-rose-700 bg-rose-50 border-rose-200'
      : remainingSecs <= 45
      ? 'text-amber-700 bg-amber-50 border-amber-200'
      : 'text-slate-700 bg-slate-50 border-slate-200';

  if (compact) {
    return (
      <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md border text-xs font-mono font-medium tabular-nums ${tone}`}>
        <IconClock className="w-3 h-3" />
        {remainingSecs <= 0 ? 'Expired' : formatted}
      </span>
    );
  }

  return (
    <div className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium tabular-nums ${tone}`}>
      <IconClock className="w-3.5 h-3.5" />
      <span>{remainingSecs <= 0 ? 'Hold expired' : `Hold expires in ${formatted}`}</span>
    </div>
  );
}
