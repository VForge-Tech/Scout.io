import { useState } from 'react';
import DashboardLayout from '../../components/DashboardLayout';
import Dialog from '../../components/Dialog';
import { useToast } from '../../components/Toasts';
import { Badge, date, Loaded, Notice, PageHeader, Skeleton, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { asApiError } from '../../lib/errors';
import { useLoad } from '../../lib/hooks';

interface PlanInfo {
  key: string;
  name: string;
  price_inr: number;
  description: string;
  features: string[];
  limits: {
    chatbots: number;
    monthly_messages: number;
    knowledge_sources: number;
    included_monthly_tokens?: number;
  };
}

interface UsageBilling {
  period: string;
  total_tokens: number;
  prompt_tokens: number;
  completion_tokens: number;
  estimated_cost: number;
  overage_tokens: number;
  overage_cost: number;
  reported_to_razorpay: boolean;
}

interface BillingInfo {
  billing_enabled: boolean;
  plan: string;
  plan_name: string;
  plan_status: string;
  limits: {
    chatbots: number;
    monthly_messages: number;
    knowledge_sources: number;
    included_monthly_tokens: number;
  };
  usage: {
    chatbots: number;
    monthly_messages: number;
    knowledge_sources: number;
  };
  usage_billing: UsageBilling | null;
  warning: { type: string; message: string } | null;
  available_plans: PlanInfo[];
}

interface Invoice {
  id: string;
  status: string | null;
  amount_paise: number | null;
  currency: string | null;
  issued_at: string | null;
  paid_at: string | null;
}

interface SubscriptionDetail {
  has_subscription: boolean;
  subscription_id: string | null;
  plan_id: string | null;
  plan_key: string | null;
  status: string | null;
  current_start: string | null;
  current_end: string | null;
  next_charge_on: string | null;
  payment_method: string | null;
  cancel_at_cycle_end: boolean | null;
  invoices: Invoice[];
}

interface CancelResult {
  subscription_id: string;
  status: string | null;
  cancel_at_cycle_end: boolean;
  current_end: string | null;
}

const rupees = (amount: number) => `₹${amount.toLocaleString('en-IN')}`;
const price = (amount: number) => (amount === 0 ? 'Free' : `${rupees(amount)} a month`);

function short(n: number) {
  return n >= 1_000_000 ? `${(n / 1_000_000).toFixed(1)}M` : n >= 1_000 ? `${(n / 1_000).toFixed(0)}k` : String(n);
}

function Usage({ label, used, limit }: { label: string; used: number; limit: number }) {
  const percent = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const over = limit > 0 && used > limit;
  const state = over ? 'Over the limit' : `${percent}%`;
  return (
    <div>
      <div className="mb-1 flex justify-between text-sm">
        <span className="font-medium text-gray-900">{label}</span>
        <span className={over ? 'text-red-700' : 'text-gray-600'}>{short(used)} of {short(limit)} ({state})</span>
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuetext={`${used} of ${limit}, ${state}`}
        className="h-2 overflow-hidden rounded-full bg-gray-200"
      >
        <div className={`h-full rounded-full ${over ? 'bg-red-600' : percent >= 80 ? 'bg-orange-600' : 'bg-amber-600'}`} style={{ width: `${percent}%` }} />
      </div>
    </div>
  );
}

export default function DashboardBilling() {
  const toast = useToast();
  const load = useLoad(async () => {
    const [billing, subscription] = await Promise.all([
      api.get<BillingInfo>('/organizations/me/billing'),
      api.get<SubscriptionDetail>('/organizations/me/billing/subscription').catch(() => null),
    ]);
    return { billing, subscription };
  });
  const [cancelling, setCancelling] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const run = async (name: string, action: () => Promise<string | void>) => {
    setBusy(name);
    try {
      const done = await action();
      await load.reload();
      if (done) toast(done);
    } catch (e) {
      toast(asApiError(e).message, { error: true });
    } finally {
      setBusy(null);
    }
  };

  const checkout = (plan: string) =>
    run(plan, async () => {
      const { checkout_url } = await api.post<{ checkout_url: string | null }>('/organizations/me/billing/checkout-session', { plan });
      if (checkout_url) window.location.href = checkout_url;
    });

  const changePlan = (plan: PlanInfo, when: 'now' | 'cycle_end') =>
    run(plan.key, async () => {
      await api.post('/organizations/me/billing/subscription/change-plan', { plan: plan.key, schedule_change_at: when });
      return when === 'now'
        ? `The plan is now ${plan.name}. Its limits apply from now on.`
        : `The plan changes to ${plan.name} at the end of the billing cycle.`;
    });

  const cancel = () =>
    run('cancel', async () => {
      const result = await api.post<CancelResult>('/organizations/me/billing/subscription/cancel', { cancel_at_cycle_end: true });
      return result.cancel_at_cycle_end
        ? `The subscription ends with the current cycle${result.current_end ? ` on ${date(result.current_end)}` : ''}. Until then nothing changes.`
        : 'The subscription was cancelled.';
    }).then(() => setCancelling(false));

  return (
    <DashboardLayout>
      <PageHeader title="Billing" />
      <Loaded load={load} skeleton={<Skeleton rows={3} height="h-40" />}>
        {({ billing, subscription }) => {
          const plans = [...billing.available_plans].sort((a, b) => a.price_inr - b.price_inr);
          const current = plans.find((plan) => plan.key === billing.plan);
          // Not knowing is different from having none: a checkout could start a second subscription.
          const unknown = billing.billing_enabled && !subscription;
          const active = subscription?.has_subscription ? subscription : null;
          const status = active?.status || billing.plan_status;
          const overage = billing.usage_billing?.overage_tokens ?? 0;
          return (
            <>
              {!billing.billing_enabled && (
                <Notice tone="warning">Billing is switched off on this server: nothing is charged and plan limits are not enforced.</Notice>
              )}
              {unknown && <Notice>Your subscription could not be loaded, so the plan cannot be changed now. Try again later.</Notice>}
              {billing.warning && <Notice tone="warning">{billing.warning.message}</Notice>}

              <section aria-label="Current plan" className="card mb-6 p-6">
                <h2 className="section-title">Current plan: {billing.plan_name}</h2>
                {!!current?.price_inr && <p className="mt-1 text-sm text-gray-600">{price(current.price_inr)}</p>}
                {active ? (
                  <dl className="mt-4 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
                    <div>
                      <dt className="text-gray-600">{active.cancel_at_cycle_end ? 'Ends on' : 'Renews on'}</dt>
                      <dd className="font-medium">{date(active.current_end)}</dd>
                    </div>
                    <div>
                      <dt className="text-gray-600">Status</dt>
                      <dd><Badge tone={status === 'active' ? 'success' : 'warning'}>{status}</Badge></dd>
                    </div>
                    {active.payment_method && (
                      <div>
                        <dt className="text-gray-600">Payment method</dt>
                        <dd className="font-medium">{active.payment_method}</dd>
                      </div>
                    )}
                  </dl>
                ) : (
                  billing.plan_status === 'cancelled' && <p className="mt-2 text-sm text-gray-600">Your subscription is cancelled. You can subscribe again below.</p>
                )}
                {active && (
                  <div className="mt-6">
                    {active.cancel_at_cycle_end ? (
                      <button type="button" disabled={!!busy || !current} onClick={() => current && changePlan(current, 'now')} className="btn-primary">Resume subscription</button>
                    ) : (
                      <button type="button" disabled={!!busy} onClick={() => setCancelling(true)} className="btn-secondary">Cancel subscription</button>
                    )}
                  </div>
                )}
              </section>

              <section aria-label="Usage this month" className="card mb-6 p-6">
                <h2 className="section-title mb-4">Usage this month</h2>
                <div className="grid gap-6 md:grid-cols-2">
                  <Usage label="Tokens" used={billing.usage_billing?.total_tokens ?? 0} limit={billing.limits.included_monthly_tokens} />
                  <Usage label="Chatbots" used={billing.usage.chatbots} limit={billing.limits.chatbots} />
                  <Usage label="Messages" used={billing.usage.monthly_messages} limit={billing.limits.monthly_messages} />
                  <Usage label="Knowledge sources" used={billing.usage.knowledge_sources} limit={billing.limits.knowledge_sources} />
                </div>
                {overage > 0 && (
                  <p className="mt-4 text-sm text-red-700">
                    {short(overage)} tokens over the included amount,{' '}
                    {billing.usage_billing?.reported_to_razorpay ? 'billed as an add-on.' : 'to be invoiced at the end of the period.'}
                  </p>
                )}
              </section>

              {!!subscription?.invoices.length && (
                <section className="card mb-6 overflow-hidden">
                  <h2 className="section-title p-6 pb-4">Invoices</h2>
                  <Table label="Invoices" head={['Invoice', 'Issued', 'Amount', 'Status']}>
                    {subscription.invoices.map((invoice) => (
                      <tr key={invoice.id}>
                        <td className="font-medium text-gray-900">{invoice.id}</td>
                        <td>{date(invoice.issued_at)}</td>
                        <td>{invoice.amount_paise === null ? 'Unknown' : rupees(invoice.amount_paise / 100)}</td>
                        <td><Badge tone={invoice.status === 'paid' ? 'success' : 'warning'}>{invoice.status || 'unknown'}</Badge></td>
                      </tr>
                    ))}
                  </Table>
                </section>
              )}

              <h2 className="section-title mb-4">Plans</h2>
              <ul className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
                {plans.map((plan) => {
                  const isCurrent = plan.key === billing.plan;
                  const more = plan.price_inr > (current?.price_inr ?? 0);
                  return (
                    <li key={plan.key} className={`card flex flex-col p-6 ${isCurrent ? 'border-amber-600' : ''}`}>
                      <h3 className="flex items-center justify-between text-lg font-bold">
                        {plan.name} {isCurrent && <Badge tone="warning">Current</Badge>}
                      </h3>
                      <p className="mt-2 text-xl font-bold">{price(plan.price_inr)}</p>
                      <p className="mt-1 text-sm text-gray-600">{plan.description}</p>
                      <ul className="mb-6 mt-4 flex-1 list-disc space-y-1 pl-5 text-sm text-gray-600">
                        {plan.features.map((feature) => <li key={feature}>{feature}</li>)}
                        {plan.limits.included_monthly_tokens ? <li>{short(plan.limits.included_monthly_tokens)} tokens a month included</li> : null}
                      </ul>
                      {!isCurrent && plan.price_inr > 0 && (
                        // A second checkout would start a second subscription next to the first.
                        <button
                          type="button"
                          disabled={!billing.billing_enabled || unknown || !!busy}
                          onClick={() => (active ? changePlan(plan, more ? 'now' : 'cycle_end') : checkout(plan.key))}
                          className="btn-primary"
                          aria-label={`${more ? 'Upgrade' : 'Switch'} to ${plan.name}`}
                        >
                          {busy === plan.key ? 'Please wait...' : more ? 'Upgrade' : 'Switch'}
                        </button>
                      )}
                    </li>
                  );
                })}
              </ul>
              <p className="mt-6 text-sm text-gray-600">
                Payments are processed by Razorpay. An upgrade applies at once, a change to a smaller plan at the end of the billing cycle.
              </p>
            </>
          );
        }}
      </Loaded>
      {cancelling && (
        <Dialog title="Cancel subscription" onClose={() => setCancelling(false)}>
          <p className="text-sm text-gray-600">The plan stays active until the end of the current billing cycle. Then the free limits apply.</p>
          <div className="mt-6 flex justify-end gap-3">
            <button type="button" onClick={() => setCancelling(false)} className="btn-secondary">Keep it</button>
            <button type="button" onClick={cancel} disabled={!!busy} className="btn-danger">{busy ? 'Cancelling...' : 'Cancel subscription'}</button>
          </div>
        </Dialog>
      )}
    </DashboardLayout>
  );
}
