import { useRef, useState } from 'react';
import CopyButton from '../../components/CopyButton';
import DeveloperLayout from '../../components/DeveloperLayout';
import Dialog from '../../components/Dialog';
import { useToast } from '../../components/Toasts';
import { Badge, date, EmptyState, Field, Loaded, Notice, PageHeader, Table } from '../../components/ui';
import { api, Once } from '../../lib/api';
import { useLoad, useSubmit } from '../../lib/hooks';

interface Key {
  id: string;
  name: string;
  key_prefix: string;
  is_active: boolean;
  expires_at: string | null;
}

interface NewKey {
  id: string;
  full_key: string;
}

export default function ApiKeysPage() {
  const keys = useLoad(() => api.getAll<Key>('/developer/api-keys'));
  const [creating, setCreating] = useState(false);
  const [revoking, setRevoking] = useState<Key | null>(null);
  const [created, setCreated] = useState<NewKey | null>(null);

  return (
    <DeveloperLayout>
      <PageHeader title="API keys">
        <button type="button" onClick={() => setCreating(true)} className="btn-primary">Create key</button>
      </PageHeader>
      {created && (
        <Notice tone="warning">
          <h2 className="font-medium">Copy the new key now</h2>
          <p className="mb-3 mt-1">It is not shown again.</p>
          <code aria-label="New key" className="code mb-3 break-all text-gray-900">{created.full_key}</code>
          <div className="flex gap-3">
            <CopyButton text={created.full_key} />
            <button type="button" onClick={() => setCreated(null)} className="btn-secondary">I have saved it</button>
          </div>
        </Notice>
      )}
      <Loaded load={keys}>
        {(rows) => (
          <div className="card overflow-hidden">
            {rows.length === 0 ? (
              <EmptyState title="No API keys yet"><p>Your programs need one to use the API.</p></EmptyState>
            ) : (
              <Table label="API keys" head={['Name', 'Starts with', 'Status', 'Expires', 'Actions']}>
                {rows.map((key) => (
                  <tr key={key.id}>
                    <td className="font-medium text-gray-900">{key.name}</td>
                    <td className="font-mono">{key.key_prefix}...</td>
                    <td><Badge tone={key.is_active ? 'success' : 'neutral'}>{key.is_active ? 'Active' : 'Revoked'}</Badge></td>
                    <td className="whitespace-nowrap">{date(key.expires_at)}</td>
                    <td>
                      {key.is_active && (
                        <button type="button" onClick={() => setRevoking(key)} className="link-danger" aria-label={`Revoke ${key.name}`}>Revoke</button>
                      )}
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </div>
        )}
      </Loaded>
      {creating && <CreateKey onClose={() => setCreating(false)} onCreated={(key) => { setCreated(key); keys.reload(); }} />}
      {revoking && <RevokeKey apiKey={revoking} onClose={() => setRevoking(null)} onRevoked={() => { if (created?.id === revoking.id) setCreated(null); keys.reload(); }} />}
    </DeveloperLayout>
  );
}

function CreateKey({ onClose, onCreated }: { onClose: () => void; onCreated: (key: NewKey) => void }) {
  const once = useRef(new Once());
  const [name, setName] = useState('');
  const form = useSubmit(async () => {
    onCreated(await once.current.post<NewKey>('/developer/api-keys', { name, expires_in_days: 365 }));
    onClose();
  });
  return (
    <Dialog title="Create API key" onClose={onClose}>
      <form ref={form.form} onSubmit={form.submit} className="space-y-4">
        {form.error && <Notice className="">{form.error.message}</Notice>}
        <Field label="Name" required hint="Where the key is used. It is valid for one year." error={form.fields.name}>
          {(props) => <input {...props} type="text" maxLength={255} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <div className="flex justify-end gap-3">
          <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
          <button type="submit" disabled={form.busy} className="btn-primary">{form.busy ? 'Creating...' : 'Create key'}</button>
        </div>
      </form>
    </Dialog>
  );
}

function RevokeKey({ apiKey, onClose, onRevoked }: { apiKey: Key; onClose: () => void; onRevoked: () => void }) {
  const toast = useToast();
  const form = useSubmit(async () => {
    await api.delete(`/developer/api-keys/${apiKey.id}`);
    onRevoked();
    onClose();
    toast(`The key "${apiKey.name}" was revoked.`);
  });
  return (
    <Dialog title="Revoke API key" onClose={onClose}>
      {form.error && <Notice>{form.error.message}</Notice>}
      <p className="text-sm text-gray-600">
        Programs that use &quot;{apiKey.name}&quot; are refused from now on. This cannot be undone.
      </p>
      <div className="mt-6 flex justify-end gap-3">
        <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
        <button type="button" onClick={() => form.submit()} disabled={form.busy} className="btn-danger">Revoke</button>
      </div>
    </Dialog>
  );
}
