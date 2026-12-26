import { describe, it, expect, vi, afterEach } from 'vitest';
import { api, Once } from '../src/lib/api';
import { asApiError, toApiError } from '../src/lib/errors';
import { nextPage } from '../src/lib/session';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('api client smoke tests', () => {
  it('exposes the expected request helpers', () => {
    expect(api.get).toBeTypeOf('function');
    expect(api.post).toBeTypeOf('function');
    expect(api.put).toBeTypeOf('function');
    expect(api.patch).toBeTypeOf('function');
    expect(api.delete).toBeTypeOf('function');
    expect(api.upload).toBeTypeOf('function');
  });

  it('names the fields that the API refused', () => {
    const detail = [
      { loc: ['body', 'config', 'query'], msg: 'Field required' },
      { loc: ['body'], msg: 'Value error, Too much at once' },
    ];
    const error = toApiError(422, 'Unprocessable', JSON.stringify({ detail }));
    expect(error.fields).toEqual({ 'config.query': 'Field required' });
    expect(error.message).toBe('Too much at once; config.query: Field required');
  });

  it('has words for answers that are not JSON and for a missing connection', () => {
    expect(toApiError(409, 'Conflict', '{"detail":"Email already registered"}').message).toBe('Email already registered');
    expect(toApiError(500, 'Server Error', 'Internal Server Error').message).toBe('Internal Server Error');
    expect(toApiError(502, 'Bad Gateway', '<html>nginx</html>').message).toBe('Request failed (502 Bad Gateway)');
    expect(toApiError(500, 'Server Error', '').message).toBe('Request failed (500 Server Error)');
    expect(asApiError(new TypeError('Failed to fetch')).message).toContain('cannot be reached');
  });

  it('goes on only to pages of this site', () => {
    expect(nextPage('/dashboard/team')).toBe('/dashboard/team');
    for (const bad of ['//evil.example', '/\\evil.example', 'https://evil.example', undefined]) {
      expect(nextPage(bad)).toBe('/dashboard');
    }
  });

  it('uses a new key for new content and after an answer', async () => {
    const post = vi.spyOn(api, 'post').mockRejectedValueOnce(new Error('lost')).mockResolvedValue({});
    const once = new Once();
    await expect(once.post('/a', { x: 1 })).rejects.toThrow('lost');
    await once.post('/a', { x: 1 });
    await once.post('/a', { x: 1 });
    await once.post('/a', { x: 2 });
    const keys = post.mock.calls.map(([, , key]) => key);
    expect(keys[0]).toBe(keys[1]);
    expect(new Set(keys).size).toBe(3);
    post.mockRestore();
  });
});
