import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import { asApiError } from '../lib/errors';

interface Toast {
  id: number;
  text: string;
  error?: boolean;
  undo?: () => Promise<unknown>;
}

type Show = (text: string, options?: { error?: boolean; undo?: () => Promise<unknown> }) => void;

const PLAIN_MS = 6000;
const UNDO_MS = 10 * 60_000; // as long as the API can bring something back
const AT_MOST = 3;

const ToastContext = createContext<Show>(() => {});

/** Say that something happened. With `undo` it stays until it is used or dismissed. */
export const useToast = () => useContext(ToastContext);

function focusPage() {
  document.getElementById('main')?.focus();
}

export function Toasts({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const ids = useRef(0);

  const show = useCallback<Show>((text, options = {}) => {
    setToasts((all) => [...all, { id: ++ids.current, text, ...options }].slice(-AT_MOST));
  }, []);
  const close = useCallback((id: number) => setToasts((all) => all.filter((toast) => toast.id !== id)), []);

  return (
    <ToastContext.Provider value={show}>
      {children}
      <section aria-label="Notifications" className="fixed bottom-4 left-4 right-4 z-50 mx-auto max-w-md space-y-2 pointer-events-none">
        {/* Both stay in the page, because only changes inside a live region are read out. */}
        {[false, true].map((error) => (
          <div key={String(error)} role={error ? 'alert' : 'status'} className="space-y-2">
            {toasts.filter((toast) => !!toast.error === error).map((toast) => (
              <Message key={toast.id} toast={toast} close={close} show={show} />
            ))}
          </div>
        ))}
      </section>
    </ToastContext.Provider>
  );
}

function Message({ toast, close, show }: { toast: Toast; close: (id: number) => void; show: Show }) {
  const [held, setHeld] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (held) return;
    const timer = setTimeout(() => close(toast.id), toast.undo ? UNDO_MS : PLAIN_MS);
    return () => clearTimeout(timer);
  }, [held, toast, close]);

  // The button that was pressed has often gone with the thing it removed.
  useEffect(() => {
    if (document.activeElement === document.body) focusPage();
  }, []);

  const undo = async () => {
    setBusy(true);
    try {
      await toast.undo!();
    } catch (e) {
      show(asApiError(e).message, { error: true });
    }
    close(toast.id);
    focusPage();
  };

  return (
    <div
      onMouseEnter={() => setHeld(true)}
      onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
      className={`pointer-events-auto flex items-center gap-4 rounded-lg px-4 py-3 text-sm text-white shadow-lg ${
        toast.error ? 'bg-red-800' : 'bg-gray-800 border border-gray-600'
      }`}
    >
      <p className="flex-1 min-w-0 break-words">{toast.text}</p>
      {toast.undo && (
        <button type="button" onClick={undo} disabled={busy} className="font-semibold underline focus-visible:outline-white">
          Undo
        </button>
      )}
      <button
        type="button"
        onClick={() => {
          close(toast.id);
          focusPage();
        }}
        className="focus-visible:outline-white"
      >
        <span className="sr-only">Dismiss</span>
        <svg aria-hidden="true" viewBox="0 0 20 20" className="h-4 w-4" stroke="currentColor" strokeWidth="2">
          <path d="M4 4l12 12M16 4L4 16" />
        </svg>
      </button>
    </div>
  );
}
