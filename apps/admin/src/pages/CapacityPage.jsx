import { useEffect, useMemo, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtCurrency, fmtNumber } from '../utils/format';

export function CapacityPage({ streamTick, streamStatus, onMeta }) {
  const { data: domainsData, error: domainsErr } = useAdminResource('/domains', { pollMs: 30000 });
  const domains = useMemo(() => {
    const raw = Array.isArray(domainsData) ? domainsData : domainsData?.domains || [];
    return raw.filter((d) => ['capacity_based', 'inventory_based'].includes(d.booking_type || ''));
  }, [domainsData]);

  const [selectedDomain, setSelectedDomain] = useState('');
  useEffect(() => {
    if (!selectedDomain && domains.length > 0) {
      setSelectedDomain(domains[0].domain_name);
    }
  }, [domains, selectedDomain]);

  const activeConfig = domains.find((d) => d.domain_name === selectedDomain);
  const isInventory = activeConfig?.booking_type === 'inventory_based';
  const endpoint = selectedDomain ? (isInventory ? `/inventory/${selectedDomain}` : `/capacity/${selectedDomain}`) : null;

  const { data, loading, error, refresh } = useAdminResource(endpoint, {
    enabled: Boolean(endpoint),
    pollMs: 5000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [capForm, setCapForm] = useState({
    max_capacity: 50,
    capacity_mode: 'strict',
    overbooking_tolerance_percent: 0,
    max_per_user: '',
  });
  const [invJson, setInvJson] = useState('[]');
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (!data && !activeConfig) return;
    const cfg = { ...activeConfig, ...data?.config, ...data };
    setCapForm({
      max_capacity: cfg.max_capacity ?? data?.availability?.summary?.total ?? 50,
      capacity_mode: cfg.capacity_mode || 'strict',
      overbooking_tolerance_percent: cfg.overbooking_tolerance_percent ?? 0,
      max_per_user: cfg.max_per_user ?? '',
    });
    const items = data?.inventory_items || data?.items || cfg.inventory_items || [];
    setInvJson(JSON.stringify(items, null, 2));
  }, [data, activeConfig]);

  const handleSaveCapacity = async (e) => {
    e.preventDefault();
    if (!selectedDomain) return;
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      await adminClient.put(`/capacity/${selectedDomain}`, {
        max_capacity: Number(capForm.max_capacity),
        capacity_mode: capForm.capacity_mode,
        overbooking_tolerance_percent: Number(capForm.overbooking_tolerance_percent || 0),
        max_per_user: capForm.max_per_user === '' ? null : Number(capForm.max_per_user),
      });
      setSaveMsg(`Updated capacity limits for ${selectedDomain}.`);
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Failed to update capacity settings');
    } finally {
      setSaving(false);
    }
  };

  const handleSaveInventory = async (e) => {
    e.preventDefault();
    if (!selectedDomain) return;
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      const parsed = JSON.parse(invJson);
      if (!Array.isArray(parsed)) throw new Error('inventory_items must be a JSON array');
      await adminClient.put(`/inventory/${selectedDomain}`, { inventory_items: parsed });
      setSaveMsg(`Updated inventory tiers/SKUs for ${selectedDomain}.`);
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Invalid JSON or failed to update inventory');
    } finally {
      setSaving(false);
    }
  };

  const summary = data?.availability?.summary || data?.summary || {};
  const total = summary.total ?? activeConfig?.max_capacity ?? 0;
  const confirmed = summary.confirmed ?? 0;
  const locked = summary.locked ?? summary.pending ?? 0;
  const available = summary.available ?? Math.max(0, total - confirmed - locked);
  const items = Array.isArray(data?.availability?.items)
    ? data.availability.items
    : Array.isArray(data?.items)
      ? data.items
      : [];

  return (
    <div className="space-y-5">
      <ErrorBanner error={domainsErr || error || saveErr} onDismiss={() => setSaveErr('')} />
      <SuccessBanner message={saveMsg} onDismiss={() => setSaveMsg('')} />

      <div className="bg-white border border-[#E2E8F0] rounded-lg px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <label className="text-xs font-medium text-slate-600">Domain:</label>
          <select
            value={selectedDomain}
            onChange={(e) => setSelectedDomain(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md font-medium text-slate-900"
          >
            {domains.map((d) => (
              <option key={d.domain_name} value={d.domain_name}>
                {d.display_name || d.domain_name} ({d.booking_type})
              </option>
            ))}
          </select>
          {activeConfig && <StatusBadge status={activeConfig.booking_type} />}
        </div>
        <span className="text-xs text-slate-500">Live inventory & capacity pool controls</span>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <StatCard label="Total Capacity" value={fmtNumber(total)} />
        <StatCard label="Confirmed" value={fmtNumber(confirmed)} tone="blue" />
        <StatCard label="Locked (Pending)" value={fmtNumber(locked)} tone="amber" />
        <StatCard label="Available" value={fmtNumber(available)} tone="emerald" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <Panel title="Pool / Tier Breakdown" subtitle="Live utilization from SQLite active bookings">
          {loading && items.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">Loading capacity breakdown...</div>
          ) : items.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No zone or SKU breakdown reported.</div>
          ) : (
            <div className="space-y-3">
              {items.map((it, idx) => {
                const cap = Number(it.total ?? it.capacity ?? it.stock ?? total ?? 1);
                const used = Number(it.confirmed || 0) + Number(it.locked || 0);
                const pct = Math.min(100, Math.round((used / Math.max(1, cap)) * 100));
                return (
                  <div key={it.id || it.resource_id || idx} className="p-3 rounded-md border border-[#E2E8F0] bg-slate-50/50">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <div>
                        <span className="font-semibold text-slate-900">{it.name || it.label || it.id || it.resource_id}</span>
                        <span className="ml-2 font-mono text-[11px] text-slate-500">{it.id || it.resource_id}</span>
                      </div>
                      <div className="flex items-center gap-3 tabular-nums">
                        {it.price != null && <span className="text-slate-600">{fmtCurrency(it.price)}</span>}
                        <span className="font-semibold text-slate-900">
                          {used} / {cap} used
                        </span>
                      </div>
                    </div>
                    <div className="mt-2 h-2 bg-slate-200 rounded-full overflow-hidden">
                      <div
                        className={`h-full ${pct >= 90 ? 'bg-rose-600' : pct >= 60 ? 'bg-amber-500' : 'bg-blue-600'}`}
                        style={{ width: `${pct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </Panel>

        <Panel
          title={isInventory ? 'Inventory Tiers / SKUs (YAML)' : 'Capacity Limits & Overbooking'}
          subtitle={isInventory ? 'Edit inventory_items array and persist to domain YAML' : 'Update max_capacity, overbooking tolerance, and per-user caps'}
        >
          {isInventory ? (
            <form onSubmit={handleSaveInventory} className="space-y-3 text-xs">
              <textarea
                rows={12}
                value={invJson}
                onChange={(e) => setInvJson(e.target.value)}
                className="w-full p-3 border border-[#E2E8F0] rounded-md font-mono text-[11px] bg-slate-50"
              />
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
              >
                {saving ? 'Saving...' : 'Save Inventory Items'}
              </button>
            </form>
          ) : (
            <form onSubmit={handleSaveCapacity} className="space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Max Capacity</label>
                  <input
                    type="number"
                    min="1"
                    required
                    value={capForm.max_capacity}
                    onChange={(e) => setCapForm({ ...capForm, max_capacity: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Max Per User</label>
                  <input
                    type="number"
                    min="1"
                    value={capForm.max_per_user}
                    onChange={(e) => setCapForm({ ...capForm, max_per_user: e.target.value })}
                    placeholder="Unlimited"
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Capacity Mode</label>
                  <select
                    value={capForm.capacity_mode}
                    onChange={(e) => setCapForm({ ...capForm, capacity_mode: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md bg-white"
                  >
                    <option value="strict">strict</option>
                    <option value="overbooking_allowed">overbooking_allowed</option>
                  </select>
                </div>
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Overbooking Tolerance (%)</label>
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="0.5"
                    value={capForm.overbooking_tolerance_percent}
                    onChange={(e) => setCapForm({ ...capForm, overbooking_tolerance_percent: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>
              </div>
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
              >
                {saving ? 'Updating...' : 'Update Capacity Rules'}
              </button>
            </form>
          )}
        </Panel>
      </div>
    </div>
  );
}
