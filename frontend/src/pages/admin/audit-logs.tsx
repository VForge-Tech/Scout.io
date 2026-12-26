import { useState } from 'react';
import AdminLayout from '../../components/AdminLayout';
import { date, EmptyState, Loaded, PageHeader, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

interface Log {
  id: string;
  action: string;
  user_id: string | null;
  details: unknown;
  ip_address: string | null;
  timestamp: string;
}

const SIZE = 50;

export default function AuditLogs() {
  const [page, setPage] = useState(0);
  const logs = useLoad(() => api.get<Log[]>(`/admin/audit-logs?limit=${SIZE}&offset=${page * SIZE}`), [page], 10_000);
  return (
    <AdminLayout>
      <PageHeader title="Audit log" />
      <Loaded load={logs}>
        {(rows) => (
          <div className="card overflow-hidden">
            {rows.length === 0 ? (
              <EmptyState title="Nothing recorded here" />
            ) : (
              <Table label="Audit log" head={['Action', 'User', 'Details', 'Address', 'Time']}>
                {rows.map((log) => (
                  <tr key={log.id}>
                    <td className="whitespace-nowrap font-medium text-gray-900">{log.action}</td>
                    <td>{log.user_id?.slice(0, 8) ?? 'None'}</td>
                    <td className="max-w-xs truncate">{JSON.stringify(log.details)}</td>
                    <td>{log.ip_address ?? 'Unknown'}</td>
                    <td className="whitespace-nowrap">{date(log.timestamp, true)}</td>
                  </tr>
                ))}
              </Table>
            )}
          </div>
        )}
      </Loaded>
      <nav aria-label="Pages" className="mt-4 flex items-center justify-between">
        <button type="button" onClick={() => setPage(page - 1)} disabled={page === 0} className="btn-secondary">Previous</button>
        <span role="status" className="text-sm text-gray-600">Page {page + 1}</span>
        <button type="button" onClick={() => setPage(page + 1)} disabled={(logs.data?.length ?? 0) < SIZE} className="btn-secondary">Next</button>
      </nav>
    </AdminLayout>
  );
}
