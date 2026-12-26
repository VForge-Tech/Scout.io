import { useRef, useState } from 'react';
import { api, Once } from '../lib/api';
import { fieldError } from '../lib/errors';
import { useLoad, useRemove, useSubmit } from '../lib/hooks';
import { sourceName } from '../lib/sourceName';
import Dialog from './Dialog';
import { useToast } from './Toasts';
import { EmptyState, Field, Loaded, Notice, Skeleton } from './ui';

interface Policy {
  id: string;
  name: string;
  policy_type: string;
  rules: { allowed_source_ids?: string[]; blocked_terms?: string[] };
}

interface Source {
  id: string;
  source_type: string;
  uri: string;
  config?: Record<string, unknown>;
}

const TYPE_NAMES: Record<string, string> = { source_filter: 'Source filter', content_filter: 'Content filter' };

const summary = ({ policy_type, rules }: Policy) =>
  policy_type === 'source_filter'
    ? `${rules.allowed_source_ids?.length ?? 0} allowed sources`
    : `${rules.blocked_terms?.length ?? 0} blocked terms`;

/** The policies at one address of the API: of a chatbot, or of the whole organization. */
export default function Policies({ path, sources, title }: { path: string; sources: Source[]; title: string }) {
  const policies = useLoad(() => api.getAll<Policy>(path), [path]);
  const remove = useRemove();
  const [editing, setEditing] = useState<Policy | 'new' | null>(null);

  return (
    <section className="card mb-8" aria-label={title}>
      <div className="flex items-center justify-between gap-3 p-6 pb-4">
        <h2 className="section-title">{title}</h2>
        <button type="button" onClick={() => setEditing('new')} className="btn-primary">Add policy</button>
      </div>
      <Loaded load={policies} skeleton={<Skeleton rows={1} className="px-6 pb-6" />}>
        {(rows) =>
          rows.length === 0 ? (
            <EmptyState title="No policies yet">
              <p>A policy limits which sources are used, or keeps passages with certain words out of answers.</p>
            </EmptyState>
          ) : (
            <ul className="divide-y divide-gray-200 px-6 pb-2">
              {rows.map((policy) => (
                <li key={policy.id} className="flex items-center justify-between gap-4 py-3">
                  <div className="min-w-0">
                    <p className="font-medium text-gray-900">{policy.name}</p>
                    <p className="text-sm text-gray-600">
                      {TYPE_NAMES[policy.policy_type] ?? policy.policy_type}, {summary(policy)}
                    </p>
                  </div>
                  <div className="flex gap-4 text-sm">
                    <button type="button" onClick={() => setEditing(policy)} className="link" aria-label={`Edit ${policy.name}`}>Edit</button>
                    <button type="button" onClick={() => remove(`${path}/${policy.id}`, `"${policy.name}"`)} className="link-danger" aria-label={`Delete ${policy.name}`}>
                      Delete
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          )
        }
      </Loaded>
      {editing && (
        <PolicyForm
          path={path}
          policy={editing === 'new' ? null : editing}
          sources={sources}
          onClose={() => setEditing(null)}
          onSaved={policies.reload}
        />
      )}
    </section>
  );
}

function PolicyForm({ path, policy, sources, onClose, onSaved }: {
  path: string;
  policy: Policy | null;
  sources: Source[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const toast = useToast();
  const once = useRef(new Once());
  const [type, setType] = useState(policy?.policy_type ?? 'content_filter');
  const [name, setName] = useState(policy?.name ?? '');
  const [allowed, setAllowed] = useState(policy?.rules.allowed_source_ids ?? []);
  const [terms, setTerms] = useState((policy?.rules.blocked_terms ?? []).join(', '));

  const form = useSubmit(async () => {
    const blocked = terms.split(',').map((term) => term.trim()).filter(Boolean);
    if (type === 'content_filter' && !blocked.length) throw fieldError('terms', 'Enter at least one word.');
    const rules = type === 'source_filter' ? { allowed_source_ids: allowed } : { blocked_terms: blocked };
    if (policy) await api.put(`${path}/${policy.id}`, { name, rules });
    else await once.current.post(path, { name, policy_type: type, rules });
    onSaved();
    onClose();
    toast('The policy was saved.');
  });

  return (
    <Dialog title={policy ? 'Edit policy' : 'Add policy'} wide onClose={onClose}>
      <form ref={form.form} onSubmit={form.submit} className="space-y-4">
        {form.error && <Notice className="">{form.error.message}</Notice>}
        <Field label="Name" required error={form.fields.name}>
          {(props) => <input {...props} type="text" maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <Field label="Type" hint={policy ? 'The type of a saved policy cannot be changed.' : undefined}>
          {(props) => (
            <select {...props} disabled={!!policy} value={type} onChange={(e) => setType(e.target.value)}>
              {Object.entries(TYPE_NAMES).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          )}
        </Field>
        {type === 'source_filter' ? (
          <fieldset>
            <legend className="label">Allowed sources</legend>
            {sources.length === 0 ? (
              <p className="text-sm text-gray-600">Add knowledge sources first.</p>
            ) : (
              <div className="max-h-48 space-y-2 overflow-y-auto rounded-lg border p-3">
                {sources.map((source) => (
                  <label key={source.id} className="flex items-start gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={allowed.includes(source.id)}
                      onChange={(e) => setAllowed(e.target.checked ? [...allowed, source.id] : allowed.filter((id) => id !== source.id))}
                      className="mt-0.5 h-4 w-4 shrink-0 accent-amber-700"
                    />
                    <span className="min-w-0 break-words">{sourceName(source)} ({source.source_type})</span>
                  </label>
                ))}
              </div>
            )}
            <p className="hint">Answers use only the selected sources. With none selected, all are used.</p>
          </fieldset>
        ) : (
          <Field label="Blocked terms" required error={form.fields.terms} hint="Separated by commas. Passages that contain one of them are left out of answers.">
            {(props) => <textarea {...props} rows={3} value={terms} onChange={(e) => setTerms(e.target.value)} />}
          </Field>
        )}
        <div className="flex justify-end gap-3 border-t pt-4">
          <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
          <button type="submit" disabled={form.busy} className="btn-primary">{form.busy ? 'Saving...' : 'Save policy'}</button>
        </div>
      </form>
    </Dialog>
  );
}
