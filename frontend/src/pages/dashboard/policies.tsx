import DashboardLayout from '../../components/DashboardLayout';
import Policies from '../../components/Policies';
import { Loaded, PageHeader } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

export default function DashboardPolicies() {
  const sources = useLoad(() => api.getAll<{ id: string; source_type: string; uri: string }>('/knowledge-sources'));
  return (
    <DashboardLayout>
      <PageHeader title="Policies" note="These apply to every chatbot. Policies for a single chatbot are on its own page." />
      <Loaded load={sources}>
        {(rows) => <Policies path="/policies" sources={rows} title="Organization policies" />}
      </Loaded>
    </DashboardLayout>
  );
}
