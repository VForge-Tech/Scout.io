import { useState } from 'react';
import AdminLayout from '../../components/AdminLayout';
import { useToast } from '../../components/Toasts';
import { Field, Loaded, Notice, PageHeader, Skeleton } from '../../components/ui';
import { api } from '../../lib/api';
import { fieldError } from '../../lib/errors';
import { useLoad, useSubmit } from '../../lib/hooks';

interface Config {
  key: string;
  value: unknown;
  description: string | null;
}

// Shown until something has been saved.
const DEFAULTS: Config[] = [
  { key: 'default_behaviour', value: { behaviour: 'balanced' }, description: 'Default chatbot behaviour' },
  { key: 'rate_limits', value: { per_ip: '100/minute', per_org: '1000/minute' }, description: 'Rate limits' },
  { key: 'max_file_size_mb', value: { max_size: 50 }, description: 'Largest upload in MB' },
];

export default function AdminSettings() {
  const configs = useLoad(() => api.getAll<Config>('/admin/system-config'));
  return (
    <AdminLayout>
      <PageHeader title="System settings" />
      <Loaded load={configs} skeleton={<Skeleton rows={3} height="h-40" className="space-y-4" />}>
        {(rows) => (
          <div className="space-y-4">
            {(rows.length ? rows : DEFAULTS).map((config) => <Setting key={config.key} config={config} onSaved={configs.reload} />)}
          </div>
        )}
      </Loaded>
    </AdminLayout>
  );
}

function Setting({ config, onSaved }: { config: Config; onSaved: () => void }) {
  const toast = useToast();
  const saved = JSON.stringify(config.value, null, 2);
  const [text, setText] = useState<string | null>(null);
  const form = useSubmit(async () => {
    let value: unknown;
    try {
      value = JSON.parse(text!);
    } catch {
      throw fieldError('value', 'This is not valid JSON.');
    }
    await api.put(`/admin/system-config/${config.key}`, value);
    onSaved();
    setText(null);
    toast(`"${config.key}" was saved.`);
  });
  return (
    <form ref={form.form} onSubmit={form.submit} className="card space-y-3 p-6">
      <div className="flex items-start justify-between">
        <div>
          <h2 className="section-title">{config.key}</h2>
          {config.description && <p className="text-sm text-gray-600">{config.description}</p>}
        </div>
        {text === null && <button type="button" onClick={() => setText(saved)} className="link text-sm" aria-label={`Edit ${config.key}`}>Edit</button>}
      </div>
      {text === null ? (
        <pre className="code">{saved}</pre>
      ) : (
        <>
          {form.error && !form.fields.value && <Notice className="">{form.error.message}</Notice>}
          <Field label="Value (JSON)" error={form.fields.value}>
            {(props) => <textarea {...props} className="input font-mono text-sm" rows={5} autoFocus value={text} onChange={(e) => setText(e.target.value)} />}
          </Field>
          <div className="flex gap-3">
            <button type="submit" disabled={form.busy} className="btn-primary">Save</button>
            <button type="button" onClick={() => { setText(null); form.clear(); }} className="btn-secondary">Cancel</button>
          </div>
        </>
      )}
    </form>
  );
}
