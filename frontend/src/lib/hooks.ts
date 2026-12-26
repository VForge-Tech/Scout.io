import { useCallback, useEffect, useRef, useState } from 'react';
import { useToast } from '../components/Toasts';
import { api } from './api';
import { ApiError, asApiError } from './errors';

const CHANGED = 'scout:changed';

export interface Load<T> {
  data: T | null;
  /** Set only while there is nothing to show. */
  error: string | null;
  reload: () => Promise<void>;
  setData: (data: T) => void;
}

/**
 * Load something for a page, again when `deps` change and every `pollMs`. A failed
 * poll keeps the last data; an answer that was overtaken by a newer one is dropped.
 */
export function useLoad<T>(load: () => Promise<T>, deps: unknown[] = [], pollMs = 0): Load<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);
  const current = useRef(load);
  current.current = load;

  const reload = useCallback(async () => {
    const turn = ++latest.current;
    try {
      const loaded = await current.current();
      if (turn !== latest.current) return;
      setData(loaded);
      setError(null);
    } catch (e) {
      if (turn === latest.current) setError(asApiError(e).message);
    }
  }, []);

  useEffect(() => {
    setData(null);
    setError(null);
    reload();
    const timer = pollMs ? setInterval(() => document.hidden || reload(), pollMs) : undefined;
    const changed = (event: Event) => (event as CustomEvent<Promise<void>[]>).detail.push(reload());
    window.addEventListener(CHANGED, changed);
    return () => {
      window.removeEventListener(CHANGED, changed);
      clearInterval(timer);
      latest.current++;
    };
  }, [...deps, pollMs, reload]);

  return { data, error: data === null ? error : null, reload, setData };
}

/** State of a form: busy, and what was wrong with it. Moves focus to the first wrong field. */
export function useSubmit(action: () => Promise<void>) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const form = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (error) form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus();
  }, [error]);

  const submit = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(asApiError(e));
    } finally {
      setBusy(false);
    }
  };

  return { form, busy, error, fields: error?.fields ?? {}, submit, clear: () => setError(null) };
}

/** Have everything on the page load again, and wait for it. */
async function reloadAll() {
  const loads: Promise<void>[] = [];
  window.dispatchEvent(new CustomEvent(CHANGED, { detail: loads }));
  await Promise.all(loads);
}

/** Delete something and offer to bring it back. Pages that show it load again. */
export function useRemove() {
  const toast = useToast();
  return async (path: string, name: string) => {
    try {
      await api.delete(path);
    } catch (e) {
      toast(asApiError(e).message, { error: true });
      return false;
    }
    // First the row goes, then the message comes: it looks after the focus of a button that is gone.
    await reloadAll();
    toast(`${name} was deleted.`, {
      undo: async () => {
        await api.post(`${path}/restore`);
        await reloadAll();
      },
    });
    return true;
  };
}
