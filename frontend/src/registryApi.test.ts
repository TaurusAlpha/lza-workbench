import { afterEach, expect, test, vi } from 'vitest';
import { postRegistry, readRegistry, Unauthorized } from './registryApi';

afterEach(() => vi.unstubAllGlobals());

test('restores the session using same-origin cookies without a bearer', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ username: 'admin' })));
  vi.stubGlobal('fetch', fetch);
  const signal = new AbortController().signal;
  await expect(readRegistry('/api/v1/auth/session', signal)).resolves.toEqual({ username: 'admin' });
  expect(fetch).toHaveBeenCalledWith('/api/v1/auth/session', {
    credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal,
  });
});

test('logout sends CSRF protection and accepts an empty response', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal('fetch', fetch);
  await expect(postRegistry('/api/v1/auth/logout')).resolves.toBeUndefined();
  expect(fetch).toHaveBeenCalledWith('/api/v1/auth/logout', expect.objectContaining({
    method: 'POST', credentials: 'same-origin', headers: {
      'X-Registry-CSRF': '1', 'Content-Type': 'application/json',
    },
  }));
});

test('a rejected session is reported as unauthorized', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
  await expect(readRegistry('/api/v1/auth/session', new AbortController().signal))
    .rejects.toBeInstanceOf(Unauthorized);
});
