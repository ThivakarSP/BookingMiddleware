import { useEffect, useState } from 'react';
import { adminClient } from '../api/adminClient';
import { ErrorBanner, SuccessBanner } from '../components/ui/ErrorBanner';
import { Panel } from '../components/ui/Panel';
import { useAdminResource } from '../hooks/useAdminResource';

export function SettingsPage({ streamTick, streamStatus, onMeta }) {
  const { data, loading, error, refresh } = useAdminResource('/settings', {
    pollMs: 30000,
    streamTick,
    streamStatus,
    onMeta,
  });

  const [form, setForm] = useState({
    rate_limit_strategy: 'adaptive',
    fraud_cancel_threshold: 0.8,
    impossible_travel_threshold: 0.1,
    anomaly_min_volume: 10,
  });
  const [saving, setSaving] = useState(false);
  const [saveErr, setSaveErr] = useState('');
  const [saveMsg, setSaveMsg] = useState('');

  useEffect(() => {
    if (!data) return;
    setForm({
      rate_limit_strategy: data.rate_limit_strategy || 'adaptive',
      fraud_cancel_threshold: data.fraud_cancel_threshold ?? 0.8,
      impossible_travel_threshold: data.impossible_travel_threshold ?? 0.1,
      anomaly_min_volume: data.anomaly_min_volume ?? 10,
    });
  }, [data]);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setSaveErr('');
    setSaveMsg('');
    try {
      await adminClient.put('/settings', {
        rate_limit_strategy: form.rate_limit_strategy,
        fraud_cancel_threshold: Number(form.fraud_cancel_threshold),
        impossible_travel_threshold: Number(form.impossible_travel_threshold),
        anomaly_min_volume: Number(form.anomaly_min_volume),
      });
      setSaveMsg('Platform settings updated.');
      refresh();
    } catch (err) {
      setSaveErr(err?.message || 'Failed to update platform settings');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-5 max-w-3xl">
      <ErrorBanner error={error || saveErr} onDismiss={() => setSaveErr('')} />
      <SuccessBanner message={saveMsg} onDismiss={() => setSaveMsg('')} />

      <Panel
        title="Platform Runtime Settings"
        subtitle="Configure middleware rate limiting, fraud auto-cancel threshold, and anomaly sensitivity"
      >
        {loading && !data ? (
          <div className="py-8 text-center text-xs text-slate-500">Loading settings...</div>
        ) : (
          <form onSubmit={handleSave} className="space-y-4 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block font-medium text-slate-700 mb-1">Rate Limit Strategy</label>
                <select
                  value={form.rate_limit_strategy}
                  onChange={(e) => setForm({ ...form, rate_limit_strategy: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md bg-white"
                >
                  <option value="adaptive">adaptive (AIMD)</option>
                  <option value="static">static</option>
                </select>
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Fraud LLM Auto-Cancel Threshold (0–1)</label>
                <input
                  type="number"
                  min="0"
                  max="1"
                  step="0.05"
                  value={form.fraud_cancel_threshold}
                  onChange={(e) => setForm({ ...form, fraud_cancel_threshold: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Impossible Travel Threshold (mins/km)</label>
                <input
                  type="number"
                  min="0.01"
                  step="0.01"
                  value={form.impossible_travel_threshold}
                  onChange={(e) => setForm({ ...form, impossible_travel_threshold: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>

              <div>
                <label className="block font-medium text-slate-700 mb-1">Anomaly Detector Min Volume</label>
                <input
                  type="number"
                  min="1"
                  value={form.anomaly_min_volume}
                  onChange={(e) => setForm({ ...form, anomaly_min_volume: e.target.value })}
                  className="w-full px-3 py-2 border border-[#E2E8F0] rounded-md tabular-nums"
                />
              </div>
            </div>

            <div className="pt-2 flex justify-end">
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white font-medium disabled:opacity-50"
              >
                {saving ? 'Saving...' : 'Save Settings'}
              </button>
            </div>
          </form>
        )}
      </Panel>

      {data && (
        <Panel title="Environment & Middleware Metadata" subtitle="Active configuration snapshot">
          <pre className="p-3 rounded bg-slate-900 text-slate-100 text-[11px] font-mono overflow-x-auto">
            {JSON.stringify(data, null, 2)}
          </pre>
        </Panel>
      )}
    </div>
  );
}
