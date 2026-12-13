const TOKEN_KEY = 'ab_customer_token';
const GUEST_ID_KEY = 'ab_customer_guest_id';

export class ApiError extends Error {
  constructor(message, { status = 0, code = null, detail = null, data = null } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.data = data;
  }
}

export function getStoredToken() {
  try {
    return localStorage.getItem(TOKEN_KEY) || '';
  } catch {
    return '';
  }
}

export function setStoredToken(token) {
  try {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  } catch {
    // ignore storage errors
  }
}

export function getGuestUserId() {
  try {
    let id = localStorage.getItem(GUEST_ID_KEY);
    if (!id) {
      id = `guest_${Math.random().toString(36).slice(2, 10)}`;
      localStorage.setItem(GUEST_ID_KEY, id);
    }
    return id;
  } catch {
    return 'guest_customer';
  }
}

export function generateIdempotencyKey() {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID();
  }
  return `idem_${Date.now()}_${Math.random().toString(36).slice(2, 11)}`;
}

async function parseResponseBody(res) {
  const text = await res.text();
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { rawText: text };
  }
}

export async function apiRequest(path, options = {}) {
  const {
    method = 'GET',
    body = undefined,
    headers = {},
    withIdempotency = false,
    idempotencyKey = null,
    signal = undefined,
  } = options;

  const finalHeaders = { ...headers };
  const token = getStoredToken();
  if (token) {
    finalHeaders['Authorization'] = `Bearer ${token}`;
  } else {
    finalHeaders['X-User-Id'] = getGuestUserId();
  }

  if (withIdempotency) {
    finalHeaders['Idempotency-Key'] = idempotencyKey || generateIdempotencyKey();
  }

  let finalBody = body;
  if (body !== undefined && body !== null && typeof body !== 'string' && !(body instanceof FormData)) {
    finalHeaders['Content-Type'] = 'application/json';
    finalBody = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetch(path, {
      method,
      headers: finalHeaders,
      body: finalBody,
      signal,
    });
  } catch (err) {
    throw new ApiError(err?.message || 'Network request failed', { status: 0 });
  }

  const parsed = await parseResponseBody(res);

  if (!res.ok) {
    const detail =
      (parsed && typeof parsed.detail === 'string' && parsed.detail) ||
      (parsed && parsed.detail && parsed.detail.message) ||
      (parsed && parsed.message) ||
      (parsed && parsed.error) ||
      (parsed && parsed.rawText) ||
      `Request failed with HTTP ${res.status}`;

    throw new ApiError(detail, {
      status: res.status,
      code: parsed?.code || parsed?.detail?.code || null,
      detail: parsed?.detail ?? parsed,
      data: parsed,
    });
  }

  return { status: res.status, data: parsed };
}

export const authApi = {
  async login({ email, password }) {
    const { data } = await apiRequest('/api/v1/auth/login', {
      method: 'POST',
      body: { email, password },
    });
    return data;
  },
  async register({ name, email, password }) {
    const { data } = await apiRequest('/api/v1/auth/register', {
      method: 'POST',
      body: { name, email, password },
    });
    return data;
  },
  async me() {
    const { data } = await apiRequest('/api/v1/auth/me');
    return data;
  },
};

export const usersApi = {
  async getProfile() {
    const { data } = await apiRequest('/api/v1/users/profile');
    return data;
  },
  async updateProfile(payload) {
    const { data } = await apiRequest('/api/v1/users/profile', {
      method: 'PATCH',
      body: payload,
    });
    return data;
  },
  async getBookings(params = {}) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    });
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const { data } = await apiRequest(`/api/v1/users/bookings${suffix}`);
    return data;
  },
};

export const domainsApi = {
  async list() {
    const { data } = await apiRequest('/api/v1/domains');
    return Array.isArray(data) ? data : data?.domains || [];
  },
  async get(domainName) {
    const { data } = await apiRequest(`/api/v1/domains/${encodeURIComponent(domainName)}`);
    return data;
  },
  async getAvailability(domainName, filters = {}) {
    const qs = new URLSearchParams();
    Object.entries(filters).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') qs.set(k, String(v));
    });
    const suffix = qs.toString() ? `?${qs.toString()}` : '';
    const { data } = await apiRequest(`/api/v1/availability/${encodeURIComponent(domainName)}${suffix}`);
    return data;
  },
};

export const bookingsApi = {
  async create(payload, idempotencyKey = null) {
    return apiRequest('/api/v1/bookings', {
      method: 'POST',
      body: payload,
      withIdempotency: true,
      idempotencyKey,
    });
  },
  async get(bookingId) {
    const { data } = await apiRequest(`/api/v1/bookings/${encodeURIComponent(bookingId)}`);
    return data;
  },
  async pay(bookingId, payload = {}) {
    const { data } = await apiRequest(`/api/v1/bookings/${encodeURIComponent(bookingId)}/pay`, {
      method: 'POST',
      body: payload,
      withIdempotency: true,
    });
    return data;
  },
  async commit(bookingId) {
    const { data } = await apiRequest(`/api/v1/bookings/${encodeURIComponent(bookingId)}/commit`, {
      method: 'POST',
      withIdempotency: true,
    });
    return data;
  },
  async cancel(bookingId) {
    const { data } = await apiRequest(`/api/v1/bookings/${encodeURIComponent(bookingId)}/cancel`, {
      method: 'POST',
      withIdempotency: true,
    });
    return data;
  },
  async reschedule(bookingId, payload) {
    const { data } = await apiRequest(`/api/v1/bookings/${encodeURIComponent(bookingId)}/reschedule`, {
      method: 'POST',
      body: payload,
      withIdempotency: true,
    });
    return data;
  },
  async pollQueue(messageId) {
    const { data } = await apiRequest(`/api/v1/queue/${encodeURIComponent(messageId)}`);
    return data;
  },
};
