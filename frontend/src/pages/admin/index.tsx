import AdminLayout from '../../components/AdminLayout';
import { Loaded, PageHeader, Skeleton, Stat } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

const STATS = [
  ['total_organizations', 'Organizations'],
  ['total_chatbots', 'Chatbots'],
  ['total_sessions', 'Sessions'],
  ['total_messages', 'Messages'],
  ['total_tokens_used', 'Tokens used'],
  ['total_api_keys', 'API keys'],
  ['total_policies', 'Policies'],
  ['total_knowledge_sources', 'Knowledge sources'],
  ['total_llm_calls', 'Model calls'],
];
const GRID = 'grid gap-6 md:grid-cols-3';

export default function AdminDashboard() {
  const stats = useLoad(() => api.get<Record<string, number>>('/admin/stats'), [], 10_000);
  return (
    <AdminLayout>
      <PageHeader title="Platform statistics" />
      <Loaded load={stats} skeleton={<Skeleton rows={STATS.length} height="h-24" className={GRID} />}>
        {(data) => <div className={GRID}>{STATS.map(([key, label]) => <Stat key={key} label={label} value={data[key] ?? 0} />)}</div>}
      </Loaded>
    </AdminLayout>
  );
}
