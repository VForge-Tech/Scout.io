import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { enterDemo, isDemo, leave } from '../src/lib/session';

let stored: Map<string, string>;
const reply = (body: object, status = 200) => new Response(JSON.stringify(body), { status });

beforeEach(() => {
  stored = new Map([['refresh_token', 'old']]);
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => stored.get(key) ?? null,
    setItem: (key: string, value: string) => stored.set(key, value),
    removeItem: (key: string) => stored.delete(key),
  });
  vi.stubGlobal('window', { location: { href: '' } });
});
afterEach(() => vi.unstubAllGlobals());

describe('demo session', () => {
  it('waits for a server that is waking up', async () => {
    const answers = [
      () => Promise.reject(new TypeError('Failed to fetch')),
      async () => reply({ detail: 'preparing' }, 503),
      async () => reply({ access_token: 'visitor', expires_in: 1800 }),
    ];
    const fetch = vi.fn(() => answers.shift()!());
    vi.stubGlobal('fetch', fetch);
    await enterDemo(5000, 1);
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(stored.get('access_token')).toBe('visitor');
    expect(stored.has('refresh_token')).toBe(false);
    expect(isDemo()).toBe(true);
    leave('expired');
    expect(window.location.href).toBe('/?demo=ended');
    expect(stored.size).toBe(0);
  });

  it('gives up with a plain message', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(enterDemo(20, 5)).rejects.toThrow('does not answer');
  });

  it('does not repeat a refusal', async () => {
    const fetch = vi.fn(async () => reply({ detail: 'Too many requests. Try again later.' }, 429));
    vi.stubGlobal('fetch', fetch);
    await expect(enterDemo(5000, 1)).rejects.toThrow('Too many requests');
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});

it('a normal account goes back to the sign-in page', () => {
  leave();
  expect(window.location.href).toBe('/auth/login');
});
