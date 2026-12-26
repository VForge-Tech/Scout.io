import { apiUrl, extractApiError } from './api';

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

/** Forget the session. Demo visitors have no login page to go back to. */
export function leave(reason?: 'expired'): void {
  const target = isDemo() ? `/${reason ? '?demo=ended' : ''}` : '/auth/login';
  for (const key of ['access_token', 'refresh_token', DEMO_END]) localStorage.removeItem(key);
  window.location.href = sitePath(target);
}

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

/**
 * Start a demo session. A free server sleeps when nobody uses it and takes about
 * a minute to start, so failures to connect are tried again for `patienceMs`.
 */
export async function enterDemo(patienceMs = 120_000, waitMs = 3_000): Promise<void> {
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
      localStorage.removeItem('refresh_token');
      localStorage.setItem('access_token', data.access_token);
      localStorage.setItem(DEMO_END, String(Date.now() + data.expires_in * 1000));
      return;
    }
    if (res && ![502, 503, 504].includes(res.status)) throw new Error(await extractApiError(res));
    if (Date.now() + waitMs >= deadline) {
      throw new Error('The demo server does not answer. Please try again later.');
    }
    await pause(waitMs);
  }
}
