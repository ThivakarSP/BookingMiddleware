import React, { useEffect, useState } from 'react';
import { usersApi } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { Link } from '../router';
import { IconCheck, IconUser } from '../components/Icons';

export function ProfilePage() {
  const { user, isAuthenticated, loading: authLoading, updateProfile } = useAuth();
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (authLoading) return;
    if (!isAuthenticated) {
      setLoading(false);
      return;
    }

    let active = true;
    usersApi
      .getProfile()
      .then((res) => {
        if (!active) return;
        const p = res?.user || res;
        setName(p?.name || user?.name || '');
        setEmail(p?.email || user?.email || '');
      })
      .catch((err) => {
        if (active) setError(err.message || 'Could not load profile');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [authLoading, isAuthenticated, user]);

  const handleSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setSavedMsg('');
    setError('');
    try {
      const payload = { name };
      if (password.trim()) {
        payload.password = password.trim();
      }
      await updateProfile(payload);
      setPassword('');
      setSavedMsg('Profile updated.');
    } catch (err) {
      setError(err.message || 'Update failed.');
    } finally {
      setSaving(false);
    }
  };

  if (authLoading || loading) {
    return (
      <div className="max-w-2xl mx-auto px-4 py-12">
        <div className="h-64 rounded-xl bg-white border border-slate-200 animate-pulse" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return (
      <div className="max-w-lg mx-auto px-4 py-16">
        <div className="bg-white rounded-xl border border-slate-200 p-8 text-center space-y-3">
          <h1 className="text-lg font-semibold text-[#0F172A]">Sign in to view your profile</h1>
          <p className="text-sm text-slate-600">
            Manage your customer identity and view synced reservations across sessions.
          </p>
          <Link
            to="/login?next=/profile"
            className="inline-flex items-center px-4 py-2 rounded-lg bg-[#2563EB] text-white text-sm font-medium"
          >
            Sign in
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-2xl mx-auto px-4 sm:px-6 py-10 space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-[#0F172A] tracking-tight">Account Profile</h1>
        <p className="text-sm text-slate-600 mt-1">
          Manage your customer account details used for bookings and notifications.
        </p>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-6">
        <div className="flex items-center gap-4 pb-5 border-b border-slate-100">
          <div className="w-12 h-12 rounded-full bg-blue-50 border border-blue-200 text-[#2563EB] flex items-center justify-center">
            <IconUser className="w-5 h-5" />
          </div>
          <div>
            <p className="text-base font-semibold text-[#0F172A]">{name || email}</p>
            <p className="text-xs text-slate-500 font-mono">{email}</p>
          </div>
          <span className="ml-auto px-2.5 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-700 border border-slate-200 capitalize">
            {user?.role || 'customer'}
          </span>
        </div>

        <form onSubmit={handleSave} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">Display Name</label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">Email Address</label>
            <input
              type="email"
              disabled
              value={email}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-slate-50 text-sm text-slate-500"
            />
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-700 mb-1.5">
              New Password <span className="text-slate-400 font-normal">(optional)</span>
            </label>
            <input
              type="password"
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Leave blank to keep current password"
              className="w-full px-3 py-2 rounded-lg border border-slate-200 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-[#2563EB]"
            />
          </div>

          {error && (
            <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-700">
              {error}
            </div>
          )}

          {savedMsg && (
            <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-700 flex items-center gap-2">
              <IconCheck className="w-4 h-4" />
              <span>{savedMsg}</span>
            </div>
          )}

          <div className="pt-2">
            <button
              type="submit"
              disabled={saving}
              className="px-5 py-2.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] disabled:opacity-50 text-white text-sm font-medium transition-colors"
            >
              {saving ? 'Saving...' : 'Save Changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
