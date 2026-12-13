import { useState } from 'react';
import { adminClient } from '../api/adminClient';
import { Icon } from '../components/Icons';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Modal } from '../components/ui/Modal';
import { Panel } from '../components/ui/Panel';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtNumber } from '../utils/format';

const EMPTY_FORM = {
  domain_name: '',
  display_name: '',
  booking_type: 'capacity_based',
  unit_type: 'spot',
  category: 'general',
  description: '',
  hold_duration_secs: 120,
  cancellation_rule: 'allowed',
  capacity_mode: 'strict',
  overbooking_tolerance_percent: 0,
  resource_id_regex: '^[A-Za-z0-9_:-]+$',
  max_capacity: 50,
  max_per_user: '',
  payment_required: false,
  pricing_json: '{}',
};

export function DomainsPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error, refresh } = useAdminResource('/domains', {
    pollMs: 15000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [modalOpen, setModalOpen] = useState(false);
  const [editingName, setEditingName] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState('');
  const [notice, setNotice] = useState('');

  const domains = Array.isArray(data) ? data : data?.domains || [];

  const openCreate = () => {
    setEditingName(null);
    setForm(EMPTY_FORM);
    setFormError('');
    setModalOpen(true);
  };

  const openEdit = (d) => {
    setEditingName(d.domain_name);
    setForm({
      domain_name: d.domain_name || '',
      display_name: d.display_name || '',
      booking_type: d.booking_type || 'capacity_based',
      unit_type: d.unit_type || 'unit',
      category: d.category || '',
      description: d.description || '',
      hold_duration_secs: d.hold_duration_secs ?? 120,
      cancellation_rule: d.cancellation_rule || 'allowed',
      capacity_mode: d.capacity_mode || 'strict',
      overbooking_tolerance_percent: d.overbooking_tolerance_percent ?? 0,
      resource_id_regex: d.resource_id_regex || '^[A-Za-z0-9_:-]+$',
      max_capacity: d.max_capacity ?? 1,
      max_per_user: d.max_per_user ?? '',
      payment_required: Boolean(d.payment_required),
      pricing_json: JSON.stringify(d.pricing || {}, null, 2),
    });
    setFormError('');
    setModalOpen(true);
  };

  const handleSave = async (e) => {
    e.preventDefault();
    setFormError('');
    let parsedPricing = {};
    try {
      parsedPricing = form.pricing_json.trim() ? JSON.parse(form.pricing_json) : {};
    } catch {
      setFormError('Pricing JSON is invalid.');
      return;
    }

    const payload = {
      ...(editingName ? {} : { domain_name: form.domain_name.trim() }),
      display_name: form.display_name.trim() || undefined,
      booking_type: form.booking_type,
      unit_type: form.unit_type.trim() || 'unit',
      category: form.category.trim() || undefined,
      description: form.description.trim() || undefined,
      hold_duration_secs: Number(form.hold_duration_secs),
      cancellation_rule: form.cancellation_rule,
      capacity_mode: form.capacity_mode,
      overbooking_tolerance_percent: Number(form.overbooking_tolerance_percent || 0),
      resource_id_regex: form.resource_id_regex.trim(),
      max_capacity: Number(form.max_capacity),
      max_per_user: form.max_per_user === '' ? null : Number(form.max_per_user),
      payment_required: Boolean(form.payment_required),
      pricing: parsedPricing,
    };

    setSaving(true);
    try {
      if (editingName) {
        await adminClient.put(`/domains/${editingName}`, payload);
        setNotice(`Domain "${editingName}" updated and YAML reloaded.`);
      } else {
        await adminClient.post('/domains', payload);
        setNotice(`Domain "${payload.domain_name}" created and engine registered.`);
      }
      setModalOpen(false);
      refresh();
    } catch (err) {
      setFormError(err?.message || 'Failed to save domain configuration');
    } finally {
      setSaving(false);
    }
  };

  const columns = [
    {
      key: 'domain_name',
      header: 'Domain Key',
      sortable: true,
      render: (r) => (
        <div>
          <div className="font-mono text-xs font-semibold text-slate-900">{r.domain_name}</div>
          {r.display_name && <div className="text-[11px] text-slate-500">{r.display_name}</div>}
        </div>
      ),
    },
    {
      key: 'booking_type',
      header: 'Strategy Type',
      sortable: true,
      render: (r) => <StatusBadge status={r.booking_type || r.unit_type} />,
    },
    {
      key: 'capacity_mode',
      header: 'Mode',
      sortable: true,
      render: (r) => <StatusBadge status={r.capacity_mode} />,
    },
    {
      key: 'max_capacity',
      header: 'Max Cap',
      align: 'right',
      sortable: true,
      render: (r) => fmtNumber(r.max_capacity),
    },
    {
      key: 'hold_duration_secs',
      header: 'Hold TTL',
      align: 'right',
      sortable: true,
      render: (r) => `${r.hold_duration_secs}s`,
    },
    {
      key: 'payment_required',
      header: 'Checkout',
      render: (r) => (
        <span className="text-xs text-slate-600">{r.payment_required ? 'Payment Required' : 'Direct Commit'}</span>
      ),
    },
    {
      key: 'actions',
      header: '',
      align: 'right',
      render: (r) => (
        <button
          type="button"
          onClick={() => openEdit(r)}
          className="px-2.5 py-1 rounded border border-[#E2E8F0] bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Edit YAML
        </button>
      ),
    },
  ];

  return (
    <div className="space-y-4">
      <ErrorBanner error={error} />
      <SuccessBanner message={notice} onDismiss={() => setNotice('')} />

      <Panel
        title="YAML-Backed Booking Domains"
        subtitle="Create or update domain strategies in config/domains/*.yaml and hot-reload BookingEngine instances"
        bodyClassName="p-0"
        actions={
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white text-xs font-medium"
          >
            <Icon name="plus" className="w-3.5 h-3.5" />
            <span>New Domain</span>
          </button>
        }
      >
        <DataTable columns={columns} rows={domains} rowKey={(r) => r.domain_name} loading={loading} />
      </Panel>

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editingName ? `Edit Domain: ${editingName}` : 'Create Booking Domain'}
        subtitle="Changes persist to config/domains/<domain>.yaml and immediately reload the gateway engine"
        footer={
          <>
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="px-3 py-1.5 rounded-md border border-[#E2E8F0] bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              form="domain-form"
              disabled={saving}
              className="px-3 py-1.5 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white text-xs font-medium disabled:opacity-50"
            >
              {saving ? 'Saving YAML...' : editingName ? 'Save Changes' : 'Create Domain'}
            </button>
          </>
        }
      >
        <form id="domain-form" onSubmit={handleSave} className="space-y-4 text-xs">
          <ErrorBanner error={formError} onDismiss={() => setFormError('')} />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block font-medium text-slate-700 mb-1">Domain Slug (lowercase + underscores)</label>
              <input
                type="text"
                required
                disabled={Boolean(editingName)}
                pattern="^[a-z0-9_]+$"
                value={form.domain_name}
                onChange={(e) => setForm({ ...form, domain_name: e.target.value })}
                placeholder="concert_arena"
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md font-mono disabled:bg-slate-100"
              />
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Display Name</label>
              <input
                type="text"
                value={form.display_name}
                onChange={(e) => setForm({ ...form, display_name: e.target.value })}
                placeholder="Concert Arena Seating"
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md"
              />
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Booking Strategy</label>
              <select
                value={form.booking_type}
                onChange={(e) => setForm({ ...form, booking_type: e.target.value })}
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md bg-white"
              >
                <option value="seat_based">seat_based</option>
                <option value="capacity_based">capacity_based</option>
                <option value="slot_based">slot_based</option>
                <option value="resource_based">resource_based</option>
                <option value="inventory_based">inventory_based</option>
              </select>
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Unit Type</label>
              <input
                type="text"
                required
                value={form.unit_type}
                onChange={(e) => setForm({ ...form, unit_type: e.target.value })}
                placeholder="seat / spot / slot / room / ticket"
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md"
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
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md tabular-nums"
              />
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Hold Duration (seconds)</label>
              <input
                type="number"
                min="10"
                max="86400"
                required
                value={form.hold_duration_secs}
                onChange={(e) => setForm({ ...form, hold_duration_secs: e.target.value })}
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md tabular-nums"
              />
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Capacity Mode</label>
              <select
                value={form.capacity_mode}
                onChange={(e) => setForm({ ...form, capacity_mode: e.target.value })}
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md bg-white"
              >
                <option value="strict">strict</option>
                <option value="overbooking_allowed">overbooking_allowed</option>
              </select>
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Cancellation Rule</label>
              <select
                value={form.cancellation_rule}
                onChange={(e) => setForm({ ...form, cancellation_rule: e.target.value })}
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md bg-white"
              >
                <option value="allowed">allowed</option>
                <option value="free_until_start">free_until_start</option>
                <option value="strict_no_refunds">strict_no_refunds</option>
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
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md tabular-nums"
              />
            </div>

            <div>
              <label className="block font-medium text-slate-700 mb-1">Max Per User (optional)</label>
              <input
                type="number"
                min="1"
                value={form.max_per_user}
                onChange={(e) => setForm({ ...form, max_per_user: e.target.value })}
                placeholder="Unlimited"
                className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md tabular-nums"
              />
            </div>
          </div>

          <div>
            <label className="block font-medium text-slate-700 mb-1">Resource ID Regex</label>
            <input
              type="text"
              required
              value={form.resource_id_regex}
              onChange={(e) => setForm({ ...form, resource_id_regex: e.target.value })}
              className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md font-mono"
            />
          </div>

          <div>
            <label className="block font-medium text-slate-700 mb-1">Description</label>
            <input
              type="text"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md"
            />
          </div>

          <label className="inline-flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={form.payment_required}
              onChange={(e) => setForm({ ...form, payment_required: e.target.checked })}
              className="rounded border-slate-300"
            />
            <span className="font-medium text-slate-700">Require payment verification before booking commit</span>
          </label>

          <div>
            <label className="block font-medium text-slate-700 mb-1">Pricing JSON</label>
            <textarea
              rows={3}
              value={form.pricing_json}
              onChange={(e) => setForm({ ...form, pricing_json: e.target.value })}
              className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md font-mono text-[11px]"
            />
          </div>
        </form>
      </Modal>
    </div>
  );
}
