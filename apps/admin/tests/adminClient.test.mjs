import { describe, it, beforeEach, afterEach } from 'node:test';
import assert from 'node:assert/strict';

// Provide a minimal in-memory localStorage before importing adminClient.js
function createMemoryStorage() {
  const store = new Map();
  return {
    getItem(key) {
      return store.has(key) ? store.get(key) : null;
    },
    setItem(key, value) {
      store.set(key, String(value));
    },
    removeItem(key) {
      store.delete(key);
    },
    clear() {
      store.clear();
    },
  };
}

globalThis.localStorage = createMemoryStorage();

const {
  ApiError,
  adminClient,
  adminFetch,
  clearAdminSession,
  getStoredRefreshToken,
  getStoredToken,
  getStoredUser,
  setAdminSession,
  setSessionUpdateHandler,
  setUnauthorizedHandler,
  subscribeAdminStream,
} = await import('../src/api/adminClient.js');

function makeResponse(status, body, { statusText = '', headers = {} } = {}) {
  const text = typeof body === 'string' ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    statusText,
    headers: new Map(Object.entries(headers)),
    async text() {
      return text;
    },
  };
}

class MockEventSource {
  static instances = [];
  constructor(url) {
    this.url = url;
    this.listeners = new Map();
    this.closed = false;
    this.onopen = null;
    this.onmessage = null;
    this.onerror = null;
    MockEventSource.instances.push(this);
  }
  addEventListener(type, fn) {
    const arr = this.listeners.get(type) || [];
    arr.push(fn);
    this.listeners.set(type, arr);
  }
  emitOpen() {
    this.onopen?.();
  }
  emitMessage(data) {
    this.onmessage?.({ data: typeof data === 'string' ? data : JSON.stringify(data) });
  }
  emitError() {
    this.onerror?.(new Event('error'));
  }
  close() {
    this.closed = true;
  }
}

const originalFetch = globalThis.fetch;
const originalEventSource = globalThis.EventSource;

describe('adminClient', () => {
  beforeEach(() => {
    globalThis.localStorage.clear();
    clearAdminSession();
    setUnauthorizedHandler(null);
    setSessionUpdateHandler(null);
    MockEventSource.instances = [];
    globalThis.EventSource = MockEventSource;
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    globalThis.EventSource = originalEventSource;
  });

  it('persists and clears admin access token, refresh token, and user', () => {
    const adminUser = { id: 'u-1', email: 'admin@adaptivebooking.io', role: 'admin' };
    setAdminSession('access-1', adminUser, 'refresh-1');

    assert.equal(getStoredToken(), 'access-1');
    assert.equal(getStoredRefreshToken(), 'refresh-1');
    assert.deepEqual(getStoredUser(), adminUser);

    // Updating access token + user with refreshToken=undefined preserves refresh token
    setAdminSession('access-2', { ...adminUser, name: 'Platform Admin' });
    assert.equal(getStoredToken(), 'access-2');
    assert.equal(getStoredRefreshToken(), 'refresh-1');

    clearAdminSession();
    assert.equal(getStoredToken(), '');
    assert.equal(getStoredRefreshToken(), '');
    assert.equal(getStoredUser(), null);
  });

  it('parses plain-text 500 responses safely into ApiError without crashing', async () => {
    setAdminSession('access-ok', { id: 'u-1', role: 'admin' }, 'refresh-ok');
    globalThis.fetch = async () => makeResponse(500, 'Internal Server Error', { statusText: 'Internal Server Error' });

    await assert.rejects(
      () => adminClient.get('/dashboard/overview'),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 500);
        assert.match(err.message, /Internal Server Error/);
        return true;
      }
    );
  });

  it('performs single-flight 401 refresh rotation and retries concurrent requests', async () => {
    const adminUser = { id: 'u-1', email: 'admin@adaptivebooking.io', role: 'admin' };
    setAdminSession('expired-access', adminUser, 'refresh-v1');

    const sessionUpdates = [];
    setSessionUpdateHandler((tok, usr) => sessionUpdates.push({ tok, usr }));

    const calls = [];
    let refreshCount = 0;

    globalThis.fetch = async (url, init) => {
      calls.push({ url, auth: init?.headers?.Authorization || null, method: init?.method });

      if (url === '/api/v1/admin/auth/refresh') {
        refreshCount += 1;
        const parsed = JSON.parse(init.body);
        assert.equal(parsed.refresh_token, 'refresh-v1');
        // Delay slightly so both concurrent callers share the in-flight refresh promise
        await new Promise((r) => setTimeout(r, 15));
        return makeResponse(200, {
          access_token: 'rotated-access-v2',
          refresh_token: 'rotated-refresh-v2',
          token_type: 'bearer',
          user: adminUser,
        });
      }

      if (init?.headers?.Authorization === 'Bearer expired-access') {
        return makeResponse(401, { detail: 'Authentication token has expired' });
      }

      if (init?.headers?.Authorization === 'Bearer rotated-access-v2') {
        return makeResponse(200, { ok: true, path: url });
      }

      return makeResponse(401, { detail: 'Unexpected auth header' });
    };

    const [resA, resB] = await Promise.all([
      adminClient.get('/dashboard/overview'),
      adminClient.get('/users'),
    ]);

    assert.equal(refreshCount, 1);
    assert.deepEqual(resA, { ok: true, path: '/api/v1/admin/dashboard/overview' });
    assert.deepEqual(resB, { ok: true, path: '/api/v1/admin/users' });
    assert.equal(getStoredToken(), 'rotated-access-v2');
    assert.equal(getStoredRefreshToken(), 'rotated-refresh-v2');
    assert.equal(sessionUpdates.length, 1);
    assert.equal(sessionUpdates[0].tok, 'rotated-access-v2');
  });

  it('clears session and invokes unauthorized handler when refresh fails', async () => {
    setAdminSession('expired-access', { id: 'u-1', role: 'admin' }, 'revoked-refresh');
    const unauthorizedEvents = [];
    setUnauthorizedHandler((status, msg) => unauthorizedEvents.push({ status, msg }));

    globalThis.fetch = async (url) => {
      if (url === '/api/v1/admin/auth/refresh') {
        return makeResponse(401, { detail: 'Refresh token revoked' });
      }
      return makeResponse(401, { detail: 'Token expired' });
    };

    await assert.rejects(
      () => adminClient.get('/settings'),
      (err) => err instanceof ApiError && err.status === 401
    );

    assert.equal(getStoredToken(), '');
    assert.equal(getStoredRefreshToken(), '');
    assert.equal(getStoredUser(), null);
    assert.equal(unauthorizedEvents.length, 1);
    assert.equal(unauthorizedEvents[0].status, 401);
  });

  it('does not attempt refresh rotation on /auth/login 401 responses', async () => {
    setAdminSession('', null, 'stale-refresh');
    let refreshCalled = false;

    globalThis.fetch = async (url) => {
      if (url === '/api/v1/admin/auth/refresh') {
        refreshCalled = true;
      }
      return makeResponse(401, { detail: 'Invalid credentials' });
    };

    await assert.rejects(
      () => adminFetch('/auth/login', { method: 'POST', body: { email: 'a@b.io', password: 'bad' }, skipAuthRedirect: true }),
      (err) => err instanceof ApiError && err.status === 401 && err.message === 'Invalid credentials'
    );
    assert.equal(refreshCalled, false);
  });

  it('subscribes to SSE via single-use /stream-ticket without putting JWT in EventSource URL', async () => {
    setAdminSession('secret-admin-jwt', { id: 'u-1', role: 'admin' }, 'refresh-1');

    const fetchCalls = [];
    globalThis.fetch = async (url, init) => {
      fetchCalls.push({ url, method: init?.method, auth: init?.headers?.Authorization });
      if (url === '/api/v1/admin/stream-ticket') {
        return makeResponse(200, { ticket: 'sse_tkt_123', expires_in: 60 });
      }
      return makeResponse(404, { detail: 'Not found' });
    };

    const statuses = [];
    const events = [];
    const unsubscribe = subscribeAdminStream({
      onStatusChange: (s) => statuses.push(s),
      onEvent: (e) => events.push(e),
    });

    // Wait for async ticket POST + EventSource instantiation
    await new Promise((r) => setTimeout(r, 15));

    assert.equal(fetchCalls.length, 1);
    assert.equal(fetchCalls[0].url, '/api/v1/admin/stream-ticket');
    assert.equal(fetchCalls[0].method, 'POST');
    assert.equal(fetchCalls[0].auth, 'Bearer secret-admin-jwt');

    assert.equal(MockEventSource.instances.length, 1);
    const es = MockEventSource.instances[0];
    assert.equal(es.url, '/api/v1/admin/stream?ticket=sse_tkt_123');
    assert.equal(es.url.includes('token='), false);
    assert.equal(es.url.includes('secret-admin-jwt'), false);

    es.emitOpen();
    es.emitMessage({ stats: { total_bookings: 42 } });

    assert.ok(statuses.includes('connecting'));
    assert.ok(statuses.includes('live'));
    assert.equal(events.length, 1);
    assert.deepEqual(events[0].data, { stats: { total_bookings: 42 } });

    // Error closes the EventSource so consumed single-use ticket is never reused
    es.emitError();
    assert.equal(es.closed, true);
    assert.equal(statuses[statuses.length - 1], 'fallback');

    unsubscribe();
  });
});
