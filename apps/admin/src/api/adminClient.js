const TOKEN_KEY = 'abm_admin_token';
const USER_KEY = 'abm_admin_user';

let onUnauthorizedCallback = null;

export function setUnauthorizedHandler(fn) {
  onUnauthorizedCallback = fn;
}

export function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || '';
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

export function setAdminSession(token, user) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
    else localStorage.removeItem(USER_KEY);
  } catch {
    // ignore storage errors
  }
}

export function clearAdminSession() {
  try {
    localStorage.removeItem(TOKEN_KEY);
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

export async function adminFetch(path, options = {}) {
  const {
    method = 'GET',
    body,
    params,
    headers = {},
    skipAuthRedirect = false,
    signal,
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
 * Subscribe to /api/v1/admin/stream?token=... via EventSource.
 * Returns a cleanup function.
 */
export function subscribeAdminStream({ onEvent, onStatusChange }) {
  const token = getStoredToken();
  if (!token || typeof EventSource === 'undefined') {
    onStatusChange?.('fallback');
    return () => {};
  }

  const url = `/api/v1/admin/stream?token=${encodeURIComponent(token)}`;
  let closed = false;
  let es = null;

  try {
    onStatusChange?.('connecting');
    es = new EventSource(url);

    es.onopen = () => {
      if (!closed) onStatusChange?.('live');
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
      if (!closed) {
        onStatusChange?.('fallback');
      }
    };
  } catch {
    onStatusChange?.('fallback');
  }

  return () => {
    closed = true;
    if (es) {
      es.close();
    }
  };
}
