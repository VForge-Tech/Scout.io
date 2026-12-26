import DashboardLayout from '../../components/DashboardLayout';
import { Badge, date, Loaded, PageHeader, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

interface Member {
  id: string;
  email: string;
  full_name: string | null;
  role: string;
  is_active: boolean;
  mfa_enabled: boolean;
  created_at: string;
}

export default function DashboardTeam() {
  const members = useLoad(() => api.getAll<Member>('/organizations/me/members'));
  return (
    <DashboardLayout>
      <PageHeader title="Team" note="Everyone with an account in this organization. Inviting people is not available yet." />
      <Loaded load={members}>
        {(rows) => (
          <div className="card overflow-hidden">
            <Table label="Members" head={['Name', 'Role', 'Two-factor', 'Status', 'Joined']}>
              {rows.map((member) => (
                <tr key={member.id}>
                  <td>
                    <div className="font-medium text-gray-900">{member.full_name || member.email}</div>
                    {member.full_name && <div>{member.email}</div>}
                  </td>
                  <td>{member.role}</td>
                  <td>{member.mfa_enabled ? 'On' : 'Off'}</td>
                  <td><Badge tone={member.is_active ? 'success' : 'neutral'}>{member.is_active ? 'Active' : 'Inactive'}</Badge></td>
                  <td className="whitespace-nowrap">{date(member.created_at)}</td>
                </tr>
              ))}
            </Table>
          </div>
        )}
      </Loaded>
    </DashboardLayout>
  );
}
