import { useCallback, useEffect, useState } from 'react';
import { fetchArray, api } from '../../lib/api';
import { usePolling } from '../../lib/usePolling';
import AdminLayout from '../../components/AdminLayout';

export default function AdminOrganizations() {
  const [orgs, setOrgs] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    setMounted(true);
  }, []);

  const fetchOrgs = useCallback(async () => {
    if (!mounted) return;
    try {
      setError(null);
      const data = await fetchArray<any>('/admin/organizations');
      setOrgs(data);
    } catch (e: any) {
      setError(e.message);
    }
  }, [mounted]);

  useEffect(() => {
    if (!mounted) return;
    let cancelled = false;
    (async () => {
      try {
        setLoading(true);
        await fetchOrgs();
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [mounted, fetchOrgs]);

  usePolling(fetchOrgs);

  const setSuspended = async (id: string, suspended: boolean) => {
    try {
      await api.patch(`/admin/organizations/${id}`, { suspended });
      await fetchOrgs();
    } catch (e: any) {
      setError(e.message);
    }
  };

  return (
    <AdminLayout>
      <h2 className="text-2xl font-bold text-gray-900 mb-6">Organizations</h2>
      {loading && <p className="text-gray-500">Loading...</p>}
      {error && <p className="text-red-500 mb-4">{error}</p>}
      {!loading && !error && (
        <div className="bg-white rounded-lg shadow overflow-hidden">
          <table className="min-w-full divide-y divide-gray-200">
            <thead className="bg-gray-50">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Name</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Created</th>
                <th className="px-6 py-3 text-left text-xs font-medium text-gray-500 uppercase">Actions</th>
              </tr>
            </thead>
            <tbody className="bg-white divide-y divide-gray-200">
              {orgs.map((org: any) => (
                <tr key={org.id}>
                  <td className="px-6 py-4 whitespace-nowrap text-sm font-medium text-gray-900">
                    {org.name}
                    {org.suspended_at && <span className="ml-2 text-red-600">(suspended)</span>}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm text-gray-500">
                    {org.created_at ? new Date(org.created_at).toLocaleDateString() : '—'}
                  </td>
                  <td className="px-6 py-4 whitespace-nowrap text-sm">
                    <button
                      onClick={() => setSuspended(org.id, !org.suspended_at)}
                      className={
                        org.suspended_at
                          ? 'text-blue-600 hover:text-blue-900'
                          : 'text-red-600 hover:text-red-900'
                      }
                    >
                      {org.suspended_at ? 'Lift suspension' : 'Suspend'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </AdminLayout>
  );
}
