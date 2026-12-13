import { useEffect, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';

export function ConfigsPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error, refresh } = useAdminResource('/configurations', {
    pollMs: 20000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const configs = Array.isArray(data) ? data : data?.configurations || data?.domains || [];
  const [selectedName, setSelectedName] = useState('');
  const [form, setForm] = useState(null);
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (!configs.length) return;
    const current = configs.find((c) => c.domain_name === selectedName) || configs[0];
    if (current && current.domain_name !== selectedName) {
      setSelectedName(current.domain_name);
    }
  }, [configs, selectedName]);

  useEffect(() => {
    const cfg = configs.find((c) => c.domain_name === selectedName);
    if (!cfg) return;
    setForm({
      hold_duration_secs: cfg.hold_duration_secs ?? 120,
      cancellation_rule: cfg.cancellation_rule || 'allowed',
      capacity_mode: cfg.capacity_mode || 'strict',
      overbooking_tolerance_percent: cfg.overbooking_tolerance_percent ?? 0,
      max_capacity: cfg.max_capacity ?? 1,
      max_per_user: cfg.max_per_user ?? '',
      payment_required: Boolean(cfg.payment_required),
      resource_id_regex: cfg.resource_id_regex || '',
      base_price: cfg.pricing?.base_price ?? cfg.pricing?.default ?? '',
      currency: cfg.pricing?.currency || 'USD',
    });
  }, [configs, selectedName]);

  const handleSave = async (e) => {
    e.preventDefault();
    if (!selectedName || !form) return;
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      const existing = configs.find((c) => c.domain_name === selectedName) || {};
      const nextPricing = { ...existing.pricing };
      if (form.base_price !== '') {
        nextPricing.base_price = Number(form.base_price);
      }
      if (form.currency) {
        nextPricing.currency = form.currency;
      }
      await adminClient.put(`/configurations/${selectedName}`, {
        hold_duration_secs: Number(form.hold_duration_secs),
        cancellation_rule: form.cancellation_rule,
        capacity_mode: form.capacity_mode,
        overbooking_tolerance_percent: Number(form.overbooking_tolerance_percent || 0),
        max_capacity: Number(form.max_capacity),
        max_per_user: form.max_per_user === '' ? null : Number(form.max_per_user),
        payment_required: Boolean(form.payment_required),
        resource_id_regex: form.resource_id_regex,
        pricing: nextPricing,
      });
      setSaveMsg(`Saved configuration for ${selectedName}.`);
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Failed to update configuration');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <ErrorBanner error={error || saveErr} onDismiss={() => setSaveErr('')} />
      <SuccessBanner message={saveMsg} onDismiss={() => setSaveMsg('')} />

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <Panel title="Configured Domains" subtitle="Select a domain to tune hold TTL & rules" bodyClassName="p-2">
          {loading && configs.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500">Loading configurations...</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {configs.map((c) => {
                const active = c.domain_name === selectedName;
                return (
                  <button
                    key={c.domain_name}
                    type="button"
                    onClick={() => setSelectedName(c.domain_name)}
                    className={`w-full text-left px-3 py-2.5 rounded-md transition-colors flex items-center justify-between gap-2 ${
                      active ? 'bg-slate-900 text-white' : 'hover:bg-slate-50 text-slate-800'
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-semibold truncate">{c.display_name || c.domain_name}</div>
                      <div className={`text-[11px] font-mono truncate ${active ? 'text-slate-300' : 'text-slate-500'}`}>
                        {c.domain_name} · TTL {c.hold_duration_secs}s
                      </div>
                    </div>
                    <StatusBadge status={c.booking_type || c.unit_type} />
                  </button>
                );
              })}
            </div>
          )}
        </Panel>

        <Panel
          className="lg:col-span-2"
          title={selectedName ? `Booking Policy: ${selectedName}` : 'Booking Policy'}
          subtitle="Adjust hold expiration, cancellation policy, capacity mode, pricing, and checkout requirements"
        >
          {!form ? (
            <div className="py-10 text-center text-xs text-slate-500">Select a domain to edit its rules.</div>
          ) : (
            <form onSubmit={handleSave} className="space-y-4 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Hold TTL (seconds)</label>
                  <input
                    type="number"
                    min="10"
                    max="86400"
                    required
                    value={form.hold_duration_secs}
                    onChange={(e) => setForm({ ...form, hold_duration_secs: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Cancellation Policy</label>
                  <select
                    value={form.cancellation_rule}
                    onChange={(e) => setForm({ ...form, cancellation_rule: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md bg-white"
                  >
                    <option value="allowed">allowed</option>
                    <option value="free_until_start">free_until_start</option>
                    <option value="strict_no_refunds">strict_no_refunds</option>
                  </select>
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Capacity Mode</label>
                  <select
                    value={form.capacity_mode}
                    onChange={(e) => setForm({ ...form, capacity_mode: e.target.value })}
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
                    value={form.overbooking_tolerance_percent}
                    onChange={(e) => setForm({ ...form, overbooking_tolerance_percent: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Max Capacity</label>
                  <input
                    type="number"
                    min="1"
                    required
                    value={form.max_capacity}
                    onChange={(e) => setForm({ ...form, max_capacity: e.target.value })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Max Per User</label>
                  <input
                    type="number"
                    min="1"
                    value={form.max_per_user}
                    onChange={(e) => setForm({ ...form, max_per_user: e.target.value })}
                    placeholder="Unlimited"
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Base Price</label>
                  <input
                    type="number"
                    min="0"
                    step="0.01"
                    value={form.base_price}
                    onChange={(e) => setForm({ ...form, base_price: e.target.value })}
                    placeholder="0.00"
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                  />
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Currency</label>
                  <input
                    type="text"
                    maxLength={8}
                    value={form.currency}
                    onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase() })}
                    className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md font-mono"
                  />
                </div>
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Resource ID Validation Regex</label>
                <input
                  type="text"
                  value={form.resource_id_regex}
                  onChange={(e) => setForm({ ...form, resource_id_regex: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md font-mono"
                />
              </div>

              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={form.payment_required}
                  onChange={(e) => setForm({ ...form, payment_required: e.target.checked })}
                  className="rounded border-slate-300"
                />
                <span className="font-medium text-slate-700">Payment Required (`POST /api/v1/bookings/:id/pay` before commit)</span>
              </label>

              <div className="pt-2 flex justify-end">
                <button
                  type="submit"
                  disabled={saving}
                  className="px-4 py-2 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
                >
                  {saving ? 'Applying...' : 'Save Configuration'}
                </button>
              </div>
            </form>
          )}
        </Panel>
      </div>
    </div>
  );
}
