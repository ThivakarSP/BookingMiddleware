import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { SvgBarList, SvgTimeSeriesChart } from '../components/ui/SvgCharts';
import { ErrorBanner } from '../components/ui/ErrorBanner';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtDateTime, fmtNumber, shortId } from '../utils/format';
import { Link } from '../utils/router';

export function OverviewPage({ streamOverview, streamStatus, onMeta }) {
  const { data: polledData, loading, error } = useAdminResource('/dashboard/overview', {
    pollMs: 5000,
    streamTick: 0,
    streamStatus,
    onMeta,
  });

  const data = streamOverview || polledData;

  const stats = data?.stats || data?.summary || {};
  const domainsObj = data?.domains || stats?.domains || {};
  const domainRows = Array.isArray(domainsObj)
    ? domainsObj
    : Object.entries(domainsObj).map(([name, vals]) => ({ domain: name, ...vals }));

  const totalBookings =
    stats.total_bookings ??
    data?.total_bookings ??
    domainRows.reduce((acc, d) => acc + Number(d.total || 0), 0);
  const confirmed =
    stats.confirmed ??
    data?.confirmed ??
    domainRows.reduce((acc, d) => acc + Number(d.confirmed || 0), 0);
  const pending =
    stats.pending ??
    data?.pending ??
    domainRows.reduce((acc, d) => acc + Number(d.pending || 0), 0);
  const cancelledExpired =
    (stats.cancelled ?? data?.cancelled ?? domainRows.reduce((acc, d) => acc + Number(d.cancelled || 0), 0)) +
    (stats.expired ?? data?.expired ?? domainRows.reduce((acc, d) => acc + Number(d.expired || 0), 0));

  const queueTotal = data?.queue?.total_depth ?? data?.total_queue_depth ?? data?.queue_depth ?? 0;
  const openAnomalies = data?.anomalies_count ?? data?.open_anomalies ?? (Array.isArray(data?.recent_anomalies) ? data.recent_anomalies.length : 0);
  const recentBookings = Array.isArray(data?.recent_bookings) ? data.recent_bookings : [];
  const recentAnomalies = Array.isArray(data?.recent_anomalies) ? data.recent_anomalies : [];
  const rawSeries = Array.isArray(data?.timeseries) ? data.timeseries : Array.isArray(data?.bookings_over_time) ? data.bookings_over_time : [];

  const chartData = rawSeries.map((pt) => ({
    label: pt.label || pt.bucket || pt.time || pt.date || '—',
    confirmed: Number(pt.confirmed || 0),
    pending: Number(pt.pending || 0),
    failed: Number(pt.cancelled || 0) + Number(pt.expired || 0) + Number(pt.failed || 0),
  }));

  const domainBarItems = domainRows.map((d) => ({
    key: d.domain || d.domain_name,
    label: d.display_name || d.domain || d.domain_name,
    value: Number(d.total || 0),
    sublabel: `${d.confirmed || 0} confirmed · ${d.pending || 0} pending`,
    color: '#2563EB',
  }));

  return (
    <div className="space-y-5">
      <ErrorBanner error={error} />

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3.5">
        <StatCard label="Total Bookings" value={fmtNumber(totalBookings)} sublabel={`${domainRows.length} active domains`} />
        <StatCard label="Confirmed" value={fmtNumber(confirmed)} tone="emerald" sublabel={totalBookings ? `${Math.round((confirmed / totalBookings) * 100)}% confirm rate` : 'No traffic'} />
        <StatCard label="Active Holds" value={fmtNumber(pending)} tone="amber" sublabel="Pending commit/pay" />
        <StatCard label="Cancelled / Expired" value={fmtNumber(cancelledExpired)} tone="rose" sublabel="Released holds" />
        <StatCard label="Queue Depth" value={fmtNumber(queueTotal)} tone={queueTotal > 10 ? 'amber' : 'blue'} sublabel="RabbitMQ in-flight" />
        <StatCard label="Anomaly Alerts" value={fmtNumber(openAnomalies)} tone={openAnomalies > 0 ? 'rose' : 'default'} sublabel="μ+3σ rolling detector" />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <Panel
          className="xl:col-span-2"
          title="Booking Throughput Timeline"
          subtitle="Real-time booking state volume from SQLite ledger"
          actions={
            <Link to="/admin/analytics" className="text-xs font-medium text-blue-600 hover:text-blue-700">
              Full Analytics →
            </Link>
          }
        >
          <SvgTimeSeriesChart
            data={chartData}
            series={[
              { key: 'confirmed', label: 'Confirmed', color: '#059669' },
              { key: 'pending', label: 'Pending Holds', color: '#D97706' },
              { key: 'failed', label: 'Cancelled / Expired', color: '#E11D48' },
            ]}
            emptyText={loading ? 'Loading time-series...' : 'No booking timestamps recorded yet'}
          />
        </Panel>

        <Panel
          title="Domain Volume"
          subtitle="Bookings distribution across configured domains"
          actions={
            <Link to="/admin/domains" className="text-xs font-medium text-blue-600 hover:text-blue-700">
              Manage Domains →
            </Link>
          }
        >
          <SvgBarList items={domainBarItems} emptyText={loading ? 'Loading domains...' : 'No domain volume recorded'} />
        </Panel>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-2 gap-5">
        <Panel
          title="Recent Bookings"
          subtitle="Latest reservation state transitions"
          bodyClassName="p-0"
          actions={
            <Link to="/admin/bookings-ops" className="text-xs font-medium text-blue-600 hover:text-blue-700">
              Open Ledger →
            </Link>
          }
        >
          {recentBookings.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-500">
              {loading ? 'Loading recent bookings...' : 'No recent bookings found'}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-[#E2E8F0] bg-slate-50/70 text-[11px] uppercase text-slate-500">
                    <th className="px-4 py-2.5 font-semibold">ID</th>
                    <th className="px-4 py-2.5 font-semibold">Domain</th>
                    <th className="px-4 py-2.5 font-semibold">Resource</th>
                    <th className="px-4 py-2.5 font-semibold">Status</th>
                    <th className="px-4 py-2.5 font-semibold">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recentBookings.slice(0, 10).map((b) => (
                    <tr key={b.id} className="hover:bg-slate-50/60">
                      <td className="px-4 py-2.5 font-mono text-slate-500">{shortId(b.id)}</td>
                      <td className="px-4 py-2.5 font-medium text-slate-800">{b.domain}</td>
                      <td className="px-4 py-2.5 text-slate-700">{b.resource_id}</td>
                      <td className="px-4 py-2.5">
                        <StatusBadge status={b.status} />
                      </td>
                      <td className="px-4 py-2.5 text-slate-500 tabular-nums">{fmtDateTime(b.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel
          title="Recent Anomaly & Fraud Signals"
          subtitle="Live security and spike alerts"
          actions={
            <Link to="/admin/fraud" className="text-xs font-medium text-blue-600 hover:text-blue-700">
              Security Center →
            </Link>
          }
        >
          {recentAnomalies.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-500">
              No active anomaly alerts detected.
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {recentAnomalies.slice(0, 8).map((a) => (
                <div key={a.id} className="py-2.5 first:pt-0 last:pb-0 flex items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <StatusBadge status={a.severity} />
                      <span className="text-xs font-semibold text-slate-900">{a.anomaly_type}</span>
                      <span className="text-[11px] font-mono text-slate-500">{a.scope}</span>
                    </div>
                    {a.details && (
                      <div className="mt-1 text-[11px] text-slate-500 font-mono truncate">
                        {typeof a.details === 'string' ? a.details : JSON.stringify(a.details)}
                      </div>
                    )}
                  </div>
                  <span className="text-[11px] text-slate-400 tabular-nums shrink-0">{fmtDateTime(a.detected_at)}</span>
                </div>
              ))}
            </div>
          )}
        </Panel>
      </div>
    </div>
  );
}
