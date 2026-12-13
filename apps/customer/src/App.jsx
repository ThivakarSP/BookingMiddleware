import React from 'react';
import { AuthProvider } from './context/AuthContext';
import { RouterProvider, useRouter, Link } from './router';
import { Navbar } from './components/Navbar';
import { LandingPage } from './pages/LandingPage';
import { ExplorePage } from './pages/ExplorePage';
import { BookingWorkspacePage } from './pages/BookingWorkspacePage';
import { MyBookingsPage } from './pages/MyBookingsPage';
import { ProfilePage } from './pages/ProfilePage';
import { LoginPage, RegisterPage } from './pages/AuthPages';

function AppRoutes() {
  const { path } = useRouter();
  const normalized = path === '/' ? '/' : path.replace(/\/+$/, '');

  let page = null;
  if (normalized === '/' || normalized === '') {
    page = <LandingPage />;
  } else if (normalized === '/explore') {
    page = <ExplorePage />;
  } else if (normalized.startsWith('/book/')) {
    const domainName = decodeURIComponent(normalized.slice('/book/'.length));
    page = <BookingWorkspacePage domainName={domainName} />;
  } else if (normalized === '/my-bookings') {
    page = <MyBookingsPage />;
  } else if (normalized === '/profile') {
    page = <ProfilePage />;
  } else if (normalized === '/login') {
    page = <LoginPage />;
  } else if (normalized === '/register') {
    page = <RegisterPage />;
  } else {
    page = (
      <div className="max-w-lg mx-auto px-4 py-20 text-center space-y-4">
        <p className="text-xs font-mono uppercase tracking-widest text-slate-400">404</p>
        <h1 className="text-xl font-semibold text-[#0F172A]">Page not found</h1>
        <p className="text-sm text-slate-600">
          The page you requested does not exist on AdaptiveBook.
        </p>
        <Link
          to="/explore"
          className="inline-flex items-center px-4 py-2 rounded-lg bg-[#2563EB] text-white text-sm font-medium"
        >
          Go to Explore
        </Link>
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col bg-[#F8FAFC] text-[#0F172A]">
      <Navbar />
      <main className="flex-1">{page}</main>
      <footer className="border-t border-slate-200 bg-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 flex flex-wrap items-center justify-between gap-4 text-xs text-slate-500">
          <span>AdaptiveBook · Concurrency-Safe Booking Middleware</span>
          <div className="flex items-center gap-5">
            <Link to="/explore" className="hover:text-[#0F172A]">
              Explore
            </Link>
            <Link to="/my-bookings" className="hover:text-[#0F172A]">
              My Bookings
            </Link>
            <a href="/docs" className="hover:text-[#0F172A]">
              API Docs
            </a>
          </div>
        </div>
      </footer>
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <RouterProvider>
        <AppRoutes />
      </RouterProvider>
    </AuthProvider>
  );
}
