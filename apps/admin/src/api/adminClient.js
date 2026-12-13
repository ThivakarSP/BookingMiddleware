const TOKEN_KEY = 'abm_admin_token';
const REFRESH_TOKEN_KEY = 'abm_admin_refresh_token';
const USER_KEY = 'abm_admin_user';

let onUnauthorizedCallback = null;
let onSessionUpdateCallback = null;
let refreshPromise = null;

export function setUnauthorizedHandler(fn) {
  onUnauthorizedCallback = fn;
}

export function setSessionUpdateHandler(fn) {
  onSessionUpdateCallback = fn;
}

export function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || '';
  } catch {
    return '';
  }
}

export function getStoredRefreshToken() {
  try {
    return localStorage.getItem(REFRESH_TOKEN_KEY) || '';
  } catch {
    return '';
  }
}

export function getStoredUser() {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function setAdminSession(token, user, refreshToken) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);

    if (refreshToken !== undefined) {
      if (refreshToken) localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
      else localStorage.removeItem(REFRESH_TOKEN_KEY);
    }

    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
    else localStorage.removeItem(USER_KEY);
  } catch {
    // ignore storage errors
  }
}

export function clearAdminSession() {
  try {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(REFRESH_TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  } catch {
    // ignore
  }
}

export class ApiError extends Error {
  constructor(message, status, data = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.data = data;
  }
}

function buildUrl(path, params) {
  let url = path;
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    if (!url.startsWith('/api/')) {
      url = `/api/v1/admin${url.startsWith('/') ? '' : '/'}${url}`;
    }
  }
  if (params && typeof params === 'object') {
    const search = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') {
        search.set(k, String(v));
      }
    });
    const qs = search.toString();
    if (qs) {
      url += (url.includes('?') ? '&' : '?') + qs;
    }
  }
  return url;
}

async function parseResponseSafely(res) {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { raw: text };
  }
}

function isAuthBypassPath(url) {
  const pathOnly = url.split('?')[0];
  return pathOnly.endsWith('/auth/login') || pathOnly.endsWith('/auth/refresh');
}

async function refreshAdminTokens() {
  if (refreshPromise) {
    return refreshPromise;
  }

  refreshPromise = (async () => {
    const refreshToken = getStoredRefreshToken();
    if (!refreshToken) {
      throw new ApiError('No refresh token available', 401);
    }

    const res = await fetch('/api/v1/admin/auth/refresh', {
      method: 'POST',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });

    const data = await parseResponseSafely(res);
    if (!res.ok) {
      const detail =
        (data && (data.detail || data.message || data.error)) ||
        `HTTP ${res.status} ${res.statusText}`;
      throw new ApiError(typeof detail === 'string' ? detail : JSON.stringify(detail), res.status, data);
    }

    const newAccessToken = data?.access_token || data?.token;
    const newRefreshToken = data?.refresh_token;
    const userObj = data?.user || getStoredUser();

    if (!newAccessToken) {
      throw new ApiError('Refresh response missing access token', 401, data);
    }
    if (userObj?.role && userObj.role !== 'admin') {
      throw new ApiError('Administrator privileges required', 403, data);
    }

    setAdminSession(newAccessToken, userObj, newRefreshToken ?? '');
    onSessionUpdateCallback?.(newAccessToken, userObj);
    return newAccessToken;
  })().finally(() => {
    refreshPromise = null;
  });

  return refreshPromise;
}

export async function adminFetch(path, options = {}) {
  const {
    method = 'GET',
    body,
    params,
    headers = {},
    skipAuthRedirect = false,
    signal,
    _retried = false,
  } = options;

  const token = getStoredToken();
  const reqHeaders = {
    Accept: 'application/json',
    ...headers,
  };

  if (token && !reqHeaders.Authorization) {
    reqHeaders.Authorization = `Bearer ${token}`;
  }

  let reqBody = body;
  if (body !== undefined && body !== null && !(body instanceof FormData) && typeof body !== 'string') {
    reqHeaders['Content-Type'] = 'application/json';
    reqBody = JSON.stringify(body);
  }

  const url = buildUrl(path, params);
  const res = await fetch(url, {
    method,
    headers: reqHeaders,
    body: reqBody,
    signal,
  });

  const data = await parseResponseSafely(res);

  if (!res.ok) {
    const detail =
      (data && (data.detail || data.message || data.error)) ||
      (data && data.raw ? data.raw.slice(0, 200) : null) ||
      `HTTP ${res.status} ${res.statusText}`;

    const message = typeof detail === 'string' ? detail : JSON.stringify(detail);

    if (res.status === 401 && !_retried && !isAuthBypassPath(url) && getStoredRefreshToken()) {
      try {
        const newAccessToken = await refreshAdminTokens();
        return await adminFetch(path, {
          ...options,
          _retried: true,
          headers: {
            ...headers,
            Authorization: `Bearer ${newAccessToken}`,
          },
        });
      } catch (refreshErr) {
        if (!skipAuthRedirect) {
          clearAdminSession();
          if (typeof onUnauthorizedCallback === 'function') {
            onUnauthorizedCallback(refreshErr?.status || 401, refreshErr?.message || message);
          }
        }
        throw refreshErr;
      }
    }

    if ((res.status === 401 || res.status === 403) && !skipAuthRedirect) {
      clearAdminSession();
      if (typeof onUnauthorizedCallback === 'function') {
        onUnauthorizedCallback(res.status, message);
      }
    }

    throw new ApiError(message, res.status, data);
  }

  return data;
}

export const adminClient = {
  get: (path, params, opts = {}) => adminFetch(path, { ...opts, method: 'GET', params }),
  post: (path, body, opts = {}) => adminFetch(path, { ...opts, method: 'POST', body }),
  put: (path, body, opts = {}) => adminFetch(path, { ...opts, method: 'PUT', body }),
  patch: (path, body, opts = {}) => adminFetch(path, { ...opts, method: 'PATCH', body }),
  delete: (path, opts = {}) => adminFetch(path, { ...opts, method: 'DELETE' }),
};

/**
 * Subscribe to /api/v1/admin/stream using a single-use SSE ticket fetched via
 * POST /api/v1/admin/stream-ticket (no JWT in URLs). Re-fetches a fresh ticket
 * whenever reconnecting. Returns a cleanup function.
 */
export function subscribeAdminStream({ onEvent, onStatusChange }) {
  if ((!getStoredToken() && !getStoredRefreshToken()) || typeof EventSource === 'undefined') {
    onStatusChange?.('fallback');
    return () => {};
  }

  let closed = false;
  let es = null;
  let reconnectTimer = null;
  let retryDelayMs = 3000;

  const scheduleReconnect = () => {
    if (closed || reconnectTimer) return;
    if (!getStoredToken() && !getStoredRefreshToken()) return;
    const delay = retryDelayMs;
    retryDelayMs = Math.min(15000, Math.round(retryDelayMs * 1.5));
    reconnectTimer = setTimeout(() => {
      reconnectTimer = null;
      connect();
    }, delay);
  };

  async function connect() {
    if (closed) return;
    if (!getStoredToken() && !getStoredRefreshToken()) {
      onStatusChange?.('fallback');
      return;
    }

    onStatusChange?.('connecting');
    try {
      const ticketRes = await adminClient.post('/stream-ticket', {});
      const ticket = ticketRes?.ticket;
      if (closed) return;
      if (!ticket) {
        onStatusChange?.('fallback');
        scheduleReconnect();
        return;
      }

      const url = `/api/v1/admin/stream?ticket=${encodeURIComponent(ticket)}`;
      es = new EventSource(url);

      es.onopen = () => {
        if (!closed) {
          retryDelayMs = 3000;
          onStatusChange?.('live');
        }
      };

      const handlePayload = (type, rawData) => {
        if (closed) return;
        let parsed = rawData;
        try {
          parsed = JSON.parse(rawData);
        } catch {
          // keep raw string
        }
        onEvent?.({ type, data: parsed, receivedAt: Date.now() });
      };

      es.onmessage = (e) => handlePayload('message', e.data);

      const namedEvents = [
        'overview',
        'stats',
        'booking',
        'bookings',
        'queue',
        'rate_limits',
        'fraud',
        'anomaly',
        'health',
        'audit',
        'ping',
        'heartbeat',
        'update',
      ];
      namedEvents.forEach((evtName) => {
        es.addEventListener(evtName, (e) => handlePayload(evtName, e.data));
      });

      es.onerror = () => {
        if (es) {
          es.close();
          es = null;
        }
        if (!closed) {
          onStatusChange?.('fallback');
          scheduleReconnect();
        }
      };
    } catch {
      if (!closed) {
        onStatusChange?.('fallback');
        scheduleReconnect();
      }
    }
  }

  connect();

  return () => {
    closed = true;
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    if (es) {
      es.close();
      es = null;
    }
  };
}
