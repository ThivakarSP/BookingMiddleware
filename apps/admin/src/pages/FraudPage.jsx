import { useState } from 'react';
import { adminClient } from '../api/adminClient';
import { DataTable } from '../components/ui/DataTable';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { StatCard } from '../components/ui/StatCard';
import { StatusBadge } from '../components/ui/StatusBadge';
import { useAdminResource } from '../hooks/useAdminResource';
import { fmtDateTime, fmtNumber, shortId } from '../utils/format';

export function FraudPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error, refresh } = useAdminResource('/fraud', {
    pollMs: 5000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [blacklistInput, setBlacklistInput] = useState('');
  const [blacklistReason, setBlacklistReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionErr, setActionErr] = useState('');
  const [actionMsg, setActionMsg] = useState('');

  const fraudScores = Array.isArray(data?.fraud_scores) ? data.fraud_scores : [];
  const alerts = Array.isArray(data?.anomaly_alerts) ? data.anomaly_alerts : Array.isArray(data?.alerts) ? data.alerts : [];
  const blacklist = Array.isArray(data?.blacklisted_users) ? data.blacklisted_users : [];
  const thresholds = data?.thresholds || {};

  const blockedCount = fraudScores.filter((f) => f.pre_filter_result === 'block').length;
  const flaggedCount = fraudScores.filter((f) => f.pre_filter_result === 'flag').length;

  const handleAck = async (alertId) => {
    setBusy(true);
    setActionErr('');
    try {
      await adminClient.post(`/fraud/alerts/${alertId}/ack`, {});
      setActionMsg(`Acknowledged anomaly alert ${shortId(alertId)}.`);
      refresh();
    } catch (err) {
      setActionErr(err?.message || 'Failed to acknowledge alert');
    } finally {
      setBusy(false);
    }
  };

  const handleBlacklist = async (userId, action) => {
    if (!userId.trim()) return;
    setBusy(true);
    setActionErr('');
    try {
      await adminClient.post('/fraud/blacklist', {
        user_id: userId.trim(),
        action,
        reason: blacklistReason.trim() || undefined,
      });
      setActionMsg(action === 'add' ? `Blacklisted "${userId.trim()}".` : `Removed "${userId.trim()}" from blacklist.`);
      if (action === 'add') {
        setBlacklistInput('');
        setBlacklistReason('');
      }
      refresh();
    } catch (err) {
      setActionErr(err?.message || 'Failed to update blacklist');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <ErrorBanner error={error || actionErr} onDismiss={() => setActionErr('')} />
      <SuccessBanner message={actionMsg} onDismiss={() => setActionMsg('')} />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3.5">
        <StatCard label="Fraud Evaluations" value={fmtNumber(fraudScores.length)} />
        <StatCard label="Stage 1 Blocked" value={fmtNumber(blockedCount)} tone="rose" sublabel="Pre-filter reject (403)" />
        <StatCard label="Rule Flags" value={fmtNumber(flaggedCount)} tone="amber" sublabel={`RF auto-cancel ≥ ${thresholds.auto_cancel_threshold ?? 0.75}`} />
        <StatCard label="Anomaly Alerts" value={fmtNumber(alerts.length)} tone={alerts.length > 0 ? 'amber' : 'emerald'} />
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-5">
        <Panel className="xl:col-span-2" title="Anomaly Alerts (μ+3σ Rolling Detector)" subtitle="Acknowledge verified spikes or investigate affected domains">
          {alerts.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">No anomaly alerts recorded.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {alerts.map((a) => {
                const acked = Boolean(a.acknowledged || a.details?.acknowledged);
                return (
                  <div key={a.id} className="py-3 first:pt-0 last:pb-0 flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge status={a.severity} />
                        <span className="text-xs font-semibold text-slate-900">{a.anomaly_type}</span>
                        <span className="text-[11px] font-mono text-slate-500">{a.scope}</span>
                        {acked && <StatusBadge status="acknowledged" />}
                      </div>
                      {a.details && (
                        <div className="mt-1.5 text-[11px] font-mono text-slate-600 break-all">
                          {typeof a.details === 'string' ? a.details : JSON.stringify(a.details)}
                        </div>
                      )}
                      <div className="mt-1 text-[11px] text-slate-400 tabular-nums">{fmtDateTime(a.detected_at)}</div>
                    </div>
                    {!acked && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleAck(a.id)}
                        className="px-2.5 py-1 rounded border border-[#E2E8F0] bg-white text-xs font-medium text-slate-700 hover:bg-slate-50 shrink-0 disabled:opacity-50"
                      >
                        Acknowledge
                      </button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </Panel>

        <Panel title="Blacklist Management" subtitle="Sync Stage 1 pre-filter block list">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleBlacklist(blacklistInput, 'add');
            }}
            className="space-y-2.5 text-xs mb-4"
          >
            <input
              type="text"
              value={blacklistInput}
              onChange={(e) => setBlacklistInput(e.target.value)}
              placeholder="User ID or email to block..."
              className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md"
            />
            <input
              type="text"
              value={blacklistReason}
              onChange={(e) => setBlacklistReason(e.target.value)}
              placeholder="Reason (optional)"
              className="w-full px-3 py-1.5 border border-[#E2E8F0] rounded-md"
            />
            <button
              type="submit"
              disabled={busy || !blacklistInput.trim()}
              className="w-full py-1.5 px-3 rounded-md bg-rose-600 hover:bg-rose-700 text-white font-medium disabled:opacity-50"
            >
              Blacklist User
            </button>
          </form>

          <div className="border-t border-[#E2E8F0] pt-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 mb-2">
              Blocked Identifiers ({blacklist.length})
            </div>
            {blacklist.length === 0 ? (
              <div className="text-xs text-slate-400">No blacklisted users.</div>
            ) : (
              <div className="space-y-1.5">
                {blacklist.map((u) => (
                  <div key={u} className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded bg-slate-50 border border-[#E2E8F0] text-xs">
                    <span className="font-mono text-slate-800 truncate">{u}</span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleBlacklist(u, 'remove')}
                      className="text-[11px] text-rose-600 hover:text-rose-800 font-medium shrink-0"
                    >
                      Unblock
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>
        </Panel>
      </div>

      <Panel title="Fraud Scoring Pipeline Log" subtitle="Rules, Random Forest and Gemini decisions" bodyClassName="p-0">
        <DataTable
          columns={[
            {
              key: 'booking_id',
              header: 'Booking',
              render: (r) => <span className="font-mono text-xs text-slate-600">{shortId(r.booking_id)}</span>,
            },
            {
              key: 'pre_filter_result',
              header: 'Stage 1',
              sortable: true,
              render: (r) => <StatusBadge status={r.pre_filter_result} />,
            },
            {
              key: 'ml_score', header: 'Random Forest', render: (r) => r.ml_score?.toFixed(3) ?? '—',
            },
            { key: 'scoring_stage', header: 'Decision stage' },
            {
              key: 'llm_score',
              header: 'LLM Score',
              align: 'right',
              sortable: true,
              render: (r) =>
                r.llm_score != null ? (
                  <span className={`font-semibold tabular-nums ${r.llm_score >= 0.8 ? 'text-rose-600' : r.llm_score >= 0.5 ? 'text-amber-600' : 'text-emerald-600'}`}>
                    {Number(r.llm_score).toFixed(2)}
                  </span>
                ) : (
                  '—'
                ),
            },
            {
              key: 'llm_reasoning',
              header: 'Reasoning',
              render: (r) => <span className="text-xs text-slate-600">{r.llm_reasoning || '—'}</span>,
            },
            {
              key: 'created_at',
              header: 'Evaluated',
              sortable: true,
              render: (r) => <span className="text-xs text-slate-500 tabular-nums">{fmtDateTime(r.scored_at || r.created_at)}</span>,
            },
          ]}
          rows={fraudScores}
          loading={loading}
          emptyText="No fraud scores recorded"
        />
      </Panel>
    </div>
  );
}
