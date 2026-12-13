import React, { useCallback, useEffect, useRef, useState } from 'react';
import { bookingsApi, domainsApi } from '../api/client';
import { Link } from '../router';
import { CountdownTimer } from '../components/CountdownTimer';
import { PaymentDrawer } from '../components/PaymentDrawer';
import { QueueModal } from '../components/QueueModal';
import { BookingTypeBadge, StatusBadge } from '../components/StatusBadge';
import {
  CapacityBasedRenderer,
  InventoryBasedRenderer,
  ResourceBasedRenderer,
  SeatBasedRenderer,
  SlotBasedRenderer,
} from '../components/StrategyRenderers';
import {
  IconAlert,
  IconArrowLeft,
  IconCheck,
  IconRefresh,
  IconShield,
} from '../components/Icons';

export function BookingWorkspacePage({ domainName }) {
  const [domainConfig, setDomainConfig] = useState(null);
  const [availability, setAvailability] = useState(null);
  const [filters, setFilters] = useState(() => {
    const today = new Date().toISOString().slice(0, 10);
    const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
    return { date: today, start_date: today, end_date: tomorrow, provider: '' };
  });
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [streamMode, setStreamMode] = useState('connecting'); // 'sse' | 'polling' | 'connecting'

  const [selection, setSelection] = useState({
    resourceIds: [],
    items: [],
    quantity: 1,
    totalPrice: 0,
  });

  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState('');
  const [queueState, setQueueState] = useState(null);
  const [activeHold, setActiveHold] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [confirmedBooking, setConfirmedBooking] = useState(null);

  const filtersRef = useRef(filters);
  filtersRef.current = filters;

  const fetchAvailability = useCallback(
    async (activeFilters = filtersRef.current, activeConfig = domainConfig) => {
      if (!domainName) return;
      const bType = activeConfig?.booking_type || '';
      const query = {};
      if (bType === 'slot_based') {
        if (activeFilters.date) query.date = activeFilters.date;
        if (activeFilters.provider) query.provider = activeFilters.provider;
      } else if (bType === 'resource_based') {
        if (activeFilters.start_date) query.start_date = activeFilters.start_date;
        if (activeFilters.end_date) query.end_date = activeFilters.end_date;
      }
      const avail = await domainsApi.getAvailability(domainName, query);
      setAvailability(avail);
    },
    [domainName, domainConfig]
  );

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError('');
    setSelection({ resourceIds: [], items: [], quantity: 1, totalPrice: 0 });
    setActiveHold(null);
    setConfirmedBooking(null);
    setActionError('');

    (async () => {
      try {
        const cfg = await domainsApi.get(domainName);
        if (!active) return;
        setDomainConfig(cfg);
        const query = {};
        if (cfg.booking_type === 'slot_based') {
          query.date = filtersRef.current.date;
        } else if (cfg.booking_type === 'resource_based') {
          query.start_date = filtersRef.current.start_date;
          query.end_date = filtersRef.current.end_date;
        }
        const avail = await domainsApi.getAvailability(domainName, query);
        if (!active) return;
        setAvailability(avail);
      } catch (err) {
        if (active) setLoadError(err.message || `Could not load domain "${domainName}".`);
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, [domainName]);

  // Refetch availability when filters change for slot_based / resource_based
  const handleFilterChange = useCallback(
    async (nextFilters) => {
      setFilters(nextFilters);
      setSelection({ resourceIds: [], items: [], quantity: 1, totalPrice: 0 });
      try {
        await fetchAvailability(nextFilters, domainConfig);
      } catch {
        // ignore transient filter error
      }
    },
    [fetchAvailability, domainConfig]
  );

  // Live SSE availability stream with clean polling fallback
  useEffect(() => {
    if (!domainName || !domainConfig) return undefined;

    let closed = false;
    let pollInterval = null;
    let es = null;

    const startPolling = () => {
      if (closed || pollInterval) return;
      setStreamMode('polling');
      pollInterval = setInterval(() => {
        fetchAvailability().catch(() => {});
      }, 5000);
    };

    if (typeof EventSource !== 'undefined') {
      try {
        const qs = new URLSearchParams();
        if (domainConfig.booking_type === 'slot_based' && filters.date) {
          qs.set('date', filters.date);
        } else if (
          domainConfig.booking_type === 'resource_based' &&
          filters.start_date &&
          filters.end_date
        ) {
          qs.set('start_date', filters.start_date);
          qs.set('end_date', filters.end_date);
        }
        const suffix = qs.toString() ? `?${qs.toString()}` : '';
        es = new EventSource(
          `/api/v1/stream/availability/${encodeURIComponent(domainName)}${suffix}`
        );
        es.onopen = () => {
          if (!closed) setStreamMode('sse');
        };
        es.onmessage = (event) => {
          if (closed || !event?.data) return;
          try {
            const payload = JSON.parse(event.data);
            if (payload && (payload.items || payload.summary)) {
              setAvailability((prev) => ({ ...(prev || {}), ...payload }));
            }
          } catch {
            // ignore heartbeat/non-JSON comments
          }
        };
        es.onerror = () => {
          if (es) {
            es.close();
            es = null;
          }
          startPolling();
        };
      } catch {
        startPolling();
      }
    } else {
      startPolling();
    }

    return () => {
      closed = true;
      if (es) es.close();
      if (pollInterval) clearInterval(pollInterval);
    };
  }, [
    domainName,
    domainConfig,
    filters.date,
    filters.start_date,
    filters.end_date,
    fetchAvailability,
  ]);

  const handleCreateHold = async () => {
    if (!domainConfig || !selection.resourceIds.length) return;
    setActionError('');
    setSubmitting(true);

    const bType = domainConfig.booking_type;
    const payload = {
      domain: domainConfig.domain_name || domainName,
      resource_id: selection.resourceIds[0],
      quantity: selection.quantity || 1,
      extra_data: {},
    };

    if (bType === 'seat_based' && selection.resourceIds.length > 1) {
      payload.resource_ids = selection.resourceIds;
    }
    if (bType === 'slot_based') {
      if (selection.provider || filters.provider) {
        payload.provider = selection.provider || filters.provider;
        payload.extra_data.provider = payload.provider;
      }
      if (filters.date) {
        payload.extra_data.date = filters.date;
      }
    }
    if (bType === 'resource_based') {
      payload.start_date = selection.startDate || filters.start_date;
      payload.end_date = selection.endDate || filters.end_date;
      payload.extra_data.start_date = payload.start_date;
      payload.extra_data.end_date = payload.end_date;
    }

    try {
      const { status, data } = await bookingsApi.create(payload);
      if (status === 202 || data?.status === 'queued' || data?.message_id) {
        setQueueState(data);
        return;
      }

      const bookingObj = data?.bookings?.[0] ? { ...data.bookings[0], batch_bookings: data.bookings } : data;
      setActiveHold(bookingObj);
      setConfirmedBooking(null);
      if (bookingObj.status === 'confirmed') {
        setConfirmedBooking(bookingObj);
      } else {
        setDrawerOpen(true);
      }
      await fetchAvailability();
    } catch (err) {
      setActionError(err.message || 'Unable to reserve selection.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleQueueResolved = useCallback(
    async (booking) => {
      setQueueState(null);
      setActiveHold(booking);
      if (booking?.status === 'confirmed') {
        setConfirmedBooking(booking);
      } else {
        setDrawerOpen(true);
      }
      await fetchAvailability().catch(() => {});
    },
    [fetchAvailability]
  );

  const handleQueueFailed = useCallback((msg) => {
    setQueueState(null);
    setActionError(msg || 'Queued reservation failed.');
  }, []);

  if (loading) {
    return (
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 space-y-6">
        <div className="h-8 w-64 bg-slate-200 rounded animate-pulse" />
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 h-96 bg-white border border-slate-200 rounded-xl animate-pulse" />
          <div className="h-72 bg-white border border-slate-200 rounded-xl animate-pulse" />
        </div>
      </div>
    );
  }

  if (loadError || !domainConfig) {
    return (
      <div className="max-w-3xl mx-auto px-4 py-16">
        <div className="bg-white rounded-xl border border-slate-200 p-8 text-center space-y-4">
          <p className="text-base font-semibold text-[#0F172A]">Workspace Unavailable</p>
          <p className="text-sm text-rose-600">{loadError || 'Domain not found.'}</p>
          <Link
            to="/explore"
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#2563EB] text-white text-sm font-medium"
          >
            <IconArrowLeft className="w-4 h-4" />
            <span>Back to Explore</span>
          </Link>
        </div>
      </div>
    );
  }

  const bType = domainConfig.booking_type;
  const currency = domainConfig.pricing?.currency || 'USD';
  const summary = availability?.summary || {};

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link
            to="/explore"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-[#0F172A] mb-2"
          >
            <IconArrowLeft className="w-3.5 h-3.5" />
            <span>All Domains</span>
          </Link>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-2xl font-semibold text-[#0F172A] tracking-tight">
              {domainConfig.display_name || domainConfig.domain_name}
            </h1>
            <BookingTypeBadge type={bType} />
          </div>
          <p className="text-sm text-slate-600 mt-1">
            {domainConfig.description || `Live concurrency-safe workspace for ${domainName}.`}
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-medium ${
              streamMode === 'sse'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-700'
                : 'bg-slate-100 border-slate-200 text-slate-600'
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                streamMode === 'sse' ? 'bg-emerald-500 animate-pulse' : 'bg-slate-400'
              }`}
            />
            {streamMode === 'sse' ? 'Live SSE Stream' : 'Auto-Sync (5s)'}
          </span>
          <button
            type="button"
            onClick={() => fetchAvailability()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700"
          >
            <IconRefresh className="w-3.5 h-3.5" />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Confirmed Banner */}
      {confirmedBooking && (
        <div className="p-5 rounded-xl bg-emerald-50 border border-emerald-200 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="w-9 h-9 rounded-lg bg-emerald-600 text-white flex items-center justify-center shrink-0">
              <IconCheck className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-semibold text-emerald-950">Reservation Confirmed</h3>
              <p className="text-xs text-emerald-800 mt-0.5 font-mono">
                Booking ID: {confirmedBooking.id || confirmedBooking.booking_id} · Resource:{' '}
                {confirmedBooking.resource_id}
              </p>
            </div>
          </div>
          <Link
            to="/my-bookings"
            className="px-4 py-2 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-medium transition-colors"
          >
            View in My Bookings
          </Link>
        </div>
      )}

      {/* Active Pending Hold Banner */}
      {activeHold && activeHold.status === 'pending' && !confirmedBooking && (
        <div className="p-4 rounded-xl bg-amber-50 border border-amber-200 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <StatusBadge status="pending" label="Active Hold" />
            <div className="text-xs text-amber-950">
              <span className="font-medium">Resource {activeHold.resource_id}</span> is temporarily held for you.
            </div>
            {activeHold.hold_expires_at && (
              <CountdownTimer
                expiresAt={activeHold.hold_expires_at}
                compact
                onExpire={() => {
                  setActiveHold((prev) => (prev ? { ...prev, status: 'expired' } : null));
                  setDrawerOpen(false);
                  fetchAvailability().catch(() => {});
                }}
              />
            )}
          </div>
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            className="px-3.5 py-1.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium"
          >
            {domainConfig.payment_required ? 'Complete Payment' : 'Confirm Hold'}
          </button>
        </div>
      )}

      {/* Main Split Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 items-start">
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 sm:p-6 space-y-5">
          {/* Summary strip */}
          {summary && Object.keys(summary).length > 0 && (
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pb-4 border-b border-slate-100 text-xs">
              <div className="p-2.5 rounded-lg bg-[#F8FAFC] border border-slate-200/70">
                <span className="text-slate-500 block">Total Units</span>
                <span className="font-mono font-semibold text-[#0F172A] text-sm tabular-nums">
                  {summary.total ?? 0}
                </span>
              </div>
              <div className="p-2.5 rounded-lg bg-[#F8FAFC] border border-slate-200/70">
                <span className="text-slate-500 block">Available</span>
                <span className="font-mono font-semibold text-emerald-700 text-sm tabular-nums">
                  {summary.available ?? 0}
                </span>
              </div>
              <div className="p-2.5 rounded-lg bg-[#F8FAFC] border border-slate-200/70">
                <span className="text-slate-500 block">Held (Locked)</span>
                <span className="font-mono font-semibold text-amber-700 text-sm tabular-nums">
                  {summary.locked ?? 0}
                </span>
              </div>
              <div className="p-2.5 rounded-lg bg-[#F8FAFC] border border-slate-200/70">
                <span className="text-slate-500 block">Confirmed</span>
                <span className="font-mono font-semibold text-slate-700 text-sm tabular-nums">
                  {summary.confirmed ?? 0}
                </span>
              </div>
            </div>
          )}

          {bType === 'seat_based' && (
            <SeatBasedRenderer
              domainConfig={domainConfig}
              availability={availability}
              selection={selection}
              onSelect={setSelection}
            />
          )}
          {bType === 'capacity_based' && (
            <CapacityBasedRenderer
              domainConfig={domainConfig}
              availability={availability}
              selection={selection}
              onSelect={setSelection}
            />
          )}
          {bType === 'slot_based' && (
            <SlotBasedRenderer
              domainConfig={domainConfig}
              availability={availability}
              filters={filters}
              onFilterChange={handleFilterChange}
              selection={selection}
              onSelect={setSelection}
            />
          )}
          {bType === 'resource_based' && (
            <ResourceBasedRenderer
              domainConfig={domainConfig}
              availability={availability}
              filters={filters}
              onFilterChange={handleFilterChange}
              selection={selection}
              onSelect={setSelection}
            />
          )}
          {bType === 'inventory_based' && (
            <InventoryBasedRenderer
              domainConfig={domainConfig}
              availability={availability}
              selection={selection}
              onSelect={setSelection}
            />
          )}
        </div>

        {/* Right Summary Card */}
        <aside className="bg-white rounded-xl border border-slate-200 p-5 sm:p-6 space-y-5 lg:sticky lg:top-24">
          <div>
            <h2 className="text-base font-semibold text-[#0F172A]">Reservation Summary</h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Atomic lock hold window: {domainConfig.hold_duration_secs || 120}s
            </p>
          </div>

          {selection.resourceIds.length === 0 ? (
            <div className="p-4 rounded-lg bg-[#F8FAFC] border border-dashed border-slate-300 text-xs text-slate-500 text-center">
              Select a {domainConfig.unit_type?.replace(/_/g, ' ') || 'resource'} on the left to begin your hold.
            </div>
          ) : (
            <div className="space-y-3 text-sm">
              <div className="p-3.5 rounded-lg bg-[#F8FAFC] border border-slate-200 space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-xs text-slate-500">Selected</span>
                  <div className="flex flex-wrap justify-end gap-1">
                    {selection.resourceIds.map((id) => (
                      <span
                        key={id}
                        className="px-2 py-0.5 rounded bg-white border border-slate-200 font-mono text-xs font-medium text-[#0F172A]"
                      >
                        {id}
                      </span>
                    ))}
                  </div>
                </div>

                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-500">Quantity</span>
                  <span className="font-mono font-medium text-[#0F172A] tabular-nums">
                    {selection.quantity}
                  </span>
                </div>

                {selection.startDate && selection.endDate && (
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-500">Stay Dates</span>
                    <span className="font-mono text-[#0F172A] tabular-nums">
                      {selection.startDate} → {selection.endDate}
                    </span>
                  </div>
                )}

                {selection.provider && (
                  <div className="flex items-center justify-between text-xs">
                    <span className="text-slate-500">Provider</span>
                    <span className="font-medium text-[#0F172A]">{selection.provider}</span>
                  </div>
                )}

                {selection.totalPrice > 0 && (
                  <div className="pt-2 border-t border-slate-200 flex items-baseline justify-between">
                    <span className="text-xs font-medium text-slate-600">Estimated Total</span>
                    <span className="text-base font-semibold text-[#0F172A] tabular-nums">
                      {currency} {Number(selection.totalPrice).toFixed(2)}
                    </span>
                  </div>
                )}
              </div>
            </div>
          )}

          {actionError && (
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-start gap-2">
              <IconAlert className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{actionError}</span>
            </div>
          )}

          <button
            type="button"
            disabled={submitting || selection.resourceIds.length === 0}
            onClick={handleCreateHold}
            className="w-full py-2.5 px-4 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-45 text-white text-sm font-medium transition-colors"
          >
            {submitting ? 'Acquiring Lock...' : 'Reserve & Hold'}
          </button>

          <div className="pt-3 border-t border-slate-100 space-y-2 text-xs text-slate-500">
            <div className="flex items-center justify-between">
              <span>Cancellation Policy</span>
              <span className="font-medium text-slate-700 capitalize">
                {(domainConfig.cancellation_rule || 'allowed').replace(/_/g, ' ')}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>Checkout Flow</span>
              <span className="font-medium text-slate-700">
                {domainConfig.payment_required ? 'Payment Required' : 'Direct Confirm'}
              </span>
            </div>
            <div className="flex items-start gap-1.5 pt-1 text-[11px] text-slate-400">
              <IconShield className="w-3.5 h-3.5 shrink-0 mt-0.5 text-slate-400" />
              <span>Idempotency-Key attached automatically to prevent duplicate holds.</span>
            </div>
          </div>
        </aside>
      </div>

      <QueueModal
        queueState={queueState}
        onResolved={handleQueueResolved}
        onFailed={handleQueueFailed}
        onClose={() => setQueueState(null)}
      />

      {drawerOpen && activeHold && (
        <PaymentDrawer
          booking={activeHold}
          domainConfig={domainConfig}
          onClose={() => setDrawerOpen(false)}
          onSuccess={(updated) => {
            setDrawerOpen(false);
            setActiveHold(updated);
            setConfirmedBooking(updated);
            setSelection({ resourceIds: [], items: [], quantity: 1, totalPrice: 0 });
            fetchAvailability().catch(() => {});
          }}
          onCancelled={(updated) => {
            setDrawerOpen(false);
            setActiveHold(updated);
            fetchAvailability().catch(() => {});
          }}
          onExpired={() => {
            setDrawerOpen(false);
            setActiveHold((prev) => (prev ? { ...prev, status: 'expired' } : null));
            fetchAvailability().catch(() => {});
          }}
        />
      )}
    </div>
  );
}
