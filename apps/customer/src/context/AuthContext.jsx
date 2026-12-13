import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import {
  authApi,
  clearAuthStorage,
  getStoredToken,
  setStoredRefreshToken,
  setStoredToken,
  subscribeAuthChange,
  usersApi,
} from '../api/client';

const AuthContext = createContext({
  user: null,
  token: '',
  loading: true,
  isAuthenticated: false,
  login: async () => {},
  register: async () => {},
  logout: () => {},
  refreshUser: async () => {},
  updateProfile: async () => {},
});

export function AuthProvider({ children }) {
  const [token, setToken] = useState(() => getStoredToken());
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(() => Boolean(getStoredToken()));

  const refreshUser = useCallback(async (overrideToken) => {
    const activeToken = overrideToken !== undefined ? overrideToken : getStoredToken();
    if (!activeToken) {
      setUser(null);
      setLoading(false);
      return null;
    }
    try {
      const me = await authApi.me();
      setUser(me?.user || me);
      return me?.user || me;
    } catch {
      clearAuthStorage();
      setToken('');
      setUser(null);
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    const unsubscribe = subscribeAuthChange(({ token: nextToken, user: nextUser, cleared }) => {
      if (cleared) {
        setToken('');
        setUser(null);
      } else {
        if (nextToken) setToken(nextToken);
        if (nextUser) setUser(nextUser);
      }
    });
    return unsubscribe;
  }, []);

  useEffect(() => {
    if (token) {
      refreshUser(token);
    } else {
      setLoading(false);
    }
  }, [token, refreshUser]);

  const login = useCallback(async ({ email, password }) => {
    const res = await authApi.login({ email, password });
    const accessToken = res.access_token || res.token;
    if (accessToken) {
      setStoredToken(accessToken);
      setToken(accessToken);
    }
    if (res.refresh_token) {
      setStoredRefreshToken(res.refresh_token);
    }
    const profile = res.user || (await authApi.me());
    setUser(profile);
    return profile;
  }, []);

  const register = useCallback(async ({ name, email, password }) => {
    const res = await authApi.register({ name, email, password });
    const accessToken = res.access_token || res.token;
    if (accessToken) {
      setStoredToken(accessToken);
      setToken(accessToken);
    }
    if (res.refresh_token) {
      setStoredRefreshToken(res.refresh_token);
    }
    const profile = res.user || (await authApi.me());
    setUser(profile);
    return profile;
  }, []);

  const logout = useCallback(() => {
    clearAuthStorage();
    setToken('');
    setUser(null);
  }, []);

  const updateProfile = useCallback(async (payload) => {
    const updated = await usersApi.updateProfile(payload);
    setUser(updated?.user || updated);
    return updated?.user || updated;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        user,
        token,
        loading,
        isAuthenticated: Boolean(user && token),
        login,
        register,
        logout,
        refreshUser,
        updateProfile,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}
