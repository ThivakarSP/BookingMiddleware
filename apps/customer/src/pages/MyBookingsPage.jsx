import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { bookingsApi, domainsApi, usersApi } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { Link } from '../router';
import { CountdownTimer } from '../components/CountdownTimer';
import { PaymentDrawer } from '../components/PaymentDrawer';
import { StatusBadge } from '../components/StatusBadge';
import { IconAlert, IconCalendar, IconClose, IconRefresh } from '../components/Icons';

export function MyBookingsPage() {
  const { isAuthenticated, loading: authLoading } = useAuth();
  const [bookings, setBookings] = useState([]);
  const [domainMap, setDomainMap] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState('all');

  const [drawerBooking, setDrawerBooking] = useState(null);
  const [rescheduleTarget, setRescheduleTarget] = useState(null);
  const [slotOptions, setSlotOptions] = useState([]);
  const [newSlotId, setNewSlotId] = useState('');
  const [busyId, setBusyId] = useState('');
  const [toast, setToast] = useState('');

  const loadData = useCallback(async () => {
    if (!isAuthenticated) {
      setBookings([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const [bookingsRes, domainsList] = await Promise.all([
        usersApi.getBookings(),
        domainsApi.list().catch(() => []),
      ]);
      const items = Array.isArray(bookingsRes) ? bookingsRes : bookingsRes?.bookings || [];
      setBookings(items);

      const dMap = {};
      for (const d of domainsList) {
        dMap[d.domain_name || d.name] = d;
      }
      setDomainMap(dMap);
    } catch (err) {
      setError(err.message || 'Unable to load bookings.');
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    if (!authLoading) {
      loadData();
    }
  }, [authLoading, isAuthenticated, loadData]);

  const filteredBookings = useMemo(() => {
    if (filter === 'all') return bookings;
    if (filter === 'closed') {
      return bookings.filter((b) => ['cancelled', 'expired'].includes((b.status || '').toLowerCase()));
    }
    return bookings.filter((b) => (b.status || '').toLowerCase() === filter);
  }, [bookings, filter]);

  const handleCancel = async (booking) => {
    const id = booking.id || booking.booking_id;
    setBusyId(id);
    setError('');
    try {
      await bookingsApi.cancel(id);
      setToast(`Cancelled booking ${String(id).slice(0, 8)}.`);
      await loadData();
    } catch (err) {
      setError(err.message || 'Could not cancel booking.');
    } finally {
      setBusyId('');
    }
  };

  const openReschedule = async (booking) => {
    setRescheduleTarget(booking);
    setNewSlotId('');
    setSlotOptions([]);
    try {
      const avail = await domainsApi.getAvailability(booking.domain);
      const open = (avail?.items || []).filter(
        (s) => (s.status || '').toLowerCase() === 'available' || Number(s.available) > 0
      );
      setSlotOptions(open);
      if (open.length > 0) setNewSlotId(open[0].resource_id || open[0].id);
    } catch {
      setSlotOptions([]);
    }
  };

  const submitReschedule = async (e) => {
    e.preventDefault();
    if (!rescheduleTarget || !newSlotId) return;
    const id = rescheduleTarget.id || rescheduleTarget.booking_id;
    setBusyId(id);
    setError('');
    try {
      await bookingsApi.reschedule(id, {
        new_resource_id: newSlotId,
        provider: rescheduleTarget.extra_data?.provider,
      });
      setRescheduleTarget(null);
      setToast(`Rescheduled booking to ${newSlotId}.`);
      await loadData();
    } catch (err) {
      setError(err.message || 'Could not reschedule booking.');
    } finally {
      setBusyId('');
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[#0F172A] tracking-tight">My Bookings</h1>
          <p className="text-sm text-slate-600 mt-1">
            Track active reservation holds, complete payments, reschedule time slots, or cancel.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          {!isAuthenticated && (
            <Link
              to="/login?next=/my-bookings"
              className="px-3.5 py-2 rounded-lg border border-blue-200 bg-blue-50 text-xs font-medium text-blue-700 hover:bg-blue-100"
            >
              Sign in to sync account
            </Link>
          )}
          <button
            type="button"
            onClick={loadData}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700"
          >
            <IconRefresh className="w-3.5 h-3.5" />
            <span>Refresh</span>
          </button>
        </div>
      </div>

      {/* Filter Tabs */}
      <div className="flex flex-wrap items-center gap-2">
        {[
          { id: 'all', label: 'All' },
          { id: 'pending', label: 'Pending Holds' },
          { id: 'confirmed', label: 'Confirmed' },
          { id: 'closed', label: 'Cancelled / Expired' },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setFilter(tab.id)}
            className={`px-3.5 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
              filter === tab.id
                ? 'bg-[#0F172A] text-white border-[#0F172A]'
                : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {toast && (
        <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center justify-between">
          <span>{toast}</span>
          <button type="button" onClick={() => setToast('')} className="text-emerald-700">
            <IconClose className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-700 flex items-center gap-2">
          <IconAlert className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {authLoading || loading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 rounded-xl bg-white border border-slate-200 animate-pulse" />
          ))}
        </div>
      ) : !isAuthenticated ? (
        <div className="bg-white rounded-xl border border-slate-200 p-12 text-center space-y-3">
          <p className="text-base font-semibold text-[#0F172A]">Sign in to view your bookings</p>
          <p className="text-xs text-slate-500 max-w-md mx-auto">
            Your reservation holds, payment receipts, and rescheduling actions are tied to your customer account. Use the 1-click Demo Customer sign-in to test right away.
          </p>
          <div className="pt-1">
            <Link
              to="/login?next=/my-bookings"
              className="inline-flex items-center px-4 py-2 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium"
            >
              Sign in to My Bookings
            </Link>
          </div>
        </div>
      ) : filteredBookings.length === 0 ? (
        <div className="bg-white rounded-xl border border-slate-200 p-12 text-center space-y-3">
          <p className="text-sm font-medium text-[#0F172A]">No reservations found</p>
          <p className="text-xs text-slate-500">
            Explore live domains to place a hold on seats, slots, zones, or stays.
          </p>
          <Link
            to="/explore"
            className="inline-flex items-center px-4 py-2 rounded-lg bg-[#2563EB] text-white text-xs font-medium"
          >
            Explore Domains
          </Link>
        </div>
      ) : (
        <div className="bg-white rounded-xl border border-slate-200 divide-y divide-slate-200 overflow-hidden">
          {filteredBookings.map((b) => {
            const id = b.id || b.booking_id;
            const status = (b.status || '').toLowerCase();
            const domCfg = domainMap[b.domain];
            const isSlot = domCfg?.booking_type === 'slot_based' || b.domain === 'slot_booking';
            const canCancel =
              status === 'pending' ||
              (status === 'confirmed' && domCfg?.cancellation_rule !== 'strict_no_refunds');

            return (
              <div
                key={id}
                className="p-5 flex flex-col md:flex-row md:items-center justify-between gap-4 hover:bg-slate-50/60 transition-colors"
              >
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2.5">
                    <StatusBadge status={status} />
                    <span className="text-sm font-semibold text-[#0F172A]">
                      {domCfg?.display_name || b.domain}
                    </span>
                    <span className="font-mono text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                      {b.resource_id}
                    </span>
                    {(b.quantity || 1) > 1 && (
                      <span className="text-xs font-mono text-slate-500 tabular-nums">
                        × {b.quantity}
                      </span>
                    )}
                    {status === 'pending' && b.hold_expires_at && (
                      <CountdownTimer
                        expiresAt={b.hold_expires_at}
                        compact
                        onExpire={() => loadData()}
                      />
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-500">
                    <span className="font-mono">ID: {id}</span>
                    {b.extra_data?.start_date && b.extra_data?.end_date && (
                      <span className="font-mono tabular-nums">
                        Dates: {b.extra_data.start_date} → {b.extra_data.end_date}
                      </span>
                    )}
                    {b.extra_data?.provider && <span>Provider: {b.extra_data.provider}</span>}
                    {b.created_at && (
                      <span className="tabular-nums">
                        Created: {new Date(b.created_at).toLocaleString()}
                      </span>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {status === 'pending' && (
                    <button
                      type="button"
                      onClick={() => setDrawerBooking(b)}
                      className="px-3.5 py-1.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium"
                    >
                      {domCfg?.payment_required ? 'Pay & Confirm' : 'Confirm'}
                    </button>
                  )}

                  {isSlot && (status === 'pending' || status === 'confirmed') && (
                    <button
                      type="button"
                      onClick={() => openReschedule(b)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-medium text-slate-700"
                    >
                      <IconCalendar className="w-3.5 h-3.5" />
                      <span>Reschedule</span>
                    </button>
                  )}

                  {canCancel && (
                    <button
                      type="button"
                      disabled={busyId === id}
                      onClick={() => handleCancel(b)}
                      className="px-3 py-1.5 rounded-lg border border-rose-200 text-rose-700 hover:bg-rose-50 disabled:opacity-50 text-xs font-medium"
                    >
                      {busyId === id ? 'Cancelling...' : 'Cancel'}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Payment / Confirm Drawer */}
      {drawerBooking && (
        <PaymentDrawer
          booking={drawerBooking}
          domainConfig={domainMap[drawerBooking.domain]}
          onClose={() => setDrawerBooking(null)}
          onSuccess={() => {
            setDrawerBooking(null);
            setToast('Booking confirmed successfully.');
            loadData();
          }}
          onCancelled={() => {
            setDrawerBooking(null);
            setToast('Hold released and booking cancelled.');
            loadData();
          }}
          onExpired={() => {
            setDrawerBooking(null);
            loadData();
          }}
        />
      )}

      {/* Reschedule Modal */}
      {rescheduleTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 px-4">
          <div className="w-full max-w-md bg-white rounded-xl border border-slate-200 shadow-xl p-6">
            <div className="flex items-center justify-between mb-4">
              <div>
                <h3 className="text-base font-semibold text-[#0F172A]">Reschedule Time Slot</h3>
                <p className="text-xs text-slate-500 font-mono mt-0.5">
                  Current: {rescheduleTarget.resource_id}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setRescheduleTarget(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700"
              >
                <IconClose className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={submitReschedule} className="space-y-4">
              {slotOptions.length > 0 ? (
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1.5">
                    Select New Available Slot
                  </label>
                  <select
                    value={newSlotId}
                    onChange={(e) => setNewSlotId(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm font-mono"
                  >
                    {slotOptions.map((s) => {
                      const sid = s.resource_id || s.id;
                      return (
                        <option key={sid} value={sid}>
                          {sid} {s.provider ? `· ${s.provider}` : ''}
                        </option>
                      );
                    })}
                  </select>
                </div>
              ) : (
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1.5">
                    New Slot Resource ID
                  </label>
                  <input
                    type="text"
                    required
                    value={newSlotId}
                    onChange={(e) => setNewSlotId(e.target.value)}
                    placeholder="2026-12-20T14:00"
                    className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm font-mono"
                  />
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setRescheduleTarget(null)}
                  className="px-4 py-2 rounded-lg border border-slate-200 text-xs font-medium text-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!newSlotId || busyId === (rescheduleTarget.id || rescheduleTarget.booking_id)}
                  className="px-4 py-2 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium disabled:opacity-50"
                >
                  Confirm Reschedule
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
