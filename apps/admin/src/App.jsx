import { useCallback, useEffect, useState } from 'react';
import { subscribeAdminStream } from './api/adminClient';
import { Layout } from './components/Layout';
import { AdminAuthProvider, useAdminAuth } from './context/AdminAuthContext';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { AuditLogsPage } from './pages/AuditLogsPage';
import { BookingsOpsPage } from './pages/BookingsOpsPage';
import { CapacityPage } from './pages/CapacityPage';
import { ConfigsPage } from './pages/ConfigsPage';
import { DomainsPage } from './pages/DomainsPage';
import { FraudPage } from './pages/FraudPage';
import { HealthPage } from './pages/HealthPage';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';
import { QueuesPage } from './pages/QueuesPage';
import { RateLimiterPage } from './pages/RateLimiterPage';
import { SeatsPage } from './pages/SeatsPage';
import { SettingsPage } from './pages/SettingsPage';
import { SlotsPage } from './pages/SlotsPage';
import { UsersPage } from './pages/UsersPage';
import { navigate, useLocation } from './utils/router';

const ROUTE_META = {
  '/admin/overview': { title: 'Operations Overview', subtitle: 'Real-time booking throughput, queues, and security posture', Component: OverviewPage },
  '/admin/bookings-ops': { title: 'Booking Operations', subtitle: 'Inspect reservations and execute operator overrides', Component: BookingsOpsPage },
  '/admin/domains': { title: 'Domain Management', subtitle: 'Manage YAML-backed booking domains and engines', Component: DomainsPage },
  '/admin/configs': { title: 'Booking Configuration', subtitle: 'Hold TTLs, cancellation rules, capacity modes, and pricing', Component: ConfigsPage },
  '/admin/capacity': { title: 'Capacity & Inventory', subtitle: 'Pool capacities, overbooking tolerances, and SKU tiers', Component: CapacityPage },
  '/admin/seats': { title: 'Seat Layout & Locks', subtitle: 'Seat map configuration and live hold/confirmed lock viewer', Component: SeatsPage },
  '/admin/slots': { title: 'Slots & Resources', subtitle: 'Time-slot grids and date-range resource catalogs', Component: SlotsPage },
  '/admin/queues': { title: 'Queue Monitoring', subtitle: 'RabbitMQ overflow queues, consumers, and job states', Component: QueuesPage },
  '/admin/rate-limiter': { title: 'AIMD Rate Limiter', subtitle: 'Adaptive concurrency limits and Redis counter telemetry', Component: RateLimiterPage },
  '/admin/analytics': { title: 'Traffic Analytics', subtitle: 'Time-series performance and strategy distribution', Component: AnalyticsPage },
  '/admin/fraud': { title: 'Fraud & Anomaly Detection', subtitle: 'Stage 1 pre-filter, Gemini LLM scoring, and μ+3σ alerts', Component: FraudPage },
  '/admin/health': { title: 'System Health', subtitle: 'FastAPI, SQLite WAL, Redis, RabbitMQ, and worker diagnostics', Component: HealthPage },
  '/admin/users': { title: 'User Management', subtitle: 'Customer and administrator roles and access controls', Component: UsersPage },
  '/admin/audit-logs': { title: 'Audit Logs', subtitle: 'Chronological administrative and security event trail', Component: AuditLogsPage },
  '/admin/settings': { title: 'Platform Settings', subtitle: 'Global rate limiting, fraud, and anomaly thresholds', Component: SettingsPage },
};

function AdminShell() {
  const { pathname, rawPathname } = useLocation();
  const { isAuthenticated, checking } = useAdminAuth();
  const [streamStatus, setStreamStatus] = useState('connecting');
  const [streamTick, setStreamTick] = useState(0);
  const [streamOverview, setStreamOverview] = useState(null);
  const [pageMeta, setPageMeta] = useState({ refreshing: false, lastUpdated: null, refresh: null });

  // Redirect bare /admin or /admin/ to /admin/overview
  useEffect(() => {
    if (rawPathname === '/admin' || rawPathname === '/admin/') {
      navigate(isAuthenticated ? '/admin/overview' : '/admin/login', { replace: true });
    }
  }, [rawPathname, isAuthenticated]);

  // Auth guard
  useEffect(() => {
    if (checking) return;
    if (!isAuthenticated && pathname !== '/admin/login') {
      navigate('/admin/login', { replace: true });
    } else if (isAuthenticated && pathname === '/admin/login') {
      navigate('/admin/overview', { replace: true });
    }
  }, [checking, isAuthenticated, pathname]);

  // Subscribe to SSE stream when authenticated
  useEffect(() => {
    if (!isAuthenticated) {
      setStreamStatus('fallback');
      return undefined;
    }
    const unsub = subscribeAdminStream({
      onStatusChange: (status) => setStreamStatus(status),
      onEvent: (evt) => {
        if (evt.type !== 'ping' && evt.type !== 'heartbeat') {
          if (evt.data && typeof evt.data === 'object' && evt.data.stats) {
            setStreamOverview(evt.data);
          }
          setStreamTick((t) => t + 1);
        }
      },
    });
    return unsub;
  }, [isAuthenticated]);

  const handleMeta = useCallback((meta) => {
    setPageMeta((prev) => {
      if (
        prev.refreshing === meta.refreshing &&
        prev.lastUpdated === meta.lastUpdated &&
        prev.refresh === meta.refresh
      ) {
        return prev;
      }
      return meta;
    });
  }, []);

  if (checking) {
    return (
      <div className="min-h-screen bg-[#F8FAFC] flex items-center justify-center text-xs text-slate-500">
        Verifying administrator session...
      </div>
    );
  }

  if (pathname === '/admin/login' || !isAuthenticated) {
    return <LoginPage />;
  }

  const route = ROUTE_META[pathname] || ROUTE_META['/admin/overview'];
  const PageComponent = route.Component;

  return (
    <Layout
      title={route.title}
      subtitle={route.subtitle}
      streamStatus={streamStatus}
      lastUpdated={pageMeta.lastUpdated}
      refreshing={pageMeta.refreshing}
      onRefresh={pageMeta.refresh}
    >
      <PageComponent
        streamTick={streamTick}
        streamStatus={streamStatus}
        streamOverview={streamOverview}
        onMeta={handleMeta}
      />
    </Layout>
  );
}

export default function App() {
  return (
    <AdminAuthProvider>
      <AdminShell />
    </AdminAuthProvider>
  );
}
