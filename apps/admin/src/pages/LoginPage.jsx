import { useState } from 'react';
import { Icon } from '../components/Icons';
import { useAdminAuth } from '../context/AdminAuthContext';
import { navigate } from '../utils/router';

export function LoginPage() {
  const { login, authError, setAuthError } = useAdminAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [localError, setLocalError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    setLocalError('');
    setAuthError('');
    if (!email.trim() || !password) {
      setLocalError('Email and password are required.');
      return;
    }
    setSubmitting(true);
    try {
      await login(email.trim(), password);
      navigate('/admin/overview', { replace: true });
    } catch (err) {
      setLocalError(err?.message || 'Authentication failed');
    } finally {
      setSubmitting(false);
    }
  };

  const fillDevAdmin = () => {
    setEmail('admin@adaptivebooking.io');
    setPassword('Admin@1234');
    setLocalError('');
    setAuthError('');
  };

  const displayError = localError || authError;

  return (
    <div className="min-h-screen bg-[#F8FAFC] flex flex-col justify-center items-center px-4 py-12">
      <div className="w-full max-w-[400px]">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-9 h-9 rounded-md bg-[#0F172A] text-white flex items-center justify-center">
            <Icon name="lock" className="w-4 h-4" />
          </div>
          <div>
            <h1 className="text-base font-semibold text-[#0F172A]">Admin Operations Console</h1>
            <p className="text-xs text-slate-500">Adaptive Booking Middleware Platform</p>
          </div>
        </div>

        <div className="bg-white border border-[#E2E8F0] rounded-lg p-6">
          <div className="mb-5">
            <h2 className="text-sm font-semibold text-[#0F172A]">Administrator Sign In</h2>
            <p className="text-xs text-slate-500 mt-1">
              Restricted to operator accounts with <span className="font-mono text-slate-700">admin</span> role.
            </p>
          </div>

          {displayError && (
            <div className="mb-4 px-3 py-2.5 rounded-md bg-rose-50 border border-rose-200 text-xs text-rose-700">
              {displayError}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="admin-email" className="block text-xs font-medium text-slate-700 mb-1.5">
                Admin Email
              </label>
              <input
                id="admin-email"
                type="email"
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="admin@adaptivebooking.io"
                className="w-full px-3 py-2 text-sm bg-white border border-[#E2E8F0] rounded-md text-[#0F172A] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-600/20 focus:border-blue-600"
              />
            </div>

            <div>
              <label htmlFor="admin-password" className="block text-xs font-medium text-slate-700 mb-1.5">
                Password
              </label>
              <input
                id="admin-password"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
                className="w-full px-3 py-2 text-sm bg-white border border-[#E2E8F0] rounded-md text-[#0F172A] placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-600/20 focus:border-blue-600"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2 px-4 rounded-md bg-[#0F172A] hover:bg-slate-800 text-white text-sm font-medium transition-colors disabled:opacity-50"
            >
              {submitting ? 'Authenticating...' : 'Sign In to Console'}
            </button>
          </form>

          <div className="mt-5 pt-4 border-t border-[#E2E8F0] flex items-center justify-between gap-2">
            <div className="text-[11px] text-slate-500">
              Dev credentials: <span className="font-mono text-slate-700">admin@adaptivebooking.io</span>
            </div>
            <button
              type="button"
              onClick={fillDevAdmin}
              className="text-[11px] font-medium text-blue-600 hover:text-blue-700 px-2 py-1 rounded border border-blue-200 bg-blue-50/50 hover:bg-blue-50 shrink-0"
            >
              Quick-fill
            </button>
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between text-[11px] text-slate-500">
          <a href="/" className="hover:text-slate-700">
            ← Customer Portal
          </a>
          <a href="/docs" className="hover:text-slate-700">
            OpenAPI Docs
          </a>
        </div>
      </div>
    </div>
  );
}
