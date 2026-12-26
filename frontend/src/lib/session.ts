import { apiUrl } from './api';
import { toApiError } from './errors';

const ACCESS = 'access_token';
const REFRESH = 'refresh_token';
const DEMO_END = 'demo_ends_at';

/** An address on this site. GitHub Pages serves it under a base path. */
export function sitePath(path: string): string {
  return `${process.env.NEXT_PUBLIC_BASE_PATH || ''}${path}`;
}

export function isDemo(): boolean {
  return typeof window !== 'undefined' && localStorage.getItem(DEMO_END) !== null;
}

/** When the demo session ends, or null for a normal account. */
export function demoEnd(): Date | null {
  const value = typeof window === 'undefined' ? null : localStorage.getItem(DEMO_END);
  return value ? new Date(Number(value)) : null;
}

export const accessToken = (): string | null =>
  typeof window === 'undefined' ? null : localStorage.getItem(ACCESS);

export function keepTokens(tokens: { access_token: string; refresh_token: string }): void {
  localStorage.setItem(ACCESS, tokens.access_token);
  localStorage.setItem(REFRESH, tokens.refresh_token);
}

/** What the token says; only good for deciding what to show. */
export function tokenRole(): string | null {
  try {
    const claims = accessToken()!.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    return JSON.parse(atob(claims)).role ?? null;
  } catch {
    return null;
  }
}

/** A page of this site to go on to after signing in, or the dashboard. */
export function nextPage(value: unknown): string {
  return typeof value === 'string' && /^\/(?![/\\])/.test(value) ? value : '/dashboard';
}

/** Forget the session. Demo visitors have no login page to go back to. */
export function leave(reason?: 'expired'): void {
  let target = isDemo() ? `/${reason ? '?demo=ended' : ''}` : '/auth/login';
  if (reason && !isDemo()) {
    const base = process.env.NEXT_PUBLIC_BASE_PATH || '';
    const from = (window.location.pathname || '').slice(base.length);
    target += `?expired=1&next=${encodeURIComponent(from)}`;
  }
  for (const key of [ACCESS, REFRESH, DEMO_END]) localStorage.removeItem(key);
  window.location.href = sitePath(target);
}

/** Sign out here and end the session on the server. */
export async function signOut(): Promise<void> {
  const token = localStorage.getItem(REFRESH);
  if (token) {
    await fetch(apiUrl('/auth/logout'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ refresh_token: token }),
      signal: AbortSignal.timeout(3000),
    }).catch(() => {}); // leaving matters more
  }
  leave();
}

let renewing: Promise<boolean> | null = null;

async function exchange(rejected: string | null): Promise<boolean> {
  if (accessToken() !== rejected) return true; // another tab was first
  const token = localStorage.getItem(REFRESH);
  if (!token) return false;
  const res = await fetch(apiUrl('/auth/refresh'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ refresh_token: token }),
  });
  if (res.status === 401) return false;
  if (!res.ok) throw toApiError(res.status, res.statusText, await res.text());
  keepTokens(await res.json());
  return true;
}

/**
 * Get a new access token in place of a rejected one. False when the session is over.
 * A refresh token works once, so tabs take turns.
 */
export function renewSession(rejected: string | null): Promise<boolean> {
  const locks = typeof navigator === 'undefined' ? undefined : navigator.locks;
  renewing ??= (
    locks ? locks.request('scout-session', () => exchange(rejected)) : exchange(rejected)
  ).finally(() => {
    renewing = null;
  }) as Promise<boolean>;
  return renewing;
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Start a demo session. A free server sleeps when nobody uses it and takes up to
 * two minutes to start, so failures to connect are tried again for `patienceMs`.
 */
export async function enterDemo(patienceMs = 240_000, waitMs = 3_000): Promise<void> {
  const deadline = Date.now() + patienceMs;
  for (;;) {
    let res: Response | null = null;
    try {
      res = await fetch(apiUrl('/auth/demo'), {
        method: 'POST',
        signal: AbortSignal.timeout(Math.max(deadline - Date.now(), 1)),
      });
    } catch {
      // Not reachable yet.
    }
    if (res?.ok) {
      const data = await res.json();
      localStorage.removeItem(REFRESH);
      localStorage.setItem(ACCESS, data.access_token);
      localStorage.setItem(DEMO_END, String(Date.now() + data.expires_in * 1000));
      return;
    }
    if (res && ![502, 503, 504].includes(res.status)) {
      throw toApiError(res.status, res.statusText, await res.text());
    }
    if (Date.now() + waitMs >= deadline) {
      throw new Error('The demo server does not answer. Please try again later.');
    }
    await pause(waitMs);
  }
}
