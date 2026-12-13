import { useMemo, useState } from 'react';
import { Icon } from '../components/Icons';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtDateTime, shortId } from '../utils/format';

export function AuditLogsPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error } = useAdminResource('/audit-logs', {
    pollMs: 8000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [search, setSearch] = useState('');
  const [actionFilter, setActionFilter] = useState('');

  const logs = useMemo(() => {
    const raw = Array.isArray(data) ? data : data?.logs || data?.audit_logs || [];
    return raw.filter((log) => {
      if (actionFilter && log.action !== actionFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        return (
          String(log.action || '').toLowerCase().includes(q) ||
          String(log.actor_id || '').toLowerCase().includes(q) ||
          String(log.target_type || '').toLowerCase().includes(q) ||
          String(log.target_id || '').toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [data, search, actionFilter]);

  const actionsList = useMemo(() => {
    const raw = Array.isArray(data) ? data : data?.logs || data?.audit_logs || [];
    return [...new Set(raw.map((l) => l.action).filter(Boolean))];
  }, [data]);

  return (
    <div className="space-y-4">
      <ErrorBanner error={error} />

      <Panel
        title="Audit & Security Action Trail"
        subtitle="Chronological immutable record of admin mutations, overrides, and policy changes"
        bodyClassName="p-0"
      >
        <div className="p-4 border-b border-[#E2E8F0] flex flex-wrap items-center gap-3 bg-slate-50/50">
          <div className="relative flex-1 min-w-[220px]">
            <Icon name="search" className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search actor, action, target..."
              className="w-full pl-9 pr-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md"
            />
          </div>
          <select
            value={actionFilter}
            onChange={(e) => setActionFilter(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md"
          >
            <option value="">All Actions</option>
            {actionsList.map((a) => (
              <option key={a} value={a}>
                {a}
              </option>
            ))}
          </select>
        </div>

        <DataTable
          columns={[
            {
              key: 'created_at',
              header: 'Timestamp',
              sortable: true,
              render: (r) => <span className="text-xs text-slate-600 tabular-nums whitespace-nowrap">{fmtDateTime(r.created_at)}</span>,
            },
            {
              key: 'actor_id',
              header: 'Actor',
              sortable: true,
              render: (r) => (
                <div className="flex items-center gap-1.5">
                  <span className="font-mono text-xs text-slate-800">{shortId(r.actor_id, 14)}</span>
                  <StatusBadge status={r.actor_role || 'admin'} />
                </div>
              ),
            },
            {
              key: 'action',
              header: 'Action',
              sortable: true,
              render: (r) => <span className="font-mono text-xs font-semibold text-slate-900">{r.action}</span>,
            },
            {
              key: 'target_type',
              header: 'Target',
              render: (r) => (
                <span className="text-xs text-slate-700 font-mono">
                  {r.target_type}:{shortId(r.target_id, 14)}
                </span>
              ),
            },
            {
              key: 'details',
              header: 'Details',
              render: (r) => (
                <span className="font-mono text-[11px] text-slate-500 break-all">
                  {r.details ? (typeof r.details === 'string' ? r.details : JSON.stringify(r.details)) : '—'}
                </span>
              ),
            },
          ]}
          rows={logs}
          loading={loading}
          emptyText="No audit entries recorded yet"
        />
      </Panel>
    </div>
  );
}
