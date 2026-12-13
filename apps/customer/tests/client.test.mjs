import test, { beforeEach, describe } from 'node:test';
import assert from 'node:assert/strict';

function createMemoryStorage() {
  const store = new Map();
  return {
    getItem(key) {
      return store.has(key) ? store.get(key) : null;
    },
    setItem(key, val) {
      store.set(key, String(val));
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
  apiRequest,
  authApi,
  bookingsApi,
  clearAuthStorage,
  getGuestUserId,
  getStoredRefreshToken,
  getStoredToken,
  setStoredRefreshToken,
  setStoredToken,
  subscribeAuthChange,
} = await import('../src/api/client.js');

function makeResponse({ status = 200, body = '', contentType = 'application/json' } = {}) {
  const textBody = typeof body === 'string' ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: new Map([['content-type', contentType]]),
    async text() {
      return textBody;
    },
  };
}

describe('customer api client', () => {
  beforeEach(() => {
    globalThis.localStorage.clear();
  });

  test('token and refresh token storage + clearAuthStorage notifications', () => {
    const events = [];
    const unsubscribe = subscribeAuthChange((ev) => events.push(ev));

    assert.equal(getStoredToken(), '');
    assert.equal(getStoredRefreshToken(), '');

    setStoredToken('access_123');
    setStoredRefreshToken('refresh_456');
    assert.equal(getStoredToken(), 'access_123');
    assert.equal(getStoredRefreshToken(), 'refresh_456');

    clearAuthStorage();
    assert.equal(getStoredToken(), '');
    assert.equal(getStoredRefreshToken(), '');
    assert.deepEqual(events, [{ token: '', user: null, cleared: true }]);

    unsubscribe();
  });

  test('attaches Bearer token when signed in, or X-User-Id guest header when signed out', async () => {
    const calls = [];
    globalThis.fetch = async (url, init) => {
      calls.push({ url, init });
      return makeResponse({ status: 200, body: { ok: true } });
    };

    await apiRequest('/api/v1/domains');
    assert.equal(calls[0].init.headers['Authorization'], undefined);
    assert.equal(calls[0].init.headers['X-User-Id'], getGuestUserId());

    setStoredToken('tok_abc');
    await apiRequest('/api/v1/auth/me');
    assert.equal(calls[1].init.headers['Authorization'], 'Bearer tok_abc');
    assert.equal(calls[1].init.headers['X-User-Id'], undefined);
  });

  test('generates and honors Idempotency-Key on mutations', async () => {
    const calls = [];
    globalThis.fetch = async (url, init) => {
      calls.push({ url, init });
      return makeResponse({ status: 200, body: { id: 'b1', status: 'pending' } });
    };

    await bookingsApi.create({ domain: 'seat_booking', resource_id: 'A-1' });
    const autoKey = calls[0].init.headers['Idempotency-Key'];
    assert.ok(typeof autoKey === 'string' && autoKey.length > 8);

    await bookingsApi.create(
      { domain: 'seat_booking', resource_id: 'A-2' },
      'custom-idem-key-1'
    );
    assert.equal(calls[1].init.headers['Idempotency-Key'], 'custom-idem-key-1');
  });

  test('safely parses JSON error payloads and plain-text 500 error responses', async () => {
    globalThis.fetch = async () =>
      makeResponse({
        status: 400,
        body: { detail: 'Capacity limit reached', code: 'CAPACITY_EXCEEDED' },
      });

    await assert.rejects(
      () => apiRequest('/api/v1/bookings', { method: 'POST', body: {} }),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 400);
        assert.equal(err.message, 'Capacity limit reached');
        assert.equal(err.code, 'CAPACITY_EXCEEDED');
        return true;
      }
    );

    globalThis.fetch = async () =>
      makeResponse({
        status: 500,
        body: 'Internal Server Error',
        contentType: 'text/plain',
      });

    await assert.rejects(
      () => apiRequest('/api/v1/domains'),
      (err) => {
        assert.ok(err instanceof ApiError);
        assert.equal(err.status, 500);
        assert.equal(err.message, 'Internal Server Error');
        return true;
      }
    );
  });

  test('single-flight 401 refresh rotates tokens once, preserves Idempotency-Key, and retries both requests', async () => {
    setStoredToken('expired_access');
    setStoredRefreshToken('valid_refresh_1');

    const authEvents = [];
    const unsubscribe = subscribeAuthChange((ev) => authEvents.push(ev));

    let refreshCalls = 0;
    const requestLog = [];

    globalThis.fetch = async (url, init) => {
      requestLog.push({ url, headers: { ...init.headers } });

      if (url === '/api/v1/auth/refresh') {
        refreshCalls += 1;
        // Small async delay to ensure concurrent 401s share the single-flight promise
        await new Promise((r) => setTimeout(r, 15));
        assert.deepEqual(JSON.parse(init.body), { refresh_token: 'valid_refresh_1' });
        return makeResponse({
          status: 200,
          body: {
            access_token: 'fresh_access_2',
            refresh_token: 'fresh_refresh_2',
            user: { id: 'u1', email: 'customer@adaptivebooking.io' },
          },
        });
      }

      if (init.headers['Authorization'] === 'Bearer expired_access') {
        return makeResponse({ status: 401, body: { detail: 'Token expired' } });
      }

      assert.equal(init.headers['Authorization'], 'Bearer fresh_access_2');
      return makeResponse({ status: 200, body: { url, ok: true } });
    };

    const [r1, r2] = await Promise.all([
      apiRequest('/api/v1/users/profile'),
      apiRequest('/api/v1/bookings', { method: 'POST', body: { domain: 'seat_booking' }, withIdempotency: true }),
    ]);

    assert.equal(r1.status, 200);
    assert.equal(r2.status, 200);
    assert.equal(refreshCalls, 1);
    assert.equal(getStoredToken(), 'fresh_access_2');
    assert.equal(getStoredRefreshToken(), 'fresh_refresh_2');
    assert.equal(authEvents.length, 1);
    assert.equal(authEvents[0].token, 'fresh_access_2');

    const bookingCalls = requestLog.filter((c) => c.url === '/api/v1/bookings');
    assert.equal(bookingCalls.length, 2);
    assert.equal(
      bookingCalls[0].headers['Idempotency-Key'],
      bookingCalls[1].headers['Idempotency-Key']
    );

    unsubscribe();
  });

  test('clears auth storage when refresh fails and never triggers refresh on /auth/login', async () => {
    setStoredToken('expired_access');
    setStoredRefreshToken('revoked_refresh');

    const calls = [];
    globalThis.fetch = async (url) => {
      calls.push(url);
      if (url === '/api/v1/auth/refresh') {
        return makeResponse({ status: 401, body: { detail: 'Refresh token revoked' } });
      }
      return makeResponse({ status: 401, body: { detail: 'Unauthorized' } });
    };

    await assert.rejects(
      () => apiRequest('/api/v1/users/bookings'),
      (err) => err instanceof ApiError && err.status === 401
    );

    assert.deepEqual(calls, ['/api/v1/users/bookings', '/api/v1/auth/refresh']);
    assert.equal(getStoredToken(), '');
    assert.equal(getStoredRefreshToken(), '');

    // Ensure login 401 does NOT call /api/v1/auth/refresh even if a refresh token exists
    setStoredRefreshToken('some_refresh');
    calls.length = 0;
    await assert.rejects(
      () => authApi.login({ email: 'a@b.com', password: 'wrong' }),
      (err) => err instanceof ApiError && err.status === 401
    );
    assert.deepEqual(calls, ['/api/v1/auth/login']);
  });
});
