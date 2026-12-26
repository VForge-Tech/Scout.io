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

  it('a 403 does not sign the user out, a 401 does', async () => {
    const removeItem = vi.fn();
    vi.stubGlobal('localStorage', { getItem: () => 'token', removeItem });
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
});
