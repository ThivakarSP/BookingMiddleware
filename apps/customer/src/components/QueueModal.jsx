import React, { useEffect, useState } from 'react';
import { bookingsApi } from '../api/client';
import { IconAlert, IconClock, IconClose } from './Icons';

export function QueueModal({ queueState, onResolved, onFailed, onClose }) {
  const [pollData, setPollData] = useState(queueState || null);
  const [elapsed, setElapsed] = useState(0);

  const messageId = queueState?.message_id || queueState?.queue_id;

  useEffect(() => {
    setPollData(queueState);
    setElapsed(0);
  }, [queueState]);

  useEffect(() => {
    if (!messageId) return undefined;

    let cancelled = false;
    const elapsedTimer = setInterval(() => {
      setElapsed((s) => s + 1);
    }, 1000);

    const poll = async () => {
      try {
        const res = await bookingsApi.pollQueue(messageId);
        if (cancelled) return;
        setPollData((prev) => ({ ...prev, ...res }));

        const status = (res.status || '').toLowerCase();
        if (status === 'completed' || status === 'confirmed' || status === 'pending') {
          const bookingId = res.booking_id || res.result?.booking_id;
          if (bookingId) {
            const booking = await bookingsApi.get(bookingId);
            if (!cancelled) onResolved(booking);
          } else if (res.booking) {
            if (!cancelled) onResolved(res.booking);
          }
          return;
        }
        if (status === 'failed' || status === 'rejected' || status === 'error') {
          if (!cancelled) onFailed(res.error || res.message || 'Queued booking could not be completed.');
          return;
        }
      } catch (err) {
        if (!cancelled && err.status >= 400 && err.status !== 404) {
          onFailed(err.message || 'Queue polling error.');
        }
      }
    };

    const pollTimer = setInterval(poll, 1000);
    poll();

    return () => {
      cancelled = true;
      clearInterval(elapsedTimer);
      clearInterval(pollTimer);
    };
  }, [messageId, onResolved, onFailed]);

  if (!queueState) return null;

  const status = (pollData?.status || 'queued').toLowerCase();
  const position = pollData?.queue_position ?? pollData?.position ?? null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 px-4">
      <div className="w-full max-w-md bg-white rounded-xl border border-slate-200 shadow-xl p-6">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-blue-50 border border-blue-200 text-blue-600 flex items-center justify-center">
              <IconClock className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-[#0F172A]">High-Demand Queue Active</h3>
              <p className="text-xs text-slate-500">Your request is serialized safely via RabbitMQ</p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close queue modal"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100"
          >
            <IconClose className="w-4 h-4" />
          </button>
        </div>

        <div className="mt-5 p-4 rounded-lg bg-[#F8FAFC] border border-slate-200 space-y-3">
          <div className="flex items-center justify-between text-sm">
            <span className="text-slate-600">Queue Status</span>
            <span className="inline-flex items-center gap-1.5 font-medium text-blue-700">
              <span className="w-2 h-2 rounded-full bg-blue-600 animate-pulse" />
              {status.toUpperCase()}
            </span>
          </div>

          {position !== null && (
            <div className="flex items-center justify-between text-sm">
              <span className="text-slate-600">Estimated Position</span>
              <span className="font-mono font-semibold text-[#0F172A] tabular-nums">#{position}</span>
            </div>
          )}

          <div className="flex items-center justify-between text-sm">
            <span className="text-slate-600">Message ID</span>
            <span className="font-mono text-xs text-slate-700 truncate max-w-[200px]">{messageId}</span>
          </div>

          <div className="flex items-center justify-between text-sm">
            <span className="text-slate-600">Wait Time</span>
            <span className="font-mono text-xs text-slate-700 tabular-nums">{elapsed}s</span>
          </div>
        </div>

        <div className="mt-4 flex items-start gap-2 text-xs text-slate-500">
          <IconAlert className="w-4 h-4 text-slate-400 shrink-0 mt-0.5" />
          <p>
            Please keep this window open. As soon as a worker processes your request, your temporary hold will begin automatically.
          </p>
        </div>
      </div>
    </div>
  );
}
