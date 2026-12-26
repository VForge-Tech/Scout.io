import { toApiError } from './errors';
import { accessToken, leave, renewSession } from './session';

export function resolveApiBase(raw?: string): string {
  const trimmed = (raw || 'http://localhost:8000').replace(/\/+$/, '');
  return trimmed.endsWith('/api/v1') ? trimmed : `${trimmed}/api/v1`;
}

const API_BASE = resolveApiBase(process.env.NEXT_PUBLIC_API_URL);

/**
 * Absolute URL of an API path. The dashboard is static files that may be on a
 * different host from the API, so a relative `/api/...` does not reach it.
 */
export function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

interface RequestOptions {
  method?: string;
  body?: unknown;
  /** Sent as Idempotency-Key: the same key never creates something twice. */
  key?: string;
}

/** The API sends this header when it rejects the token, and not for a wrong password. */
const tokenRejected = (res: Response) => res.status === 401 && !!res.headers?.get('WWW-Authenticate');

/** One request, with a new access token when the old one has run out. Throws an ApiError. */
async function send(path: string, { method = 'GET', body, key }: RequestOptions = {}): Promise<Response> {
  const attempt = (token: string | null) =>
    fetch(apiUrl(path), {
      method,
      headers: {
        // The browser sets the type of a form, because it chooses the boundary.
        ...(body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(key ? { 'Idempotency-Key': key } : {}),
      },
      body: body instanceof FormData ? body : body === undefined ? undefined : JSON.stringify(body),
    });

  const token = accessToken();
  let res = await attempt(token);
  if (tokenRejected(res) && (await renewSession(token))) res = await attempt(accessToken());
  if (tokenRejected(res)) leave('expired');
  if (!res.ok) throw toApiError(res.status, res.statusText, await res.text().catch(() => ''));
  return res;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const res = await send(path, options);
  if (res.status === 204) return undefined as T;
  return res.json();
}

/**
 * Every row of a list. The API returns pages and names the next one in the
 * X-Next-Cursor header; without the header the page is the last.
 */
async function getAll<T>(path: string): Promise<T[]> {
  const rows: T[] = [];
  let next: string | null = null;
  do {
    const query: string = next ? `${path.includes('?') ? '&' : '?'}cursor=${encodeURIComponent(next)}` : '';
    const res = await send(`${path}${query}`);
    const page = await res.json();
    if (!Array.isArray(page)) break;
    rows.push(...page);
    next = res.headers.get('X-Next-Cursor');
  } while (next);
  return rows;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  getAll,
  post: <T>(path: string, body?: unknown, key?: string) => request<T>(path, { method: 'POST', body, key }),
  put: <T>(path: string, body?: unknown) => request<T>(path, { method: 'PUT', body }),
  patch: <T>(path: string, body?: unknown) => request<T>(path, { method: 'PATCH', body }),
  delete: (path: string) => request<void>(path, { method: 'DELETE' }),
  upload: <T>(path: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return request<T>(path, { method: 'POST', body: form });
  },
};

/**
 * Creates something once, however often the form is sent: the same content gets the
 * same key until an answer has arrived.
 */
export class Once {
  private last?: { text: string; key?: string };

  async post<T>(path: string, body: unknown): Promise<T> {
    const text = JSON.stringify([path, body]);
    if (this.last?.text !== text) this.last = { text, key: globalThis.crypto?.randomUUID?.() };
    const created = await api.post<T>(path, body, this.last.key);
    this.last = undefined;
    return created;
  }
}

export interface SSEEvent {
  type: string;
  [key: string]: unknown;
}

/**
 * POST to a Server-Sent-Events endpoint and invoke `onEvent` for each JSON
 * `data:` frame as it arrives. Used by the Streaming Playground to render
 * tokens as they stream in. Throws on non-2xx responses / network failures.
 */
export async function streamRequest(
  path: string,
  body: unknown,
  onEvent: (event: SSEEvent) => void,
): Promise<void> {
  const res = await send(path, { method: 'POST', body });
  if (!res.body) throw new Error('The answer was empty.');

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const frames = buffer.split('\n\n');
    buffer = frames.pop() ?? '';
    for (const frame of frames) {
      const dataLines = frame
        .split('\n')
        .filter((line) => line.startsWith('data:'))
        .map((line) => line.slice(5).trim());
      for (const data of dataLines) {
        if (!data) continue;
        try {
          onEvent(JSON.parse(data) as SSEEvent);
        } catch {
          // skip malformed events
        }
      }
    }
  }
}
