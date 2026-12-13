import { useState } from 'react';
import { Icon } from './Icons';
import { Link, useLocation } from '../utils/router';
import { useAdminAuth } from '../context/AdminAuthContext';

export const NAV_SECTIONS = [
  {
    label: 'Operations',
    items: [
      { path: '/admin/overview', label: 'Overview', icon: 'overview' },
      { path: '/admin/bookings-ops', label: 'Booking Ops', icon: 'bookings' },
      { path: '/admin/queues', label: 'Queues', icon: 'queues' },
      { path: '/admin/rate-limiter', label: 'Rate Limiter', icon: 'rateLimiter' },
    ],
  },
  {
    label: 'Domains & Inventory',
    items: [
      { path: '/admin/domains', label: 'Domains', icon: 'domains' },
      { path: '/admin/configs', label: 'Booking Configs', icon: 'configs' },
      { path: '/admin/capacity', label: 'Capacity & Stock', icon: 'capacity' },
      { path: '/admin/seats', label: 'Seat Layouts', icon: 'seats' },
      { path: '/admin/slots', label: 'Slots & Resources', icon: 'slots' },
    ],
  },
  {
    label: 'Telemetry & Security',
    items: [
      { path: '/admin/analytics', label: 'Analytics', icon: 'analytics' },
      { path: '/admin/fraud', label: 'Fraud & Anomalies', icon: 'fraud' },
      { path: '/admin/health', label: 'System Health', icon: 'health' },
      { path: '/admin/audit-logs', label: 'Audit Logs', icon: 'audit' },
    ],
  },
  {
    label: 'Administration',
    items: [
      { path: '/admin/users', label: 'Users', icon: 'users' },
      { path: '/admin/settings', label: 'Settings', icon: 'settings' },
    ],
  },
];

export function Layout({ title, subtitle, streamStatus, lastUpdated, onRefresh, refreshing, children }) {
  const { pathname } = useLocation();
  const { user, logout } = useAdminAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const streamPill = {
    live: { dot: 'bg-emerald-500', text: 'SSE Live', style: 'text-emerald-700 bg-emerald-50 border-emerald-200' },
    connecting: { dot: 'bg-blue-500', text: 'Connecting', style: 'text-blue-700 bg-blue-50 border-blue-200' },
    fallback: { dot: 'bg-amber-500', text: 'Polling (5s)', style: 'text-amber-700 bg-amber-50 border-amber-200' },
  }[streamStatus] || { dot: 'bg-slate-400', text: 'Standby', style: 'text-slate-600 bg-slate-100 border-slate-200' };

  const sidebarContent = (
    <div className="flex flex-col h-full bg-[#0F172A] text-slate-200 select-none">
      <div className="h-14 px-4 flex items-center justify-between border-b border-slate-800 shrink-0">
        <Link to="/admin/overview" className="flex items-center gap-2.5 min-w-0" onClick={() => setMobileOpen(false)}>
          <div className="w-7 h-7 rounded bg-blue-600 text-white flex items-center justify-center shrink-0">
            <Icon name="health" className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <div className="text-[13px] font-semibold text-white leading-tight truncate">Adaptive Booking</div>
            <div className="text-[10px] font-medium uppercase tracking-wider text-slate-400">Ops Console</div>
          </div>
        </Link>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="lg:hidden p-1 text-slate-400 hover:text-white"
          aria-label="Close navigation"
        >
          <Icon name="x" className="w-4 h-4" />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto sidebar-scroll px-3 py-4 space-y-5">
        {NAV_SECTIONS.map((section) => (
          <div key={section.label}>
            <div className="px-2.5 mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              {section.label}
            </div>
            <div className="space-y-0.5">
              {section.items.map((item) => {
                const active = pathname === item.path;
                return (
                  <Link
                    key={item.path}
                    to={item.path}
                    onClick={() => setMobileOpen(false)}
                    className={`flex items-center gap-2.5 px-2.5 py-2 rounded-md text-[13px] font-medium transition-colors ${
                      active
                        ? 'bg-slate-800 text-white'
                        : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/60'
                    }`}
                  >
                    <Icon name={item.icon} className={`w-4 h-4 shrink-0 ${active ? 'text-blue-400' : 'text-slate-400'}`} />
                    <span className="truncate">{item.label}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      <div className="p-3 border-t border-slate-800 shrink-0">
        <div className="flex items-center justify-between gap-2 px-2 py-1.5">
          <div className="min-w-0">
            <div className="text-xs font-medium text-slate-200 truncate">{user?.name || 'Admin Operator'}</div>
            <div className="text-[11px] text-slate-400 truncate">{user?.email || 'admin@adaptivebooking.io'}</div>
          </div>
          <button
            type="button"
            onClick={() => logout('')}
            title="Sign out"
            className="p-1.5 rounded text-slate-400 hover:text-white hover:bg-slate-800 shrink-0"
          >
            <Icon name="logout" className="w-4 h-4" />
          </button>
        </div>
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex">
      {/* Desktop fixed 240px dark-slate sidebar */}
      <aside className="hidden lg:block fixed inset-y-0 left-0 w-[240px] z-30 border-r border-slate-800">
        {sidebarContent}
      </aside>

      {/* Mobile sidebar drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 lg:hidden flex">
          <div className="fixed inset-0 bg-slate-900/60" onClick={() => setMobileOpen(false)} />
          <aside className="relative w-[240px] max-w-[80vw] h-full z-10">{sidebarContent}</aside>
        </div>
      )}

      {/* Workspace main column */}
      <div className="flex-1 lg:pl-[240px] min-w-0 flex flex-col">
        <header className="sticky top-0 z-20 h-14 bg-white border-b border-[#E2E8F0] px-4 sm:px-6 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="lg:hidden p-1.5 -ml-1.5 rounded border border-[#E2E8F0] text-slate-600 hover:bg-slate-50"
              aria-label="Open navigation"
            >
              <Icon name="menu" className="w-4 h-4" />
            </button>
            <div className="min-w-0">
              <h1 className="text-sm sm:text-base font-semibold text-[#0F172A] truncate">{title}</h1>
              {subtitle && <p className="hidden sm:block text-[11px] text-slate-500 truncate">{subtitle}</p>}
            </div>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border ${streamPill.style}`}
            >
              <span className={`w-1.5 h-1.5 rounded-full ${streamPill.dot}`} />
              <span>{streamPill.text}</span>
            </span>

            {lastUpdated && (
              <span className="hidden md:inline text-[11px] text-slate-500 tabular-nums">
                Synced {new Date(lastUpdated).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}
              </span>
            )}

            {onRefresh && (
              <button
                type="button"
                onClick={onRefresh}
                disabled={refreshing}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-[#E2E8F0] bg-white text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                <Icon name="refresh" className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
                <span className="hidden sm:inline">Refresh</span>
              </button>
            )}
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6 max-w-[1440px] w-full mx-auto">{children}</main>
      </div>
    </div>
  );
}
