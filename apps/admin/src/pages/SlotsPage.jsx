import { useEffect, useMemo, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtCurrency, fmtNumber } from '../utils/format';

export function SlotsPage({ streamTick, streamStatus, onMeta }) {
  const { data: domainsData } = useAdminResource('/domains', { pollMs: 30000 });
  const targetDomains = useMemo(() => {
    const raw = Array.isArray(domainsData) ? domainsData : domainsData?.domains || [];
    return raw.filter((d) => ['slot_based', 'resource_based'].includes(d.booking_type || ''));
  }, [domainsData]);

  const [selectedDomain, setSelectedDomain] = useState('');
  useEffect(() => {
    if (!selectedDomain && targetDomains.length > 0) {
      setSelectedDomain(targetDomains[0].domain_name);
    }
  }, [targetDomains, selectedDomain]);

  const activeConfig = targetDomains.find((d) => d.domain_name === selectedDomain);
  const isResource = activeConfig?.booking_type === 'resource_based';
  const endpoint = selectedDomain ? (isResource ? `/resources/${selectedDomain}` : `/slots/${selectedDomain}`) : null;

  const { data, loading, error, refresh } = useAdminResource(endpoint, {
    enabled: Boolean(endpoint),
    pollMs: 5000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [jsonText, setJsonText] = useState('{}');
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (!data && !activeConfig) return;
    if (isResource) {
      setJsonText(JSON.stringify(data?.resources || activeConfig?.resources || [], null, 2));
    } else {
      setJsonText(JSON.stringify(data?.slot_config || activeConfig?.slot_config || {}, null, 2));
    }
  }, [data, activeConfig, isResource]);

  const handleSave = async (e) => {
    e.preventDefault();
    if (!selectedDomain) return;
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      const parsed = JSON.parse(jsonText);
      if (isResource) {
        if (!Array.isArray(parsed)) throw new Error('resources must be a JSON array');
        await adminClient.put(`/resources/${selectedDomain}`, { resources: parsed });
      } else {
        await adminClient.put(`/slots/${selectedDomain}`, { slot_config: parsed });
      }
      setSaveMsg(`Updated ${isResource ? 'resources' : 'slot_config'} for ${selectedDomain}.`);
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Failed to save configuration');
    } finally {
      setSaving(false);
    }
  };

  const items = Array.isArray(data?.availability?.items)
    ? data.availability.items
    : Array.isArray(data?.items)
      ? data.items
      : [];

  return (
    <div className="space-y-5">
      <ErrorBanner error={error || saveErr} onDismiss={() => setSaveErr('')} />
      <SuccessBanner message={saveMsg} onDismiss={() => setSaveMsg('')} />

      <div className="bg-white border border-[#E2E8F0] rounded-lg px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <label className="text-xs font-medium text-slate-600">Domain:</label>
          <select
            value={selectedDomain}
            onChange={(e) => setSelectedDomain(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md font-medium text-slate-900"
          >
            {targetDomains.map((d) => (
              <option key={d.domain_name} value={d.domain_name}>
                {d.display_name || d.domain_name} ({d.booking_type})
              </option>
            ))}
          </select>
          {activeConfig && <StatusBadge status={activeConfig.booking_type} />}
        </div>
        <span className="text-xs text-slate-500">
          {isResource ? 'Date-range resource catalog & active overlaps' : 'Time-slot grid & provider schedules'}
        </span>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <Panel
          className="xl:col-span-2"
          title={isResource ? 'Resource Catalog & Occupancy' : 'Time Slots & Provider Availability'}
          subtitle="Live booking state from SQLite"
          bodyClassName="p-0"
        >
          <DataTable
            columns={[
              {
                key: 'id',
                header: isResource ? 'Resource ID' : 'Slot ID',
                sortable: true,
                render: (r) => <span className="font-mono text-xs font-medium">{r.id || r.resource_id}</span>,
              },
              {
                key: 'name',
                header: 'Label / Provider',
                render: (r) => (
                  <div>
                    <div className="text-xs font-medium text-slate-900">{r.name || r.label || r.provider || r.id}</div>
                    {r.type && <div className="text-[11px] text-slate-500">{r.type}</div>}
                  </div>
                ),
              },
              {
                key: 'status',
                header: 'Status',
                sortable: true,
                render: (r) => <StatusBadge status={r.status || (r.available === false ? 'locked' : 'available')} />,
              },
              {
                key: 'count',
                header: 'Confirmed / Cap',
                align: 'right',
                render: (r) => `${fmtNumber(r.confirmed ?? (r.status === 'confirmed' ? 1 : 0))} / ${fmtNumber(r.capacity ?? r.total ?? 1)}`,
              },
              {
                key: 'price',
                header: 'Price',
                align: 'right',
                render: (r) => (r.price != null || r.price_per_night != null ? fmtCurrency(r.price ?? r.price_per_night) : '—'),
              },
            ]}
            rows={items}
            rowKey={(r, i) => r.id || r.resource_id || i}
            loading={loading}
            emptyText="No slots or resources configured"
          />
        </Panel>

        <Panel
          title={isResource ? 'Edit Resources (YAML)' : 'Edit Slot Config (YAML)'}
          subtitle="Changes persist to config/domains/*.yaml"
        >
          <form onSubmit={handleSave} className="space-y-3 text-xs">
            <textarea
              rows={14}
              value={jsonText}
              onChange={(e) => setJsonText(e.target.value)}
              className="w-full p-3 border border-[#E2E8F0] rounded-md font-mono text-[11px] bg-slate-50"
            />
            <button
              type="submit"
              disabled={saving}
              className="w-full py-2 px-4 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
            >
              {saving ? 'Saving...' : isResource ? 'Save Resources' : 'Save Slot Config'}
            </button>
          </form>
        </Panel>
      </div>
    </div>
  );
}
