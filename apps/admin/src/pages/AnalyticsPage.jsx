import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { SvgBarList, SvgTimeSeriesChart } from '../components/ui/SvgCharts';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtCurrency, fmtNumber, fmtPercent } from '../utils/format';

export function AnalyticsPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error } = useAdminResource('/analytics', {
    pollMs: 10000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const totals = data?.totals || data?.summary || {};
  const totalBookings = totals.total ?? totals.total_bookings ?? data?.total_bookings ?? 0;
  const confirmed = totals.confirmed ?? data?.confirmed ?? 0;
  const failed = (totals.cancelled ?? 0) + (totals.expired ?? 0) + (totals.failed ?? 0);
  const successRate =
    totals.confirmation_rate ??
    totals.success_rate ??
    data?.success_rate ??
    (totalBookings > 0 ? (confirmed / totalBookings) * 100 : 0);

  const rawSeries = Array.isArray(data?.bookings_over_time)
    ? data.bookings_over_time
    : Array.isArray(data?.timeseries)
      ? data.timeseries
      : [];

  const timeSeries = rawSeries.map((pt) => ({
    label: pt.timestamp || pt.label || pt.bucket || pt.date || pt.time || '—',
    confirmed: Number(pt.confirmed || 0),
    pending: Number(pt.pending || 0),
    failed: Number(pt.cancelled || 0) + Number(pt.expired || 0) + Number(pt.failed || 0),
  }));

  const domainPerf = Array.isArray(data?.domain_performance)
    ? data.domain_performance
    : Object.entries(data?.domains || {}).map(([domain, v]) => ({ domain, ...v }));

  const typeDist = Array.isArray(data?.booking_type_distribution)
    ? data.booking_type_distribution
    : Object.entries(data?.by_type || {}).map(([booking_type, count]) => ({
        booking_type,
        count: typeof count === 'object' ? count.total ?? count.count ?? 0 : count,
      }));

  return (
    <div className="space-y-5">
      <ErrorBanner error={error} />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <StatCard label="Total Requests / Bookings" value={fmtNumber(totalBookings)} />
        <StatCard label="Success (Confirmed)" value={fmtNumber(confirmed)} tone="emerald" />
        <StatCard label="Failure (Cancelled/Expired)" value={fmtNumber(failed)} tone="rose" />
        <StatCard
          label="Conversion Rate"
          value={fmtPercent(successRate)}
          tone="blue"
          sublabel={totals.total_revenue != null ? `Verified rev: ${fmtCurrency(totals.total_revenue)}` : undefined}
        />
      </div>

      <Panel title="Bookings Over Time" subtitle="Chronological confirmed vs pending vs cancelled/expired counts from database">
        <SvgTimeSeriesChart
          data={timeSeries}
          height={250}
          series={[
            { key: 'confirmed', label: 'Confirmed', color: '#059669' },
            { key: 'pending', label: 'Pending', color: '#D97706' },
            { key: 'failed', label: 'Cancelled / Expired', color: '#E11D48' },
          ]}
          emptyText={loading ? 'Aggregating bookings...' : 'No booking activity recorded yet'}
        />
      </Panel>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Panel title="Domain Performance" subtitle="Confirmed reservations and failure counts by domain">
          <SvgBarList
            items={domainPerf.map((d) => ({
              key: d.domain || d.domain_name,
              label: d.display_name || d.domain || d.domain_name,
              value: Number(d.confirmed ?? d.total ?? 0),
              sublabel: `${d.total ?? 0} total · ${d.cancelled ?? 0} cancelled`,
              color: '#059669',
            }))}
            emptyText="No domain metrics available"
          />
        </Panel>

        <Panel title="Booking-Type Strategy Distribution" subtitle="Volume across seat, capacity, slot, resource, and inventory engines">
          <div className="space-y-3">
            {typeDist.length === 0 ? (
              <div className="py-8 text-center text-xs text-slate-400">No strategy distribution data available</div>
            ) : (
              typeDist.map((item) => {
                const max = Math.max(...typeDist.map((t) => Number(t.count ?? t.total ?? 0)), 1);
                const val = Number(item.count ?? item.total ?? 0);
                const pct = Math.round((val / max) * 100);
                return (
                  <div key={item.booking_type || item.type} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <StatusBadge status={item.booking_type || item.type} />
                      <span className="font-semibold text-slate-900 tabular-nums">{fmtNumber(val)}</span>
                    </div>
                    <div className="h-2 bg-slate-100 rounded-sm overflow-hidden">
                      <div className="h-full bg-indigo-600 rounded-sm" style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </Panel>
      </div>
    </div>
  );
}
