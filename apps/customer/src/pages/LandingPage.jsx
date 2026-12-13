import React, { useEffect, useState } from 'react';
import { domainsApi } from '../api/client';
import { Link } from '../router';
import { BookingTypeBadge } from '../components/StatusBadge';
import {
  IconArrowRight,
  IconBolt,
  IconClock,
  IconLayers,
  IconShield,
} from '../components/Icons';

const PILLARS = [
  {
    icon: IconBolt,
    title: 'AIMD Adaptive Rate Limiting',
    body: 'Dynamically shapes traffic across global, domain, IP, and user scopes based on real-time latency and queue pressure.',
  },
  {
    icon: IconLayers,
    title: 'RabbitMQ Surge Queueing',
    body: 'Absorbs sudden ticket and reservation spikes into ordered queues so legitimate customers wait cleanly instead of hitting 503s.',
  },
  {
    icon: IconClock,
    title: 'Atomic Locks & Timed Holds',
    body: 'Database row-level locks prevent double-booking across seats, slots, zones, rooms, and SKU tiers with deterministic hold TTLs.',
  },
  {
    icon: IconShield,
    title: 'Idempotent Checkout & Fraud Guard',
    body: 'Every reservation mutation carries an Idempotency-Key alongside real-time pre-filtering and anomaly detection.',
  },
];

export function LandingPage() {
  const [domains, setDomains] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    domainsApi
      .list()
      .then((list) => {
        if (active) setDomains(list);
      })
      .catch((err) => {
        if (active) setError(err.message || 'Unable to load live domains');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <div className="space-y-16 pb-20">
      {/* Hero */}
      <section className="bg-white border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-16 sm:py-20">
          <div className="max-w-3xl">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-xs font-medium mb-6">
              <span className="w-1.5 h-1.5 rounded-full bg-[#2563EB]" />
              <span>Concurrency-Safe Booking Infrastructure</span>
            </div>
            <h1 className="text-3xl sm:text-5xl font-semibold tracking-tight text-[#0F172A] leading-[1.12]">
              High-concurrency reservations, built for zero double-bookings.
            </h1>
            <p className="mt-5 text-base sm:text-lg text-slate-600 leading-relaxed max-w-2xl">
              Reserve stadium seats, timed appointments, hotel stays, capacity passes, and limited ticket tiers on a unified middleware engine with deterministic holds and real-time availability.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link
                to="/explore"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-sm font-medium transition-colors"
              >
                <span>Explore Live Domains</span>
                <IconArrowRight className="w-4 h-4" />
              </Link>
              <Link
                to="/my-bookings"
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-sm font-medium transition-colors"
              >
                <span>View My Bookings</span>
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Live Domains Summary */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-end justify-between gap-4 mb-6">
          <div>
            <h2 className="text-xl font-semibold text-[#0F172A] tracking-tight">
              Live Booking Domains
            </h2>
            <p className="text-sm text-slate-500 mt-1">
              Configured dynamically from backend domain policies and strategy adapters.
            </p>
          </div>
          <Link
            to="/explore"
            className="inline-flex items-center gap-1.5 text-sm font-medium text-[#2563EB] hover:text-[#1D4ED8]"
          >
            <span>Browse all & filter</span>
            <IconArrowRight className="w-4 h-4" />
          </Link>
        </div>

        {loading ? (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {[1, 2, 3].map((i) => (
              <div
                key={i}
                className="h-44 rounded-xl bg-white border border-slate-200 p-5 animate-pulse"
              >
                <div className="h-4 w-24 bg-slate-200 rounded mb-3" />
                <div className="h-5 w-44 bg-slate-200 rounded mb-2" />
                <div className="h-3 w-full bg-slate-100 rounded" />
              </div>
            ))}
          </div>
        ) : error ? (
          <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-700">
            {error}
          </div>
        ) : domains.length === 0 ? (
          <div className="p-8 rounded-xl bg-white border border-slate-200 text-center text-sm text-slate-500">
            No booking domains are currently active.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
            {domains.map((dom) => {
              const name = dom.domain_name || dom.name;
              const type = dom.booking_type || dom.unit_type;
              return (
                <Link
                  key={name}
                  to={`/book/${encodeURIComponent(name)}`}
                  className="group bg-white rounded-xl border border-slate-200 p-5 hover:border-[#2563EB] transition-colors flex flex-col justify-between"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 mb-3">
                      <BookingTypeBadge type={type} />
                      <span className="text-xs font-mono text-slate-400 tabular-nums">
                        {dom.hold_duration_secs || 120}s hold
                      </span>
                    </div>
                    <h3 className="text-base font-semibold text-[#0F172A] group-hover:text-[#2563EB] transition-colors">
                      {dom.display_name || name}
                    </h3>
                    <p className="mt-1.5 text-sm text-slate-600 line-clamp-2">
                      {dom.description || `Reserve ${dom.unit_type || 'resources'} in ${name}.`}
                    </p>
                  </div>

                  <div className="mt-5 pt-3.5 border-t border-slate-100 flex items-center justify-between text-xs">
                    <span className="text-slate-500 capitalize">
                      {dom.capacity_mode?.replace(/_/g, ' ') || 'strict'} mode
                    </span>
                    <span className="inline-flex items-center gap-1 font-medium text-[#2563EB]">
                      Reserve <IconArrowRight className="w-3.5 h-3.5" />
                    </span>
                  </div>
                </Link>
              );
            })}
          </div>
        )}
      </section>

      {/* Architecture Overview */}
      <section className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="bg-white rounded-2xl border border-slate-200 p-6 sm:p-10">
          <div className="max-w-2xl mb-8">
            <h2 className="text-xl font-semibold text-[#0F172A] tracking-tight">
              How the Concurrency Middleware Protects Every Booking
            </h2>
            <p className="text-sm text-slate-600 mt-1.5">
              Every customer action flows through a deterministic pipeline engineered to remain fast and fair under extreme contention.
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
            {PILLARS.map((item, idx) => {
              const Icon = item.icon;
              return (
                <div key={item.title} className="space-y-3">
                  <div className="flex items-center gap-2.5">
                    <span className="w-8 h-8 rounded-lg bg-slate-100 border border-slate-200 text-[#0F172A] flex items-center justify-center">
                      <Icon className="w-4 h-4" />
                    </span>
                    <span className="text-xs font-mono font-semibold text-slate-400 tabular-nums">
                      0{idx + 1}
                    </span>
                  </div>
                  <h3 className="text-sm font-semibold text-[#0F172A]">{item.title}</h3>
                  <p className="text-xs text-slate-600 leading-relaxed">{item.body}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>
    </div>
  );
}
