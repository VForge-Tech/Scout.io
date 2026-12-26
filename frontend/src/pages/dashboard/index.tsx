import Link from 'next/link';
import DashboardLayout from '../../components/DashboardLayout';
import { Badge, Loaded, PageHeader, Skeleton, Stat } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

interface Overview {
  org: { id: string; name: string; plan: string };
  analytics: Record<'total_chatbots' | 'active_chatbots' | 'total_messages' | 'total_sessions' | 'active_sessions' | 'total_tokens', number>;
  steps: Step[];
}

interface Step {
  step: string;
  label: string;
  completed: boolean;
}

// A step without a page here cannot be done yet, so it is not shown.
const STEP_LINKS: Record<string, string> = {
  create_chatbot: '/dashboard/chatbots',
  add_knowledge_source: '/dashboard/knowledge-sources',
  test_widget: '/developer/api-test',
};

const LINKS = [
  { label: 'Chatbots', href: '/dashboard/chatbots', text: 'Create and manage your chatbots' },
  { label: 'Knowledge sources', href: '/dashboard/knowledge-sources', text: 'Connect websites, files and databases' },
  { label: 'Policies', href: '/dashboard/policies', text: 'Limit what answers may use' },
  { label: 'Playground', href: '/dashboard/playground', text: 'Ask a chatbot and watch it answer' },
  { label: 'Analytics', href: '/dashboard/analytics', text: 'Messages, tokens and feedback per day' },
  { label: 'Team', href: '/dashboard/team', text: 'Who has an account' },
  { label: 'Billing', href: '/dashboard/billing', text: 'Plan, usage and invoices' },
  { label: 'Settings', href: '/dashboard/settings', text: 'Organization name and two-factor sign-in' },
];

export default function DashboardOverview() {
  const overview = useLoad<Overview>(async () => {
    const [org, analytics, onboarding] = await Promise.all([
      api.get<Overview['org']>('/organizations/me'),
      api.get<Overview['analytics']>('/analytics/organization'),
      api.get<{ steps: Step[] }>('/analytics/onboarding').catch(() => ({ steps: [] })),
    ]);
    return { org, analytics, steps: onboarding.steps.filter(({ step }) => step in STEP_LINKS) };
  }, [], 10_000);

  return (
    <DashboardLayout>
      <PageHeader title="Overview" note={overview.data?.org.name ?? 'Your organization'}>
        {overview.data && <Badge tone="warning">Plan: {overview.data.org.plan}</Badge>}
      </PageHeader>
      <Loaded load={overview} skeleton={<Skeleton rows={4} height="h-28" className="grid gap-6 md:grid-cols-2 lg:grid-cols-4" />}>
        {({ analytics, steps }) => (
          <>
            <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
              <Stat label="Chatbots" value={analytics.total_chatbots} note={`${analytics.active_chatbots} active`} />
              <Stat label="Messages" value={analytics.total_messages} note="In all chatbots" />
              <Stat label="Sessions" value={analytics.total_sessions} note={`${analytics.active_sessions} active now`} />
              <Stat label="Tokens" value={analytics.total_tokens} note="This month" />
            </div>
            {steps.some((step) => !step.completed) && <Checklist steps={steps} />}
            <h2 className="section-title mb-4 mt-8">Go to</h2>
            <ul className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
              {LINKS.map(({ label, href, text }) => (
                <li key={href}>
                  <Link href={href} className="card block h-full p-5 hover:border-amber-600">
                    <span className="font-medium text-gray-900">{label}</span>
                    <span className="mt-1 block text-sm text-gray-600">{text}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </>
        )}
      </Loaded>
    </DashboardLayout>
  );
}

function Checklist({ steps }: { steps: Step[] }) {
  return (
    <section aria-label="Get started" className="card mt-8 p-6">
      <h2 className="section-title">Get started</h2>
      <p className="mt-1 text-sm text-gray-600">
        {steps.filter((step) => step.completed).length} of {steps.length} steps done.
      </p>
      <ol className="mt-4 grid gap-3 md:grid-cols-3">
        {steps.map((step, i) => (
          <li key={step.step}>
            <Link href={STEP_LINKS[step.step]} className="flex items-center gap-3 rounded-lg border p-3 text-sm hover:border-amber-600">
              <span aria-hidden="true" className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${step.completed ? 'bg-green-100 text-green-800' : 'bg-gray-100 text-gray-700'}`}>
                {step.completed ? '✓' : i + 1}
              </span>
              {step.label}
              {step.completed && <span className="sr-only">(done)</span>}
            </Link>
          </li>
        ))}
      </ol>
    </section>
  );
}
