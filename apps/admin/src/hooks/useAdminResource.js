import { useCallback, useEffect, useRef, useState } from 'react';
import { adminClient } from '../api/adminClient';

/**
 * Fetches an admin API endpoint, refreshes on SSE events or fallback polling.
 */
export function useAdminResource(
  path,
  { params = null, pollMs = 5000, enabled = true, streamTick = 0, streamStatus = 'fallback', onMeta = null } = {}
) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [lastUpdated, setLastUpdated] = useState(null);
  const mountedRef = useRef(true);

  const paramsKey = params ? JSON.stringify(params) : '';

  const load = useCallback(
    async (isBackground = false) => {
      if (!enabled || !path) return;
      if (!isBackground) setRefreshing(true);
      try {
        const parsedParams = paramsKey ? JSON.parse(paramsKey) : undefined;
        const result = await adminClient.get(path, parsedParams);
        if (mountedRef.current) {
          setData(result);
          setError('');
          setLastUpdated(Date.now());
        }
      } catch (err) {
        if (mountedRef.current) {
          setError(err?.message || 'Failed to load data');
        }
      } finally {
        if (mountedRef.current) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [path, paramsKey, enabled]
  );

  const refresh = useCallback(() => load(false), [load]);

  useEffect(() => {
    mountedRef.current = true;
    if (enabled && path) {
      setLoading(true);
      load(false);
    } else {
      setLoading(false);
    }
    return () => {
      mountedRef.current = false;
    };
  }, [load, enabled, path]);

  // Trigger refresh when SSE pushes an update
  useEffect(() => {
    if (streamTick > 0 && enabled) {
      load(true);
    }
  }, [streamTick, enabled, load]);

  // Fallback polling when SSE is unavailable or at slower interval
  useEffect(() => {
    if (!enabled || !pollMs) return undefined;
    const effectiveMs = streamStatus === 'live' ? Math.max(pollMs * 3, 15000) : pollMs;
    const timer = setInterval(() => {
      load(true);
    }, effectiveMs);
    return () => clearInterval(timer);
  }, [enabled, pollMs, streamStatus, load]);

  // Sync topbar metadata safely outside render
  useEffect(() => {
    onMeta?.({ refreshing, lastUpdated, refresh });
  }, [onMeta, refreshing, lastUpdated, refresh]);

  return { data, setData, loading, refreshing, error, lastUpdated, refresh };
}
