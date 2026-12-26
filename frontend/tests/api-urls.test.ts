import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi, afterEach } from 'vitest';
import { api, apiUrl } from '../src/lib/api';

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('API addresses', () => {
  it('apiUrl is absolute', () => {
    expect(apiUrl('/auth/login')).toMatch(/^https?:\/\/.+\/api\/v1\/auth\/login$/);
  });

  it('no page fetches a relative API path', () => {
    const offenders = files(join(__dirname, '../src')).filter((path) =>
      /fetch\(\s*['"`]\//.test(readFileSync(path, 'utf8')),
    );
    expect(offenders).toEqual([]);
  });

  it('no page links around the base path', () => {
    const offenders = files(join(__dirname, '../src')).filter((path) =>
      /<a\s[^>]*href=(?:"|\{["'`])\/|location\.href = ['"`]\//.test(readFileSync(path, 'utf8')),
    );
    expect(offenders).toEqual([]);
  });

  it('a 403 does not sign the user out, a 401 does', async () => {
    const removeItem = vi.fn();
    vi.stubGlobal('localStorage', { getItem: (key: string) => (key === 'access_token' ? 'token' : null), removeItem });
    vi.stubGlobal('window', { location: { href: '' } });
    const reply = (status: number) =>
      vi.fn().mockResolvedValue({ ok: false, status, json: async () => ({ detail: 'no' }) });

    vi.stubGlobal('fetch', reply(403));
    await expect(api.get('/admin/stats')).rejects.toThrow('no');
    expect(removeItem).not.toHaveBeenCalled();

    vi.stubGlobal('fetch', reply(401));
    await expect(api.get('/admin/stats')).rejects.toThrow('no');
    expect(removeItem).toHaveBeenCalledWith('access_token');
  });

  it('getAll follows the cursor to the last page', async () => {
    const pages: Record<string, [number[], string | null]> = {
      '': [[1, 2], 'a+b='],
      'a+b=': [[3], null],
    };
    const fetch = vi.fn(async (url: string) => {
      const [rows, next] = pages[new URL(url).searchParams.get('cursor') ?? ''];
      return { ok: true, status: 200, json: async () => rows, headers: new Headers(next ? { 'X-Next-Cursor': next } : {}) };
    });
    vi.stubGlobal('fetch', fetch);
    expect(await api.getAll('/chatbots')).toEqual([1, 2, 3]);
    expect(fetch).toHaveBeenCalledTimes(2);
  });
});
