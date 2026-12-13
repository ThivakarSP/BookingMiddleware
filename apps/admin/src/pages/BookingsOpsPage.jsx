import { useMemo, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { Icon } from '../components/Icons';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Modal } from '../components/ui/Modal';
import { Panel } from '../components/ui/Panel';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtDateTime, fmtNumber, shortId } from '../utils/format';

export function BookingsOpsPage({ streamTick, streamStatus, onMeta }) {
  const [domainFilter, setDomainFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [search, setSearch] = useState('');
  const [selected, setSelected] = useState(null);
  const [actionReason, setActionReason] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionMsg, setActionMsg] = useState('');

  const { data, loading, error, refresh } = useAdminResource('/bookings', {
    params: {
      domain: domainFilter || undefined,
      status: statusFilter || undefined,
      search: search.trim() || undefined,
    },
    pollMs: 5000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const { data: domainsData } = useAdminResource('/domains', { pollMs: 30000 });

  const bookings = useMemo(() => {
    const list = Array.isArray(data) ? data : data?.bookings || data?.items || [];
    if (!search.trim()) return list;
    const q = search.trim().toLowerCase();
    return list.filter(
      (b) =>
        String(b.id || '').toLowerCase().includes(q) ||
        String(b.user_id || '').toLowerCase().includes(q) ||
        String(b.resource_id || '').toLowerCase().includes(q) ||
        String(b.domain || '').toLowerCase().includes(q)
    );
  }, [data, search]);

  const domainOptions = useMemo(() => {
    const raw = Array.isArray(domainsData) ? domainsData : domainsData?.domains || [];
    return raw.map((d) => d.domain_name || d.name).filter(Boolean);
  }, [domainsData]);

  const runAction = async (bookingId, actionType) => {
    setActionBusy(true);
    setActionError('');
    try {
      const endpoint =
        actionType === 'confirm'
          ? `/bookings/${bookingId}/force-confirm`
          : `/bookings/${bookingId}/force-cancel`;
      const res = await adminClient.post(endpoint, { reason: actionReason.trim() || undefined });
      const updated = res?.booking || res;
      setActionMsg(`Booking ${shortId(bookingId)} ${actionType === 'confirm' ? 'force-confirmed' : 'force-cancelled'}.`);
      setActionReason('');
      if (selected && updated && updated.status) {
        setSelected({ ...selected, ...updated });
      } else {
        setSelected(null);
      }
      refresh();
    } catch (err) {
      setActionError(err?.message || `Failed to ${actionType} booking`);
    } finally {
      setActionBusy(false);
    }
  };

  const columns = [
    {
      key: 'id',
      header: 'Booking ID',
      sortable: true,
      render: (r) => <span className="font-mono text-xs text-slate-600">{shortId(r.id, 10)}</span>,
    },
    {
      key: 'domain',
      header: 'Domain',
      sortable: true,
      render: (r) => <span className="font-medium text-slate-900">{r.domain}</span>,
    },
    {
      key: 'resource_id',
      header: 'Resource',
      sortable: true,
      render: (r) => <span className="font-mono text-xs text-slate-800">{r.resource_id}</span>,
    },
    {
      key: 'quantity',
      header: 'Qty',
      align: 'right',
      sortable: true,
      render: (r) => fmtNumber(r.quantity ?? 1),
    },
    {
      key: 'user_id',
      header: 'User',
      sortable: true,
      render: (r) => <span className="text-xs text-slate-600">{r.user_id}</span>,
    },
    {
      key: 'status',
      header: 'Status',
      sortable: true,
      render: (r) => <StatusBadge status={r.status} />,
    },
    {
      key: 'hold_expires_at',
      header: 'Hold Expires',
      sortable: true,
      render: (r) => {
        const expired = r.hold_expires_at && new Date(r.hold_expires_at) < new Date() && r.status === 'pending';
        return (
          <span className={`text-xs tabular-nums ${expired ? 'text-rose-600 font-medium' : 'text-slate-500'}`}>
            {fmtDateTime(r.hold_expires_at)}
          </span>
        );
      },
    },
    {
      key: 'created_at',
      header: 'Created',
      sortable: true,
      render: (r) => <span className="text-xs text-slate-500 tabular-nums">{fmtDateTime(r.created_at)}</span>,
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (r) => (
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            setSelected(r);
            setActionError('');
          }}
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-[#E2E8F0] bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <Icon name="eye" className="w-3.5 h-3.5" />
          <span>Inspect</span>
        </button>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <ErrorBanner error={error || actionError} onDismiss={() => setActionError('')} />
      <SuccessBanner message={actionMsg} onDismiss={() => setActionMsg('')} />

      <Panel
        title="Booking Operations Ledger"
        subtitle="Search, inspect, force-confirm, or force-cancel reservations across all domains"
        bodyClassName="p-0"
        actions={
          <span className="text-xs text-slate-500 tabular-nums">{bookings.length} records</span>
        }
      >
        <div className="p-4 border-b border-[#E2E8F0] flex flex-wrap items-center gap-3 bg-slate-50/50">
          <div className="relative flex-1 min-w-[220px]">
            <Icon name="search" className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter by booking ID, user, resource, domain..."
              className="w-full pl-9 pr-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md focus:outline-none focus:ring-2 focus:ring-blue-600/20 focus:border-blue-600"
            />
          </div>

          <select
            value={domainFilter}
            onChange={(e) => setDomainFilter(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md text-slate-700"
          >
            <option value="">All Domains</option>
            {domainOptions.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md text-slate-700"
          >
            <option value="">All Statuses</option>
            <option value="pending">Pending</option>
            <option value="confirmed">Confirmed</option>
            <option value="cancelled">Cancelled</option>
            <option value="expired">Expired</option>
          </select>
        </div>

        <DataTable
          columns={columns}
          rows={bookings}
          loading={loading}
          emptyText="No bookings match the current filters"
          onRowClick={(row) => {
            setSelected(row);
            setActionError('');
          }}
        />
      </Panel>

      <Modal
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title="Booking Inspection & Override"
        subtitle={selected ? `Booking ${selected.id}` : ''}
        footer={
          selected && (
            <>
              <button
                type="button"
                onClick={() => setSelected(null)}
                className="px-3 py-1.5 rounded-md border border-[#E2E8F0] bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Close
              </button>
              {selected.status !== 'cancelled' && (
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => runAction(selected.id, 'cancel')}
                  className="px-3 py-1.5 rounded-md bg-rose-600 hover:bg-rose-700 text-white text-xs font-medium disabled:opacity-50"
                >
                  Force Cancel
                </button>
              )}
              {selected.status !== 'confirmed' && (
                <button
                  type="button"
                  disabled={actionBusy}
                  onClick={() => runAction(selected.id, 'confirm')}
                  className="px-3 py-1.5 rounded-md bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium disabled:opacity-50"
                >
                  Force Confirm
                </button>
              )}
            </>
          )
        }
      >
        {selected && (
          <div className="space-y-4">
            <ErrorBanner error={actionError} onDismiss={() => setActionError('')} />
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div className="p-3 rounded bg-slate-50 border border-[#E2E8F0]">
                <div className="text-slate-500">Status</div>
                <div className="mt-1">
                  <StatusBadge status={selected.status} />
                </div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-[#E2E8F0]">
                <div className="text-slate-500">Domain / Resource</div>
                <div className="mt-1 font-medium text-slate-900">
                  {selected.domain} · <span className="font-mono">{selected.resource_id}</span>
                </div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-[#E2E8F0]">
                <div className="text-slate-500">User ID</div>
                <div className="mt-1 font-mono text-slate-800 break-all">{selected.user_id}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-[#E2E8F0]">
                <div className="text-slate-500">Quantity / Idempotency</div>
                <div className="mt-1 text-slate-800 tabular-nums">
                  Qty {selected.quantity ?? 1} · {selected.idempotency_key || 'No key'}
                </div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-[#E2E8F0]">
                <div className="text-slate-500">Created At</div>
                <div className="mt-1 text-slate-800 tabular-nums">{fmtDateTime(selected.created_at)}</div>
              </div>
              <div className="p-3 rounded bg-slate-50 border border-[#E2E8F0]">
                <div className="text-slate-500">Hold Expires At</div>
                <div className="mt-1 text-slate-800 tabular-nums">{fmtDateTime(selected.hold_expires_at)}</div>
              </div>
            </div>

            {selected.extra_data && (
              <div>
                <div className="text-xs font-medium text-slate-700 mb-1">Extra Metadata</div>
                <pre className="p-3 rounded bg-slate-900 text-slate-100 text-[11px] font-mono overflow-x-auto">
                  {JSON.stringify(selected.extra_data, null, 2)}
                </pre>
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">
                Operator Override Reason (logged to Audit Trail)
              </label>
              <input
                type="text"
                value={actionReason}
                onChange={(e) => setActionReason(e.target.value)}
                placeholder="e.g., Manual support resolution or fraud override"
                className="w-full px-3 py-2 text-xs bg-white border border-[#E2E8F0] rounded-md"
              />
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
