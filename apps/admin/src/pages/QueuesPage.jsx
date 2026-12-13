import { ErrorBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { SvgBarList } from '../components/ui/SvgCharts';
import { DataTable } from '../components/ui/DataTable';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtNumber, shortId } from '../utils/format';

export function QueuesPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error } = useAdminResource('/queue', {
    pollMs: 3000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const queuesObj = data?.queues || {};
  const queueList = Array.isArray(queuesObj)
    ? queuesObj
    : Object.entries(queuesObj).map(([name, val]) =>
        typeof val === 'object' ? { name, ...val } : { name, depth: Number(val || 0) }
      );

  const summary = data?.summary || data?.counts || {};
  const totalDepth =
    data?.total_depth ?? queueList.reduce((acc, q) => acc + Number(q.depth ?? q.waiting ?? 0), 0);
  const waiting = summary.waiting ?? summary.queued ?? totalDepth;
  const processing = summary.processing ?? 0;
  const completed = summary.completed ?? 0;
  const failed = summary.failed ?? summary.dead ?? 0;

  const recentMessages = Array.isArray(data?.recent_messages)
    ? data.recent_messages
    : Array.isArray(data?.messages)
      ? data.messages
      : [];

  const barItems = queueList.map((q) => {
    const depth = Number(q.depth ?? q.waiting ?? 0);
    return {
      key: q.name,
      label: q.name,
      value: depth,
      sublabel: q.dead ? `DLQ: ${q.dead}` : undefined,
      color: depth > 10 ? '#E11D48' : depth > 0 ? '#D97706' : '#059669',
    };
  });

  const msgColumns = [
    {
      key: 'message_id',
      header: 'Message ID',
      render: (r) => <span className="font-mono text-xs">{shortId(r.message_id || r.id, 12)}</span>,
    },
    { key: 'domain', header: 'Queue / Domain', render: (r) => <span className="font-mono text-xs">{r.domain || r.queue}</span> },
    { key: 'status', header: 'State', render: (r) => <StatusBadge status={r.status} /> },
    { key: 'booking_id', header: 'Booking ID', render: (r) => <span className="font-mono text-xs">{shortId(r.booking_id)}</span> },
    { key: 'error', header: 'Note / Error', render: (r) => <span className="text-xs text-slate-500">{r.error || r.detail || '—'}</span> },
  ];

  return (
    <div className="space-y-5">
      <ErrorBanner error={error} />

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3.5">
        <StatCard label="Total Depth" value={fmtNumber(totalDepth)} tone={totalDepth > 10 ? 'rose' : 'blue'} />
        <StatCard label="Waiting" value={fmtNumber(waiting)} tone="amber" />
        <StatCard label="Processing" value={fmtNumber(processing)} tone="blue" />
        <StatCard label="Completed" value={fmtNumber(completed)} tone="emerald" />
        <StatCard label="Failed / DLQ" value={fmtNumber(failed)} tone={failed > 0 ? 'rose' : 'default'} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <Panel title="RabbitMQ Queue Depths" subtitle="Overflow domain queues + async fraud_scoring queue">
          <SvgBarList items={barItems} unit="msgs" emptyText={loading ? 'Polling RabbitMQ...' : 'No queues reported'} />
        </Panel>

        <Panel title="Queue Worker Breakdown" subtitle="Per-queue status & dead-letter counts" bodyClassName="p-0">
          <DataTable
            columns={[
              { key: 'name', header: 'Queue', render: (r) => <span className="font-mono text-xs font-medium">{r.name}</span> },
              { key: 'depth', header: 'Depth', align: 'right', render: (r) => fmtNumber(r.depth ?? r.waiting ?? 0) },
              { key: 'consumers', header: 'Consumers', align: 'right', render: (r) => fmtNumber(r.consumers ?? r.workers ?? 0) },
              { key: 'dead', header: 'DLQ', align: 'right', render: (r) => fmtNumber(r.dead ?? r.failed ?? 0) },
            ]}
            rows={queueList}
            rowKey={(r) => r.name}
            loading={loading}
          />
        </Panel>
      </div>

      {recentMessages.length > 0 && (
        <Panel title="Recent Queued Requests" subtitle="Redis-tracked overflow & fraud job statuses" bodyClassName="p-0">
          <DataTable columns={msgColumns} rows={recentMessages} rowKey={(r, i) => r.message_id || r.id || i} />
        </Panel>
      )}
    </div>
  );
}
