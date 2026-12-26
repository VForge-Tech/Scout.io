import AdminLayout from '../../components/AdminLayout';
import { Badge, Loaded, PageHeader, type Tone } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

interface Health {
  status: string;
  services: Record<string, { status: string; error?: string }>;
}

const TONES: Record<string, Tone> = { healthy: 'success', degraded: 'warning' };

export default function SystemHealth() {
  const health = useLoad(() => api.get<Health>('/admin/health'));
  return (
    <AdminLayout>
      <PageHeader title="System health">
        <button type="button" onClick={health.reload} className="btn-secondary">Check again</button>
      </PageHeader>
      <Loaded load={health}>
        {({ status, services }) => (
          <>
            <p role="status" className="mb-6">Overall: <Badge tone={TONES[status] ?? 'error'}>{status}</Badge></p>
            <ul className="grid gap-4 md:grid-cols-2">
              {Object.entries(services).map(([name, service]) => (
                <li key={name} className="card p-6">
                  <div className="flex items-center justify-between">
                    <h2 className="section-title">{name}</h2>
                    <Badge tone={TONES[service.status] ?? 'error'}>{service.status}</Badge>
                  </div>
                  {service.error && <p className="mt-2 text-sm text-red-700">{service.error}</p>}
                </li>
              ))}
            </ul>
          </>
        )}
      </Loaded>
    </AdminLayout>
  );
}
