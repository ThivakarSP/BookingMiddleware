import React, { useEffect, useMemo, useState } from 'react';
import { domainsApi } from '../api/client';
import { Link } from '../router';
import { BookingTypeBadge } from '../components/StatusBadge';
import { IconArrowRight, IconSearch } from '../components/Icons';

const TYPE_FILTERS = [
  { id: 'all', label: 'All Experiences' },
  { id: 'seat_based', label: 'Seat Map' },
  { id: 'capacity_based', label: 'Capacity Zone' },
  { id: 'slot_based', label: 'Time Slots' },
  { id: 'resource_based', label: 'Resource Stay' },
  { id: 'inventory_based', label: 'Ticket Tiers' },
];

export function ExplorePage() {
  const [domains, setDomains] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('all');

  useEffect(() => {
    let active = true;
    domainsApi
      .list()
      .then((list) => {
        if (active) setDomains(list);
      })
      .catch((err) => {
        if (active) setError(err.message || 'Failed to load domains');
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return domains.filter((dom) => {
      const bType = dom.booking_type || '';
      if (typeFilter !== 'all' && bType !== typeFilter) return false;
      if (!q) return true;
      const hay = [
        dom.domain_name,
        dom.display_name,
        dom.description,
        dom.category,
        dom.unit_type,
        bType,
      ]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return hay.includes(q);
    });
  }, [domains, search, typeFilter]);

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-8">
      <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-[#0F172A] tracking-tight">
            Explore Booking Experiences
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Select a domain to enter its strategy-specific live availability workspace.
          </p>
        </div>

        <div className="relative w-full md:w-80">
          <IconSearch className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search venues, appointments, stays..."
            className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-200 bg-white text-sm placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
          />
        </div>
      </div>

      {/* Filter pills */}
      <div className="flex flex-wrap items-center gap-2">
        {TYPE_FILTERS.map((f) => {
          const active = typeFilter === f.id;
          return (
            <button
              key={f.id}
              type="button"
              onClick={() => setTypeFilter(f.id)}
              className={`px-3.5 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                active
                  ? 'bg-[#0F172A] text-white border-[#0F172A]'
                  : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
              }`}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {[1, 2, 3, 4, 5].map((i) => (
            <div key={i} className="h-48 rounded-xl bg-white border border-slate-200 p-5 animate-pulse" />
          ))}
        </div>
      ) : error ? (
        <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-sm text-rose-700">
          {error}
        </div>
      ) : filtered.length === 0 ? (
        <div className="p-12 rounded-xl bg-white border border-slate-200 text-center space-y-2">
          <p className="text-sm font-medium text-[#0F172A]">No matching domains found</p>
          <p className="text-xs text-slate-500">
            Try clearing your search or switching the booking type filter.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
          {filtered.map((dom) => {
            const name = dom.domain_name || dom.name;
            const currency = dom.pricing?.currency || 'USD';
            const basePrice = dom.pricing?.base_price;
            return (
              <div
                key={name}
                className="bg-white rounded-xl border border-slate-200 p-5 flex flex-col justify-between hover:border-slate-300 transition-colors"
              >
                <div>
                  <div className="flex items-center justify-between gap-2 mb-3">
                    <BookingTypeBadge type={dom.booking_type} />
                    {dom.payment_required && (
                      <span className="text-[11px] font-medium px-2 py-0.5 rounded bg-slate-100 text-slate-600">
                        Checkout Required
                      </span>
                    )}
                  </div>

                  <h2 className="text-base font-semibold text-[#0F172A]">
                    {dom.display_name || name}
                  </h2>
                  <p className="text-xs font-mono text-slate-400 mt-0.5">{name}</p>
                  <p className="mt-2.5 text-sm text-slate-600">
                    {dom.description || `Book ${dom.unit_type || 'resources'} with real-time locking.`}
                  </p>

                  <div className="mt-4 grid grid-cols-2 gap-2 text-xs bg-[#F8FAFC] border border-slate-200/80 rounded-lg p-3">
                    <div>
                      <span className="text-slate-500 block">Hold Window</span>
                      <span className="font-mono font-medium text-[#0F172A] tabular-nums">
                        {dom.hold_duration_secs || 120}s
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-500 block">Starting From</span>
                      <span className="font-mono font-medium text-[#0F172A] tabular-nums">
                        {basePrice ? `${currency} ${Number(basePrice).toFixed(2)}` : 'Variable'}
                      </span>
                    </div>
                  </div>
                </div>

                <Link
                  to={`/book/${encodeURIComponent(name)}`}
                  className="mt-5 w-full inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-sm font-medium transition-colors"
                >
                  <span>Open Workspace</span>
                  <IconArrowRight className="w-4 h-4" />
                </Link>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
