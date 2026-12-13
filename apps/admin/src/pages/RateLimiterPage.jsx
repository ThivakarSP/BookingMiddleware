import { useEffect, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtNumber } from '../utils/format';

export function RateLimiterPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error, refresh } = useAdminResource('/rate-limits', {
    pollMs: 3000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [strategy, setStrategy] = useState('adaptive');
  const [windowSecs, setWindowSecs] = useState(60);
  const [limits, setLimits] = useState({ global: 1000, per_domain: 200, per_ip: 50, per_user: 5 });
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (!data) return;
    const cfg = data.config || {};
    if (data.strategy || cfg.strategy) setStrategy(data.strategy || cfg.strategy);
    if (cfg.window_secs) setWindowSecs(cfg.window_secs);
    if (cfg.limits) setLimits((prev) => ({ ...prev, ...cfg.limits }));
  }, [data]);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      await adminClient.put('/rate-limits/config', {
        strategy,
        window_secs: Number(windowSecs),
        limits: {
          global: Number(limits.global),
          per_domain: Number(limits.per_domain),
          per_ip: Number(limits.per_ip),
          per_user: Number(limits.per_user),
        },
      });
      setSaveMsg('Rate limiter policy & Redis defaults updated.');
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Failed to update rate limiter config');
    } finally {
      setSaving(false);
    }
  };

  // Normalize either structured entries or raw rl:* dict
  const rawCounters = data?.counters || data?.entries || data?.rate_limits || {};
  const rows = [];
  if (Array.isArray(rawCounters)) {
    rawCounters.forEach((item) => rows.push(item));
  } else {
    const usageMap = {};
    const limitMap = {};
    Object.entries(rawCounters).forEach(([k, v]) => {
      if (k.startsWith('rl:limit:')) {
        limitMap[k.slice('rl:limit:'.length)] = Number(v);
      } else if (k.startsWith('rl:')) {
        usageMap[k.slice('rl:'.length)] = Number(v);
      } else {
        usageMap[k] = typeof v === 'object' ? v : Number(v);
      }
    });
    const allKeys = new Set([...Object.keys(usageMap), ...Object.keys(limitMap)]);
    allKeys.forEach((key) => {
      const scope = key.split(':')[0] || 'global';
      const val = usageMap[key];
      const usage = typeof val === 'object' ? Number(val.usage || val.count || 0) : Number(val || 0);
      const lim = typeof val === 'object' ? val.limit : limitMap[key];
      rows.push({
        key,
        scope,
        usage,
        limit: lim ?? null,
        mode: lim ? 'adaptive' : strategy,
      });
    });
  }

  const dbStates = Array.isArray(data?.db_states) ? data.db_states : [];
  const signals = data?.signals || data?.aimd || {};

  return (
    <div className="space-y-5">
      <ErrorBanner error={error || saveErr} onDismiss={() => setSaveErr('')} />
      <SuccessBanner message={saveMsg} onDismiss={() => setSaveMsg('')} />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <StatCard label="Active Strategy" value={String(strategy).toUpperCase()} tone="blue" sublabel={`Window: ${windowSecs}s`} />
        <StatCard label="Active Redis Keys" value={fmtNumber(rows.length)} sublabel="Global / Domain / IP / User" />
        <StatCard label="p99 Latency" value={signals.p99_latency_ms != null ? `${Number(signals.p99_latency_ms).toFixed(1)} ms` : '—'} sublabel="AIMD congestion signal" />
        <StatCard label="5xx Error Rate" value={signals.error_rate != null ? `${(Number(signals.error_rate) * 100).toFixed(2)}%` : '—'} tone={Number(signals.error_rate) > 0.05 ? 'rose' : 'emerald'} />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <Panel
          className="xl:col-span-2"
          title="Live Redis Rate Limit Counters"
          subtitle="Real-time sliding/fixed window usage vs adaptive AIMD limits"
          bodyClassName="p-0"
        >
          <DataTable
            columns={[
              { key: 'scope', header: 'Scope', sortable: true, render: (r) => <StatusBadge status={r.scope} /> },
              { key: 'key', header: 'Counter Key', sortable: true, render: (r) => <span className="font-mono text-xs">{r.key}</span> },
              {
                key: 'usage',
                header: 'Usage / Limit',
                render: (r) => {
                  const pct = r.limit ? Math.min(100, Math.round((r.usage / r.limit) * 100)) : 0;
                  return (
                    <div className="min-w-[140px]">
                      <div className="flex justify-between text-xs tabular-nums mb-1">
                        <span className="font-semibold text-slate-900">{fmtNumber(r.usage)}</span>
                        <span className="text-slate-500">{r.limit ? `/ ${fmtNumber(r.limit)}` : 'static'}</span>
                      </div>
                      {r.limit && (
                        <div className="h-1.5 bg-slate-100 rounded-full overflow-hidden">
                          <div
                            className={`h-full ${pct > 85 ? 'bg-rose-600' : pct > 60 ? 'bg-amber-500' : 'bg-emerald-600'}`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      )}
                    </div>
                  );
                },
              },
              { key: 'mode', header: 'Mode', render: (r) => <StatusBadge status={r.mode || strategy} /> },
            ]}
            rows={rows}
            rowKey={(r) => r.key}
            loading={loading}
            emptyText="No active Redis rate limit counters in current window"
          />
        </Panel>

        <Panel title="AIMD & Policy Configuration" subtitle="Live controller strategy and default limits">
          <form onSubmit={handleSave} className="space-y-3.5 text-xs">
            <div>
              <label className="block font-medium text-slate-700 mb-1">Enforcement Strategy</label>
              <select
                value={strategy}
                onChange={(e) => setStrategy(e.target.value)}
                className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md bg-white"
              >
                <option value="adaptive">adaptive (AIMD dynamic limits)</option>
                <option value="static">static (YAML fixed limits)</option>
              </select>
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Window (seconds)</label>
              <input
                type="number"
                min="1"
                max="3600"
                value={windowSecs}
                onChange={(e) => setWindowSecs(e.target.value)}
                className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block font-medium text-slate-700 mb-1">Global Limit</label>
                <input
                  type="number"
                  min="1"
                  value={limits.global}
                  onChange={(e) => setLimits({ ...limits, global: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Per Domain</label>
                <input
                  type="number"
                  min="1"
                  value={limits.per_domain}
                  onChange={(e) => setLimits({ ...limits, per_domain: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Per IP</label>
                <input
                  type="number"
                  min="1"
                  value={limits.per_ip}
                  onChange={(e) => setLimits({ ...limits, per_ip: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>
              <div>
                <label className="block font-medium text-slate-700 mb-1">Per User</label>
                <input
                  type="number"
                  min="1"
                  value={limits.per_user}
                  onChange={(e) => setLimits({ ...limits, per_user: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={saving}
              className="w-full py-2 px-4 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
            >
              {saving ? 'Updating...' : 'Apply Rate Limit Policy'}
            </button>
          </form>
        </Panel>
      </div>

      {dbStates.length > 0 && (
        <Panel title="Persisted AIMD Limits (SQLite)" subtitle="Controller target limits per scope" bodyClassName="p-0">
          <DataTable
            columns={[
              { key: 'scope', header: 'Scope', render: (r) => <StatusBadge status={r.scope} /> },
              { key: 'scope_key', header: 'Scope Key', render: (r) => <span className="font-mono text-xs">{r.scope_key}</span> },
              { key: 'current_limit', header: 'Current Limit', align: 'right', render: (r) => fmtNumber(r.current_limit) },
              { key: 'updated_at', header: 'Updated', render: (r) => <span className="text-xs text-slate-500">{r.updated_at || '—'}</span> },
            ]}
            rows={dbStates}
            rowKey={(r, i) => `${r.scope}-${r.scope_key}-${i}`}
          />
        </Panel>
      )}
    </div>
  );
}
