import { useState } from 'react';

/**
 * Pure SVG time-series chart driven strictly by real API data points.
 * series: [{ key, label, color }]
 * data: [{ label, ...numericValues }]
 */
export function SvgTimeSeriesChart({ data = [], series = [], height = 220, emptyText = 'No time-series data recorded yet' }) {
  const [hoverIdx, setHoverIdx] = useState(null);

  if (!Array.isArray(data) || data.length === 0 || series.length === 0) {
    return (
      <div className="flex items-center justify-center text-xs text-slate-400 border border-dashed border-slate-200 rounded-md bg-slate-50/40" style={{ height }}>
        {emptyText}
      </div>
    );
  }

  const width = 680;
  const padL = 44;
  const padR = 16;
  const padT = 16;
  const padB = 28;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  let maxVal = 0;
  data.forEach((pt) => {
    series.forEach((s) => {
      const v = Number(pt[s.key] || 0);
      if (v > maxVal) maxVal = v;
    });
  });
  const yMax = maxVal <= 0 ? 5 : Math.ceil(maxVal * 1.15);
  const ticks = 4;

  const xPos = (i) => {
    if (data.length === 1) return padL + plotW / 2;
    return padL + (i / (data.length - 1)) * plotW;
  };
  const yPos = (v) => padT + plotH - (Math.max(0, Number(v || 0)) / yMax) * plotH;

  const labelStep = Math.max(1, Math.ceil(data.length / 6));

  return (
    <div className="w-full">
      <div className="flex flex-wrap items-center justify-end gap-4 mb-2 text-xs">
        {series.map((s) => (
          <div key={s.key} className="flex items-center gap-1.5 text-slate-600">
            <span className="inline-block w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: s.color }} />
            <span>{s.label}</span>
          </div>
        ))}
      </div>

      <div className="relative w-full">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-auto overflow-visible">
          {Array.from({ length: ticks + 1 }).map((_, idx) => {
            const val = Math.round((yMax / ticks) * idx);
            const y = yPos(val);
            return (
              <g key={idx}>
                <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="#E2E8F0" strokeWidth="1" />
                <text
                  x={padL - 8}
                  y={y + 3}
                  textAnchor="end"
                  className="fill-slate-400 text-[10px] tabular-nums"
                >
                  {val}
                </text>
              </g>
            );
          })}

          {data.map((pt, i) => {
            if (i % labelStep !== 0 && i !== data.length - 1) return null;
            return (
              <text
                key={i}
                x={xPos(i)}
                y={height - 6}
                textAnchor="middle"
                className="fill-slate-400 text-[10px] tabular-nums"
              >
                {pt.label}
              </text>
            );
          })}

          {series.map((s) => {
            const pts = data.map((pt, i) => `${xPos(i)},${yPos(pt[s.key])}`).join(' ');
            return (
              <g key={s.key}>
                <polyline
                  fill="none"
                  stroke={s.color}
                  strokeWidth="2"
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  points={pts}
                />
                {data.map((pt, i) => (
                  <circle
                    key={i}
                    cx={xPos(i)}
                    cy={yPos(pt[s.key])}
                    r={hoverIdx === i ? 4 : 2.5}
                    fill={s.color}
                  />
                ))}
              </g>
            );
          })}

          {hoverIdx !== null && data[hoverIdx] && (
            <line
              x1={xPos(hoverIdx)}
              y1={padT}
              x2={xPos(hoverIdx)}
              y2={padT + plotH}
              stroke="#94A3B8"
              strokeWidth="1"
              strokeDasharray="3 3"
            />
          )}

          {data.map((_, i) => {
            const bandW = data.length === 1 ? plotW : plotW / (data.length - 1);
            return (
              <rect
                key={i}
                x={Math.max(padL, xPos(i) - bandW / 2)}
                y={padT}
                width={bandW}
                height={plotH}
                fill="transparent"
                onMouseEnter={() => setHoverIdx(i)}
                onMouseLeave={() => setHoverIdx(null)}
              />
            );
          })}
        </svg>

        {hoverIdx !== null && data[hoverIdx] && (
          <div className="mt-2 flex flex-wrap items-center gap-4 px-3 py-1.5 bg-slate-50 border border-[#E2E8F0] rounded text-xs text-slate-700 tabular-nums">
            <span className="font-semibold text-slate-900">{data[hoverIdx].label}</span>
            {series.map((s) => (
              <span key={s.key} className="inline-flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full" style={{ backgroundColor: s.color }} />
                <span>{s.label}:</span>
                <span className="font-semibold">{Number(data[hoverIdx][s.key] || 0).toLocaleString()}</span>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Pure SVG horizontal bar chart driven strictly by real API data.
 * items: [{ label, value, secondaryValue?, color? }]
 */
export function SvgBarList({ items = [], unit = '', emptyText = 'No metrics available' }) {
  if (!Array.isArray(items) || items.length === 0) {
    return (
      <div className="py-8 text-center text-xs text-slate-400 border border-dashed border-slate-200 rounded-md bg-slate-50/40">
        {emptyText}
      </div>
    );
  }

  const maxVal = Math.max(...items.map((it) => Number(it.value || 0)), 1);

  return (
    <div className="space-y-3">
      {items.map((item, idx) => {
        const val = Number(item.value || 0);
        const pct = Math.min(100, Math.round((val / maxVal) * 100));
        return (
          <div key={item.key || item.label || idx} className="space-y-1">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-medium text-slate-700 truncate">{item.label}</span>
              <span className="font-semibold text-slate-900 tabular-nums shrink-0">
                {val.toLocaleString()}
                {unit ? ` ${unit}` : ''}
                {item.sublabel ? <span className="text-slate-400 font-normal ml-1.5">{item.sublabel}</span> : null}
              </span>
            </div>
            <div className="h-2 w-full bg-slate-100 rounded-sm overflow-hidden">
              <div
                className="h-full rounded-sm transition-all duration-300"
                style={{
                  width: `${pct}%`,
                  backgroundColor: item.color || '#2563EB',
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}
