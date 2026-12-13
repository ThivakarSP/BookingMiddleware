import { useEffect, useMemo, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtDateTime, fmtNumber } from '../utils/format';

export function SeatsPage({ streamTick, streamStatus, onMeta }) {
  const { data: domainsData } = useAdminResource('/domains', { pollMs: 30000 });
  const seatDomains = useMemo(() => {
    const raw = Array.isArray(domainsData) ? domainsData : domainsData?.domains || [];
    return raw.filter((d) => (d.booking_type || '') === 'seat_based');
  }, [domainsData]);

  const [selectedDomain, setSelectedDomain] = useState('');
  useEffect(() => {
    if (!selectedDomain && seatDomains.length > 0) {
      setSelectedDomain(seatDomains[0].domain_name);
    }
  }, [seatDomains, selectedDomain]);

  const { data, loading, error, refresh } = useAdminResource(
    selectedDomain ? `/seats/${selectedDomain}` : null,
    { enabled: Boolean(selectedDomain), pollMs: 4000, streamTick, streamStatus, onMeta }
  );

  const [inspectedSeat, setInspectedSeat] = useState(null);
  const [layoutJson, setLayoutJson] = useState('{}');
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (!data) return;
    const layout = data.seat_layout || data.layout || {};
    setLayoutJson(JSON.stringify(layout, null, 2));
  }, [data]);

  const items = Array.isArray(data?.availability?.items)
    ? data.availability.items
    : Array.isArray(data?.seats)
      ? data.seats
      : [];
  const summary = data?.availability?.summary || data?.summary || {};
  const locks = Array.isArray(data?.locks)
    ? data.locks
    : items.filter((s) => s.status === 'locked' || s.status === 'confirmed' || s.status === 'pending');

  // Group seats by row prefix
  const rowsMap = useMemo(() => {
    const map = {};
    items.forEach((seat) => {
      const id = seat.id || seat.resource_id || '';
      const row = seat.row || (id.includes('-') ? id.split('-')[0] : 'Row');
      if (!map[row]) map[row] = [];
      map[row].push(seat);
    });
    return map;
  }, [items]);

  const handleSaveLayout = async (e) => {
    e.preventDefault();
    if (!selectedDomain) return;
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      const parsed = JSON.parse(layoutJson);
      await adminClient.put(`/seats/${selectedDomain}`, { seat_layout: parsed });
      setSaveMsg(`Saved seat_layout for ${selectedDomain} and reloaded YAML.`);
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Failed to update seat layout');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-5">
      <ErrorBanner error={error || saveErr} onDismiss={() => setSaveErr('')} />
      <SuccessBanner message={saveMsg} onDismiss={() => setSaveMsg('')} />

      <div className="bg-white border border-[#E2E8F0] rounded-lg px-4 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <label className="text-xs font-medium text-slate-600">Seat Domain:</label>
          <select
            value={selectedDomain}
            onChange={(e) => setSelectedDomain(e.target.value)}
            className="px-3 py-1.5 text-xs bg-white border border-[#E2E8F0] rounded-md font-medium text-slate-900"
          >
            {seatDomains.map((d) => (
              <option key={d.domain_name} value={d.domain_name}>
                {d.display_name || d.domain_name}
              </option>
            ))}
          </select>
        </div>
        <div className="flex items-center gap-4 text-[11px] text-slate-600">
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded bg-slate-100 border border-slate-300" /> Available</span>
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded bg-amber-100 border border-amber-400" /> Locked Hold</span>
          <span className="inline-flex items-center gap-1.5"><span className="w-3 h-3 rounded bg-blue-600" /> Confirmed</span>
        </div>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <StatCard label="Total Seats" value={fmtNumber(summary.total ?? items.length)} />
        <StatCard label="Available" value={fmtNumber(summary.available ?? items.filter((s) => s.status === 'available').length)} tone="emerald" />
        <StatCard label="Active Locks" value={fmtNumber(summary.locked ?? items.filter((s) => s.status === 'locked' || s.status === 'pending').length)} tone="amber" />
        <StatCard label="Confirmed" value={fmtNumber(summary.confirmed ?? items.filter((s) => s.status === 'confirmed').length)} tone="blue" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <Panel className="xl:col-span-2" title="Live Seat Map & Lock Viewer" subtitle="Click any seat to inspect active hold or booking owner">
          {loading && items.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-500">Loading seat map...</div>
          ) : Object.keys(rowsMap).length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-500">No seat layout configured for this domain.</div>
          ) : (
            <div className="space-y-2.5 overflow-x-auto pb-2">
              {Object.entries(rowsMap).map(([rowLabel, seats]) => (
                <div key={rowLabel} className="flex items-center gap-2">
                  <span className="w-10 text-[11px] font-mono font-semibold text-slate-500 shrink-0">{rowLabel}</span>
                  <div className="flex flex-wrap gap-1.5">
                    {seats.map((seat) => {
                      const id = seat.id || seat.resource_id;
                      const st = String(seat.status || 'available').toLowerCase();
                      const style =
                        st === 'confirmed'
                          ? 'bg-blue-600 text-white border-blue-700'
                          : st === 'locked' || st === 'pending'
                            ? 'bg-amber-100 text-amber-900 border-amber-400'
                            : 'bg-slate-50 text-slate-700 border-slate-300 hover:bg-slate-100';
                      return (
                        <button
                          key={id}
                          type="button"
                          onClick={() => setInspectedSeat(seat)}
                          title={`${id} (${st})`}
                          className={`min-w-[44px] px-2 py-1.5 rounded border text-[11px] font-mono font-medium transition-colors ${style} ${
                            inspectedSeat && (inspectedSeat.id || inspectedSeat.resource_id) === id ? 'ring-2 ring-slate-900' : ''
                          }`}
                        >
                          {id}
                        </button>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}

          {inspectedSeat && (
            <div className="mt-4 p-3.5 rounded-md bg-slate-50 border border-[#E2E8F0] flex flex-wrap items-center justify-between gap-3 text-xs">
              <div>
                <span className="font-mono font-semibold text-slate-900">{inspectedSeat.id || inspectedSeat.resource_id}</span>
                {inspectedSeat.category && <span className="ml-2 text-slate-500">({inspectedSeat.category})</span>}
                {inspectedSeat.user_id && <span className="ml-3 text-slate-600">Holder: <span className="font-mono">{inspectedSeat.user_id}</span></span>}
                {inspectedSeat.hold_expires_at && <span className="ml-3 text-slate-500">Expires: {fmtDateTime(inspectedSeat.hold_expires_at)}</span>}
              </div>
              <StatusBadge status={inspectedSeat.status || 'available'} />
            </div>
          )}
        </Panel>

        <Panel title="Seat Layout Schema (YAML)" subtitle="Edit rows, seats_per_row, categories, and pricing">
          <form onSubmit={handleSaveLayout} className="space-y-3 text-xs">
            <textarea
              rows={14}
              value={layoutJson}
              onChange={(e) => setLayoutJson(e.target.value)}
              className="w-full p-3 border border-[#E2E8F0] rounded-md font-mono text-[11px] bg-slate-50"
            />
            <button
              type="submit"
              disabled={saving}
              className="w-full py-2 px-4 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
            >
              {saving ? 'Saving Layout...' : 'Save Seat Layout'}
            </button>
          </form>
        </Panel>
      </div>

      {locks.length > 0 && (
        <Panel title="Active Seat Locks & Confirmed Assignments" subtitle="Current seat holders in SQLite" bodyClassName="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-[#E2E8F0] bg-slate-50/70 text-[11px] uppercase text-slate-500">
                  <th className="px-4 py-2.5 font-semibold">Seat</th>
                  <th className="px-4 py-2.5 font-semibold">Status</th>
                  <th className="px-4 py-2.5 font-semibold">User</th>
                  <th className="px-4 py-2.5 font-semibold">Hold Expires</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {locks.map((l, idx) => (
                  <tr key={l.id || l.resource_id || idx}>
                    <td className="px-4 py-2.5 font-mono font-medium">{l.resource_id || l.id}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={l.status} /></td>
                    <td className="px-4 py-2.5 font-mono text-slate-600">{l.user_id || '—'}</td>
                    <td className="px-4 py-2.5 text-slate-500 tabular-nums">{fmtDateTime(l.hold_expires_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      )}
    </div>
  );
}
