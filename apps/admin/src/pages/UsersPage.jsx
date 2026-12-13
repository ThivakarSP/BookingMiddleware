import { useMemo, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { Icon } from '../components/Icons';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { useAdminAuth } from '../context/AdminAuthContext';
import { fmtDateTime, shortId } from '../utils/format';

export function UsersPage({ streamTick, streamStatus, onMeta }) {
  const { user: currentAdmin } = useAdminAuth();
  const { data, loading, error, refresh } = useAdminResource('/users', {
    pollMs: 15000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [search, setSearch] = useState('');
  const [roleFilter, setRoleFilter] = useState('');
  const [busyId, setBusyId] = useState('');
  const [actionErr, setActionErr] = useState('');
  const [actionMsg, setActionMsg] = useState('');

  const users = useMemo(() => {
    const raw = Array.isArray(data) ? data : data?.users || [];
    return raw.filter((u) => {
      if (roleFilter && u.role !== roleFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        return (
          String(u.email || '').toLowerCase().includes(q) ||
          String(u.name || '').toLowerCase().includes(q) ||
          String(u.id || '').toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [data, search, roleFilter]);

  const updateUser = async (targetUser, patch) => {
    setBusyId(targetUser.id);
    setActionErr('');
    setActionMsg('');
    try {
      await adminClient.patch(`/users/${targetUser.id}`, patch);
      setActionMsg(`Updated user ${targetUser.email}.`);
      refresh();
    } catch (err) {
      setActionErr(err?.message || 'Failed to update user');
    } finally {
      setBusyId('');
    }
  };

  return (
    <div className="space-y-4">
      <ErrorBanner error={error || actionErr} onDismiss={() => setActionErr('')} />
      <SuccessBanner message={actionMsg} onDismiss={() => setActionMsg('')} />

      <Panel
        title="User & Operator Directory"
        subtitle="Manage customer and administrator accounts, roles, and active status"
        bodyClassName="p-0"
      >
        <div className="p-4 border-b border-[#E2E8F0] flex flex-wrap items-center gap-3 bg-slate-50/50">
          <div className="relative flex-1 min-w-[220px]">
            <Icon name="search" className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by name, email, or user ID..."
              className="w-full pl-9 pr-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md"
            />
          </div>
          <select
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md"
          >
            <option value="">All Roles</option>
            <option value="admin">Admin</option>
            <option value="customer">Customer</option>
          </select>
        </div>

        <DataTable
          columns={[
            {
              key: 'id',
              header: 'ID',
              render: (r) => <span className="font-mono text-xs text-slate-500">{shortId(r.id)}</span>,
            },
            {
              key: 'name',
              header: 'Account',
              sortable: true,
              render: (r) => (
                <div>
                  <div className="text-xs font-semibold text-slate-900">{r.name}</div>
                  <div className="text-[11px] text-slate-500">{r.email}</div>
                </div>
              ),
            },
            {
              key: 'role',
              header: 'Role',
              sortable: true,
              render: (r) => <StatusBadge status={r.role} />,
            },
            {
              key: 'is_active',
              header: 'State',
              sortable: true,
              render: (r) => <StatusBadge status={r.is_active ? 'active' : 'inactive'} />,
            },
            {
              key: 'created_at',
              header: 'Created',
              sortable: true,
              render: (r) => <span className="text-xs text-slate-500 tabular-nums">{fmtDateTime(r.created_at)}</span>,
            },
            {
              key: 'actions',
              header: 'Controls',
              align: 'right',
              render: (r) => {
                const isSelf = currentAdmin?.id && String(currentAdmin.id) === String(r.id);
                const busy = busyId === r.id;
                return (
                  <div className="inline-flex items-center gap-2">
                    <button
                      type="button"
                      disabled={busy || isSelf}
                      onClick={() => updateUser(r, { role: r.role === 'admin' ? 'customer' : 'admin' })}
                      className="px-2.5 py-1 rounded border border-[#E2E8F0] bg-white text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                    >
                      {r.role === 'admin' ? 'Demote' : 'Make Admin'}
                    </button>
                    <button
                      type="button"
                      disabled={busy || isSelf}
                      onClick={() => updateUser(r, { is_active: !r.is_active })}
                      className={`px-2.5 py-1 rounded border text-[11px] font-medium disabled:opacity-40 ${
                        r.is_active
                          ? 'border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100'
                          : 'border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100'
                      }`}
                    >
                      {r.is_active ? 'Deactivate' : 'Activate'}
                    </button>
                  </div>
                );
              },
            },
          ]}
          rows={users}
          loading={loading}
          emptyText="No matching users found"
        />
      </Panel>
    </div>
  );
}
