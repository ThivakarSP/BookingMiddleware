import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtDateTime } from '../utils/format';

export function HealthPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error } = useAdminResource('/system/health', {
    pollMs: 5000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const overall = data?.status || data?.overall || (error ? 'degraded' : 'healthy');
  const components = data?.components || data?.services || {};
  const compList = Array.isArray(components)
    ? components
    : Object.entries(components).map(([name, val]) =>
        typeof val === 'object' ? { name, ...val } : { name, status: val }
      );

  const workers = Array.isArray(data?.workers)
    ? data.workers
    : data?.workers && typeof data.workers === 'object'
      ? Object.entries(data.workers).map(([name, val]) =>
          typeof val === 'object' ? { name, ...val } : { name, status: val }
        )
      : [];

  const workerErrors = workers
    .filter((w) => w.error)
    .map((w) => ({ message: `${w.name}: ${w.error}`, timestamp: data?.timestamp }));
  const recentErrors = Array.isArray(data?.recent_errors) ? data.recent_errors : workerErrors;
  const metrics = data?.metrics || data?.telemetry || {};

  return (
    <div className="space-y-5">
      <ErrorBanner error={error} />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <StatCard
          label="Platform Status"
          value={String(overall).toUpperCase()}
          tone={overall === 'healthy' || overall === 'ok' ? 'emerald' : 'rose'}
          sublabel={data?.uptime_secs != null ? `Uptime: ${Math.round(data.uptime_secs)}s` : 'FastAPI Gateway'}
        />
        <StatCard
          label="p99 Latency"
          value={metrics.p99_latency_ms != null ? `${Number(metrics.p99_latency_ms).toFixed(1)} ms` : '—'}
          sublabel="Rolling request window"
        />
        <StatCard
          label="Error Rate"
          value={metrics.error_rate != null ? `${(Number(metrics.error_rate) * 100).toFixed(2)}%` : '0.00%'}
          tone={Number(metrics.error_rate || 0) > 0.05 ? 'rose' : 'emerald'}
        />
        <StatCard
          label="Active Workers"
          value={workers.length > 0 ? `${workers.filter((w) => ['running', 'up', 'healthy', 'active'].includes(String(w.status).toLowerCase())).length} / ${workers.length}` : '—'}
          tone="blue"
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Panel title="Infrastructure Dependencies" subtitle="FastAPI, SQLite WAL, Redis, and RabbitMQ connectivity">
          {loading && compList.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">Checking dependencies...</div>
          ) : compList.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No dependency telemetry returned.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {compList.map((c) => (
                <div key={c.name} className="py-3 first:pt-0 last:pb-0 flex items-center justify-between gap-4">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-900 capitalize">{c.name}</div>
                    {(c.detail || c.message || c.mode) && (
                      <div className="text-[11px] text-slate-500 font-mono truncate">
                        {c.detail || c.message || c.mode}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-3 shrink-0">
                    {c.latency_ms != null && (
                      <span className="text-[11px] text-slate-500 tabular-nums">{Number(c.latency_ms).toFixed(1)} ms</span>
                    )}
                    <StatusBadge status={c.status || (c.ok ? 'healthy' : 'down')} />
                  </div>
                </div>
              ))}
            </div>
          )}
        </Panel>

        <Panel title="Background Loops & Workers" subtitle="Async queue consumers, fraud scorer, AIMD controller, anomaly detector, hold sweeper">
          {workers.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No worker telemetry reported.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {workers.map((w) => (
                <div key={w.name} className="py-3 first:pt-0 last:pb-0 flex items-center justify-between gap-4">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-900 font-mono">{w.name}</div>
                    {w.detail && <div className="text-[11px] text-slate-500">{w.detail}</div>}
                  </div>
                  <StatusBadge status={w.status} />
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>

      <Panel title="Recent Errors & Warnings" subtitle="Latest gateway or dependency faults">
        {recentErrors.length === 0 ? (
          <div className="py-6 text-center text-xs text-slate-500">No recent runtime errors recorded.</div>
        ) : (
          <div className="space-y-2">
            {recentErrors.map((err, i) => (
              <div key={i} className="p-3 rounded bg-rose-50/70 border border-rose-200 text-xs flex items-start justify-between gap-3">
                <div className="font-mono text-rose-900 break-all">
                  {typeof err === 'string' ? err : err.message || JSON.stringify(err)}
                </div>
                {err.timestamp && (
                  <span className="text-[11px] text-rose-700 tabular-nums shrink-0">{fmtDateTime(err.timestamp)}</span>
                )}
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
