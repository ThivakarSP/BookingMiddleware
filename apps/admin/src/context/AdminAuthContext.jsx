import { createContext, useContext, useEffect, useState, useCallback } from 'react';
import {
  adminClient,
  clearAdminSession,
  getStoredRefreshToken,
  getStoredToken,
  getStoredUser,
  setAdminSession,
  setSessionUpdateHandler,
  setUnauthorizedHandler,
} from '../api/adminClient';
import { navigate } from '../utils/router';

const AdminAuthContext = createContext(null);

export function AdminAuthProvider({ children }) {
  const [token, setToken] = useState(() => getStoredToken());
  const [user, setUser] = useState(() => getStoredUser());
  const [checking, setChecking] = useState(() => Boolean(getStoredToken() || getStoredRefreshToken()));
  const [authError, setAuthError] = useState('');

  const logout = useCallback((reason = '') => {
    clearAdminSession();
    setToken('');
    setUser(null);
    setAuthError(reason);
    if (!window.location.pathname.startsWith('/admin/login')) {
      navigate('/admin/login', { replace: true });
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler((_status, msg) => {
      logout(msg || 'Admin session expired or unauthorized');
    });
    setSessionUpdateHandler((newToken, newUser) => {
      setToken(newToken || '');
      if (newUser) setUser(newUser);
    });
  }, [logout]);

  useEffect(() => {
    let cancelled = false;
    async function verifySession() {
      const currentToken = getStoredToken();
      const currentRefresh = getStoredRefreshToken();
      if (!currentToken && !currentRefresh) {
        setChecking(false);
        return;
      }
      try {
        const me = await adminClient.get('/auth/me', undefined, { skipAuthRedirect: true });
        const userObj = me?.user || me;
        if (!userObj || userObj.role !== 'admin') {
          throw new Error('Administrator privileges required');
        }
        const activeToken = getStoredToken();
        if (!cancelled) {
          setAdminSession(activeToken, userObj);
          setUser(userObj);
          setToken(activeToken);
          setAuthError('');
        }
      } catch (err) {
        if (!cancelled) {
          clearAdminSession();
          setToken('');
          setUser(null);
          setAuthError(err?.message || 'Session invalid');
        }
      } finally {
        if (!cancelled) setChecking(false);
      }
    }
    verifySession();
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email, password) => {
    setAuthError('');
    const data = await adminClient.post(
      '/auth/login',
      { email: email.trim(), password },
      { skipAuthRedirect: true }
    );
    const accessToken = data?.access_token || data?.token;
    const refreshToken = data?.refresh_token || '';
    const userObj = data?.user || {
      id: data?.user_id || data?.id,
      email: data?.email || email.trim(),
      name: data?.name || 'Administrator',
      role: data?.role,
    };

    if (!accessToken) {
      throw new Error('Login response missing access token');
    }
    if (userObj?.role && userObj.role !== 'admin') {
      throw new Error('Access denied: only admin accounts may sign in to the Operations Console.');
    }

    setAdminSession(accessToken, userObj, refreshToken);
    setToken(accessToken);
    setUser(userObj);
    return userObj;
  }, []);

  return (
    <AdminAuthContext.Provider
      value={{
        token,
        user,
        isAuthenticated: Boolean(token && user),
        checking,
        authError,
        setAuthError,
        login,
        logout,
      }}
    >
      {children}
    </AdminAuthContext.Provider>
  );
}

export function useAdminAuth() {
  const ctx = useContext(AdminAuthContext);
  if (!ctx) throw new Error('useAdminAuth must be used inside AdminAuthProvider');
  return ctx;
}
