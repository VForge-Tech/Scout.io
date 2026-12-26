import Head from 'next/head';
import React, { useId } from 'react';
import type { Load } from '../lib/hooks';

/** The title of a page, for the reader and for the browser tab. */
export function PageHeader({ title, note, children }: { title: string; note?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 mb-6">
      <Head>
        <title>{`${title} - Scout.io`}</title>
      </Head>
      <div>
        <h1 className="text-2xl font-bold text-gray-900">{title}</h1>
        {note && <p className="mt-1 text-sm text-gray-600">{note}</p>}
      </div>
      {children && <div className="flex flex-wrap gap-3">{children}</div>}
    </div>
  );
}

const TONES = {
  error: 'bg-red-50 text-red-800 border-red-200',
  warning: 'bg-amber-50 text-amber-900 border-amber-200',
  success: 'bg-green-50 text-green-800 border-green-200',
  info: 'bg-blue-50 text-blue-800 border-blue-200',
  neutral: 'bg-gray-100 text-gray-700 border-gray-200',
  purple: 'bg-purple-50 text-purple-800 border-purple-200',
};
export type Tone = keyof typeof TONES;

/** A message in the page. Errors are read out at once. */
export function Notice({ tone = 'error', children, className = 'mb-6' }: { tone?: Tone; children: React.ReactNode; className?: string }) {
  return (
    <div role={tone === 'error' ? 'alert' : undefined} className={`border rounded-lg px-4 py-3 text-sm ${TONES[tone]} ${className}`}>
      {children}
    </div>
  );
}

export function Badge({ tone = 'neutral', children }: { tone?: Tone; children: React.ReactNode }) {
  return (
    <span className={`inline-block border px-2 py-0.5 rounded-full text-xs font-medium whitespace-nowrap ${TONES[tone]}`}>
      {children}
    </span>
  );
}

interface FieldProps {
  id: string;
  className: string;
  required?: boolean;
  'aria-invalid'?: true;
  'aria-describedby'?: string;
}

/** A labelled control with its hint and its error, tied together for screen readers. */
export function Field({ label, hint, error, required, children }: {
  label: string;
  hint?: React.ReactNode;
  error?: string;
  required?: boolean;
  children: (props: FieldProps) => React.ReactNode;
}) {
  const id = useId();
  const described = [error && `${id}-error`, hint && `${id}-hint`].filter(Boolean).join(' ');
  return (
    <div>
      <label className="label" htmlFor={id}>
        {label}
        {required && <span className="font-normal text-gray-600"> (required)</span>}
      </label>
      {children({
        id,
        className: 'input',
        required,
        'aria-invalid': error ? true : undefined,
        'aria-describedby': described || undefined,
      })}
      {error && <p id={`${id}-error`} className="mt-1 text-sm text-red-700">{error}</p>}
      {hint && <p id={`${id}-hint`} className="hint">{hint}</p>}
    </div>
  );
}

/** One choice of several, with a description for each. */
export function Choices({ label, name, options, value, onChange }: {
  label: string;
  name: string;
  options: { value: string; label: string; description: string }[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <fieldset>
      <legend className="label">{label}</legend>
      <div className="space-y-3">
        {options.map((option) => (
          <label
            key={option.value}
            className={`flex items-start p-4 border rounded-lg cursor-pointer ${
              value === option.value ? 'border-amber-600 bg-amber-50' : 'border-gray-300'
            }`}
          >
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              onChange={() => onChange(option.value)}
              className="mt-1 mr-3 h-4 w-4 accent-amber-700"
            />
            <span>
              <span className="block font-medium text-gray-900">{option.label}</span>
              <span className="block text-sm text-gray-600">{option.description}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** A table that scrolls sideways inside its card on small screens. */
export function Table({ label, head, children }: { label: string; head: string[]; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto" role="region" aria-label={label} tabIndex={0}>
      <table className="table">
        <thead>
          <tr>{head.map((title) => <th key={title} scope="col">{title}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-gray-200">{children}</tbody>
      </table>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="p-10 text-center">
      <p className="font-medium text-gray-900">{title}</p>
      {children && <div className="mt-2 text-sm text-gray-600 space-y-4">{children}</div>}
    </div>
  );
}

/** Grey bars in the place of what is coming. The waiting itself is announced once. */
export function Skeleton({ rows = 3, height = 'h-14', className = 'space-y-3' }: { rows?: number; height?: string; className?: string }) {
  return (
    <div role="status">
      <span className="sr-only">Loading</span>
      <div aria-hidden="true" className={className}>
        {Array.from({ length: rows }, (_, i) => <span key={i} className={`skeleton ${height}`} />)}
      </div>
    </div>
  );
}

/** Waiting, a failure with a way to try again, or what was loaded. */
export function Loaded<T>({ load, skeleton, children }: { load: Load<T>; skeleton?: React.ReactNode; children: (data: T) => React.ReactNode }) {
  if (load.data !== null) return <>{children(load.data)}</>;
  if (load.error === null) return <>{skeleton ?? <Skeleton />}</>;
  return (
    <Notice>
      <p>{load.error}</p>
      <button type="button" onClick={load.reload} className="mt-2 font-medium underline">Try again</button>
    </Notice>
  );
}

export function Stat({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <div className="card p-5">
      <p className="text-sm text-gray-600">{label}</p>
      <p className="mt-1 text-2xl font-bold text-gray-900">
        {typeof value === 'number' ? value.toLocaleString() : value}
      </p>
      {note && <p className="mt-1 text-xs text-gray-600">{note}</p>}
    </div>
  );
}

export function date(value: string | null | undefined, withTime = false): string {
  const when = value ? new Date(value) : null;
  if (!when || isNaN(when.getTime())) return 'Never';
  return withTime
    ? when.toLocaleString()
    : when.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}
