import React, { useState } from 'react';
import { bookingsApi } from '../api/client';
import { CountdownTimer } from './CountdownTimer';
import { StatusBadge } from './StatusBadge';
import { IconCheck, IconClose, IconCreditCard, IconShield } from './Icons';

export function PaymentDrawer({
  booking,
  domainConfig,
  onClose,
  onSuccess,
  onCancelled,
  onExpired,
}) {
  const [cardholder, setCardholder] = useState('Customer Demo');
  const [cardLast4, setCardLast4] = useState('4242');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  if (!booking) return null;

  const batchBookings =
    Array.isArray(booking.batch_bookings) && booking.batch_bookings.length > 0
      ? booking.batch_bookings
      : Array.isArray(booking.bookings) && booking.bookings.length > 0
      ? booking.bookings
      : [booking];

  const paymentRequired = Boolean(
    domainConfig?.payment_required ?? booking.payment_required ?? false
  );
  const unitPrice = Number(
    booking.unit_price ??
      booking.price ??
      domainConfig?.pricing?.base_price ??
      domainConfig?.pricing?.default ??
      0
  );
  const quantity =
    batchBookings.length > 1
      ? batchBookings.length
      : Number(booking.quantity || 1);
  const totalAmount =
    booking.total_amount !== undefined && booking.total_amount !== null
      ? Number(booking.total_amount)
      : batchBookings.length > 1
      ? batchBookings.reduce((sum, b) => sum + Number(b.amount ?? unitPrice), 0)
      : booking.amount !== undefined && booking.amount !== null
      ? Number(booking.amount)
      : unitPrice * quantity;
  const currency = booking.currency || domainConfig?.pricing?.currency || 'USD';

  const handlePayOrConfirm = async (e) => {
    e.preventDefault();
    setError('');
    setSubmitting(true);
    try {
      const results = await Promise.all(
        batchBookings.map((b) => {
          const bid = b.id || b.booking_id;
          const itemAmount =
            b.amount !== undefined && b.amount !== null
              ? Number(b.amount)
              : totalAmount / batchBookings.length;
          if (paymentRequired) {
            return bookingsApi.pay(bid, {
              amount: itemAmount > 0 ? itemAmount : 25.0,
              currency,
              payment_method: 'card',
              card_last4: cardLast4,
            });
          }
          return bookingsApi.commit(bid);
        })
      );
      const primary = results[0];
      if (results.length > 1) {
        primary.batch_bookings = results;
        primary.resource_id = results.map((r) => r.resource_id).join(', ');
      }
      onSuccess(primary);
    } catch (err) {
      setError(err.message || 'Could not confirm booking.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleCancel = async () => {
    setError('');
    setSubmitting(true);
    try {
      const results = await Promise.all(
        batchBookings.map((b) => bookingsApi.cancel(b.id || b.booking_id))
      );
      if (onCancelled) onCancelled(results[0]);
    } catch (err) {
      setError(err.message || 'Could not cancel hold.');
    } finally {
      setSubmitting(false);
    }
  };

  const bookingId = booking.id || booking.booking_id;
  const resourceLabel =
    batchBookings.length > 1
      ? batchBookings.map((b) => b.resource_id).join(', ')
      : booking.resource_id;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/35">
      <div className="w-full max-w-md bg-white h-full border-l border-slate-200 shadow-2xl flex flex-col">
        <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-[#0F172A]">
              {paymentRequired ? 'Complete Payment & Confirm' : 'Confirm Reservation Hold'}
            </h2>
            <p className="text-xs text-slate-500 font-mono mt-0.5 truncate max-w-[260px]">
              ID: {bookingId}
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close checkout drawer"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
          >
            <IconClose className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handlePayOrConfirm} className="flex-1 overflow-y-auto p-6 space-y-5">
          <div className="flex items-center justify-between gap-2">
            <StatusBadge status={booking.status} />
            {booking.hold_expires_at && booking.status === 'pending' && (
              <CountdownTimer expiresAt={booking.hold_expires_at} onExpire={onExpired} compact />
            )}
          </div>

          <div className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-4 space-y-2.5 text-sm">
            <div className="flex justify-between">
              <span className="text-slate-500">Domain</span>
              <span className="font-medium text-[#0F172A]">
                {domainConfig?.display_name || booking.domain}
              </span>
            </div>
            <div className="flex justify-between gap-4">
              <span className="text-slate-500 shrink-0">Resource</span>
              <span className="font-mono font-medium text-[#0F172A] text-right">{resourceLabel}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-slate-500">Quantity</span>
              <span className="font-mono font-medium text-[#0F172A] tabular-nums">{quantity}</span>
            </div>
            {booking.extra_data?.start_date && booking.extra_data?.end_date && (
              <div className="flex justify-between">
                <span className="text-slate-500">Dates</span>
                <span className="font-mono text-xs text-[#0F172A] tabular-nums">
                  {booking.extra_data.start_date} → {booking.extra_data.end_date}
                </span>
              </div>
            )}
            {booking.extra_data?.provider && (
              <div className="flex justify-between">
                <span className="text-slate-500">Provider</span>
                <span className="font-medium text-[#0F172A]">{booking.extra_data.provider}</span>
              </div>
            )}
            {totalAmount > 0 && (
              <div className="pt-2.5 border-t border-slate-200 flex justify-between items-baseline">
                <span className="font-medium text-slate-700">Total Due</span>
                <span className="text-lg font-semibold text-[#0F172A] tabular-nums">
                  {currency} {totalAmount.toFixed(2)}
                </span>
              </div>
            )}
          </div>

          {paymentRequired && (
            <div className="space-y-4">
              <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <IconCreditCard className="w-4 h-4 text-slate-400" />
                <span>Payment Verification</span>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">
                  Cardholder Name
                </label>
                <input
                  type="text"
                  required
                  value={cardholder}
                  onChange={(e) => setCardholder(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">
                    Card Number (Demo)
                  </label>
                  <input
                    type="text"
                    required
                    value={`•••• •••• •••• ${cardLast4}`}
                    onChange={(e) => {
                      const digits = e.target.value.replace(/\D/g, '').slice(-4);
                      setCardLast4(digits || '4242');
                    }}
                    className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm font-mono tabular-nums focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-700 mb-1">Expiry / CVC</label>
                  <input
                    type="text"
                    readOnly
                    value="12/29 · 842"
                    className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-slate-50 text-sm font-mono text-slate-600 tabular-nums"
                  />
                </div>
              </div>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
              {error}
            </div>
          )}

          <div className="flex items-start gap-2 text-xs text-slate-500 pt-1">
            <IconShield className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
            <span>
              Protected by idempotent transaction locks. Submitting twice will never double-charge or double-book.
            </span>
          </div>

          <div className="pt-2 space-y-2.5">
            <button
              type="submit"
              disabled={submitting || booking.status !== 'pending'}
              className="w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-sm font-medium transition-colors"
            >
              <IconCheck className="w-4 h-4" />
              <span>
                {submitting
                  ? 'Processing...'
                  : paymentRequired
                  ? `Pay ${totalAmount > 0 ? `${currency} ${totalAmount.toFixed(2)}` : ''} & Confirm`
                  : 'Confirm Reservation'}
              </span>
            </button>

            <button
              type="button"
              disabled={submitting || booking.status !== 'pending'}
              onClick={handleCancel}
              className="w-full px-4 py-2 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 disabled:opacity-50 text-sm font-medium transition-colors"
            >
              Release Hold & Cancel
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
