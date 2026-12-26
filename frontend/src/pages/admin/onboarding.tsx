import AdminLayout from '../../components/AdminLayout';
import { Badge, date, EmptyState, Loaded, PageHeader, Stat, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

interface Funnel {
  summary: Record<string, number>;
  funnel: {
    organization_id: string;
    name: string;
    created_at: string | null;
    steps_completed: string[];
    has_chatbot: boolean;
    has_knowledge_source: boolean;
    has_widget_session: boolean;
    has_teammate: boolean;
  }[];
  feedback: {
    id: string;
    org_name: string | null;
    rating: string | null;
    message: string | null;
    context: string | null;
    timestamp: string | null;
  }[];
}

const SUMMARY = [
  ['total_organizations', 'Organizations'],
  ['with_chatbot', 'Created a chatbot'],
  ['with_knowledge_source', 'Added a source'],
  ['with_widget_session', 'Tested the widget'],
  ['with_teammate', 'Have a teammate'],
  ['feedback_up', 'Good feedback'],
  ['feedback_down', 'Bad feedback'],
];

const STEPS: Record<string, string> = {
  create_chatbot: 'Chatbot',
  add_knowledge_source: 'Knowledge source',
  test_widget: 'Widget test',
  invite_teammate: 'Teammate',
};

const yesNo = (value: boolean) => <Badge tone={value ? 'success' : 'neutral'}>{value ? 'Yes' : 'No'}</Badge>;

export default function AdminOnboarding() {
  const load = useLoad(() => api.get<Funnel>('/admin/onboarding/funnel?limit=200'));
  return (
    <AdminLayout>
      <PageHeader title="Onboarding and feedback" />
      <Loaded load={load}>
        {({ summary, funnel, feedback }) => (
          <>
            <div className="mb-8 grid grid-cols-2 gap-6 md:grid-cols-4">
              {SUMMARY.map(([key, label]) => <Stat key={key} label={label} value={summary[key] ?? 0} />)}
            </div>
            <section className="card mb-8 overflow-hidden">
              <h2 className="section-title p-6 pb-4">Onboarding</h2>
              <Table label="Onboarding by organization" head={['Organization', 'Created', 'Chatbot', 'Source', 'Widget', 'Teammate', 'Recorded steps']}>
                {funnel.map((row) => (
                  <tr key={row.organization_id}>
                    <td className="font-medium text-gray-900">{row.name}</td>
                    <td className="whitespace-nowrap">{date(row.created_at)}</td>
                    <td>{yesNo(row.has_chatbot)}</td>
                    <td>{yesNo(row.has_knowledge_source)}</td>
                    <td>{yesNo(row.has_widget_session)}</td>
                    <td>{yesNo(row.has_teammate)}</td>
                    <td>{row.steps_completed.map((step) => STEPS[step] ?? step).join(', ') || 'None'}</td>
                  </tr>
                ))}
              </Table>
              {summary.total_organizations > funnel.length && (
                <p className="px-6 py-4 text-sm text-gray-600">Showing the newest {funnel.length} organizations.</p>
              )}
            </section>
            <section className="card overflow-hidden">
              <h2 className="section-title p-6 pb-4">Feedback</h2>
              {feedback.length === 0 ? (
                <EmptyState title="No feedback yet" />
              ) : (
                <Table label="Feedback" head={['Organization', 'Rating', 'About', 'Message', 'Time']}>
                  {feedback.map((item) => (
                    <tr key={item.id}>
                      <td className="font-medium text-gray-900">{item.org_name ?? 'Unknown'}</td>
                      <td><Badge tone={item.rating === 'up' ? 'success' : 'error'}>{item.rating === 'up' ? 'Good' : 'Bad'}</Badge></td>
                      <td>{item.context}</td>
                      <td className="max-w-xs break-words">{item.message}</td>
                      <td className="whitespace-nowrap">{date(item.timestamp, true)}</td>
                    </tr>
                  ))}
                </Table>
              )}
            </section>
          </>
        )}
      </Loaded>
    </AdminLayout>
  );
}
