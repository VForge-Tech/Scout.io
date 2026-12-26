import { useState } from 'react';
import AdminLayout from '../../components/AdminLayout';
import Dialog from '../../components/Dialog';
import { useToast } from '../../components/Toasts';
import { Badge, date, Loaded, Notice, PageHeader, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad, useSubmit } from '../../lib/hooks';

interface Organization {
  id: string;
  name: string;
  created_at: string;
  suspended_at: string | null;
}

export default function AdminOrganizations() {
  const organizations = useLoad(() => api.getAll<Organization>('/admin/organizations'), [], 10_000);
  const [changing, setChanging] = useState<Organization | null>(null);
  return (
    <AdminLayout>
      <PageHeader title="Organizations" />
      <Loaded load={organizations}>
        {(rows) => (
          <div className="card overflow-hidden">
            <Table label="Organizations" head={['Name', 'Status', 'Created', 'Actions']}>
              {rows.map((org) => (
                <tr key={org.id}>
                  <td className="font-medium text-gray-900">{org.name}</td>
                  <td><Badge tone={org.suspended_at ? 'error' : 'success'}>{org.suspended_at ? 'Suspended' : 'Active'}</Badge></td>
                  <td className="whitespace-nowrap">{date(org.created_at)}</td>
                  <td>
                    <button
                      type="button"
                      onClick={() => setChanging(org)}
                      className={org.suspended_at ? 'link' : 'link-danger'}
                      aria-label={`${org.suspended_at ? 'Lift suspension of' : 'Suspend'} ${org.name}`}
                    >
                      {org.suspended_at ? 'Lift suspension' : 'Suspend'}
                    </button>
                  </td>
                </tr>
              ))}
            </Table>
          </div>
        )}
      </Loaded>
      {changing && <Suspension organization={changing} onClose={() => setChanging(null)} onChanged={organizations.reload} />}
    </AdminLayout>
  );
}

function Suspension({ organization, onClose, onChanged }: { organization: Organization; onClose: () => void; onChanged: () => void }) {
  const toast = useToast();
  const suspend = !organization.suspended_at;
  const form = useSubmit(async () => {
    await api.patch(`/admin/organizations/${organization.id}`, { suspended: suspend });
    onChanged();
    onClose();
    toast(suspend ? `"${organization.name}" is suspended.` : `"${organization.name}" is active again.`);
  });
  const action = suspend ? 'Suspend' : 'Lift suspension';
  return (
    <Dialog title={suspend ? 'Suspend organization' : 'Lift suspension'} onClose={onClose}>
      {form.error && <Notice>{form.error.message}</Notice>}
      <p className="text-sm text-gray-600">
        {suspend
          ? `People in "${organization.name}" and their chatbots lose access until the suspension is lifted.`
          : `"${organization.name}" and its chatbots work again at once.`}
      </p>
      <div className="mt-6 flex justify-end gap-3">
        <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
        <button type="button" onClick={() => form.submit()} disabled={form.busy} className={suspend ? 'btn-danger' : 'btn-primary'}>{action}</button>
      </div>
    </Dialog>
  );
}
