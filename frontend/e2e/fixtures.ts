import { test as base, expect, type Page, type Route } from '@playwright/test';

/**
 * The dashboard with a stand-in for the API, so that the browser tests need no
 * server and every state can be shown. The data is invented.
 */
const WHEN = '2026-12-01T10:00:00Z';
const ORG = 'aaaaaaaa-0000-4000-8000-000000000001';

const bot = (id: string, name: string, behaviour: string) => ({
  id, name, behaviour, organization_id: ORG, config: {}, created_at: WHEN, updated_at: WHEN,
  description: `Answers questions about ${name.toLowerCase()}.`,
});
const source = (id: string, sync_status: string, uri: string, sync_error: string | null = null) => ({
  id, sync_status, uri, sync_error, organization_id: ORG, chatbot_id: 'b1', source_type: 'web',
  config: {}, connector_type: null, last_sync_at: sync_status === 'completed' ? WHEN : null, created_at: WHEN,
});
const policy = (id: string, chatbot_id: string | null, name: string) => ({
  id, chatbot_id, name, organization_id: ORG, policy_type: 'content_filter',
  rules: { blocked_terms: ['salary'] }, created_at: WHEN, updated_at: WHEN,
});
const plan = (key: string, name: string, price_inr: number) => ({
  key, name, price_inr, description: `${name} plan`, features: ['Chat widget', 'Analytics'],
  limits: { chatbots: 3, monthly_messages: 1000, knowledge_sources: 5, included_monthly_tokens: 100000 },
});
const usage = (date: string, chatbot_id: string) => ({
  id: `${date}${chatbot_id}`, date, organization_id: ORG, chatbot_id, source_id: null, entity_type: 'chatbot',
  sessions_count: 4, messages_count: 20, prompt_tokens: 900, completion_tokens: 300, total_tokens: 1200,
  avg_latency_ms: 800, feedback_positive: 3, feedback_negative: 1, retrieval_count: 0,
  sync_success_count: 0, sync_failure_count: 0,
});

export const DATA: Record<string, unknown> = {
  '/auth/me': { id: 'u1', email: 'owner@example.com', full_name: 'Asha Rao', role: 'admin', organization_id: ORG },
  '/auth/mfa/status': { mfa_enabled: false },
  '/organizations/me': { id: ORG, name: 'Example Shop', configuration: {}, plan: 'free', plan_status: 'active' },
  '/organizations/me/members': [
    { id: 'u1', email: 'owner@example.com', full_name: 'Asha Rao', role: 'admin', is_active: true, mfa_enabled: true, created_at: WHEN },
  ],
  '/organizations/me/billing': {
    billing_enabled: true, plan: 'free', plan_name: 'Free', plan_status: 'active',
    limits: plan('free', 'Free', 0).limits, usage: { chatbots: 2, monthly_messages: 950, knowledge_sources: 3 },
    usage_billing: null, warning: { type: 'usage_soft_limit', message: 'You have used 95% of your messages.' },
    available_plans: [plan('free', 'Free', 0), plan('starter', 'Starter', 999), plan('growth', 'Growth', 4999), plan('scale', 'Scale', 14999)],
  },
  '/organizations/me/billing/subscription': { has_subscription: false, invoices: [] },
  '/chatbots': [bot('b1', 'Support', 'balanced'), bot('b2', 'Staff handbook', 'accurate'), bot('b3', 'Sales', 'fast')],
  '/chatbots/b1': bot('b1', 'Support', 'balanced'),
  '/chatbots/b1/knowledge-sources': [source('s1', 'completed', 'https://example.com/shipping')],
  '/chatbots/b1/policies': [policy('p1', 'b1', 'No salaries')],
  '/knowledge-sources': [
    source('s1', 'completed', 'https://example.com/shipping'),
    source('s2', 'failed', 'https://example.com/old', 'The page answered with 404.'),
    source('s3', 'processing', 'https://example.com/new'),
    source('s4', 'pending', 'https://example.com/next'),
  ],
  '/policies': [policy('p2', null, 'No internal words')],
  '/analytics/organization': {
    total_sessions: 40, active_sessions: 2, total_messages: 200, total_tokens: 24000, total_chatbots: 3, active_chatbots: 2,
  },
  '/analytics/organization/daily': [usage('2026-12-01', 'b1'), usage('2026-12-01', 'b2'), usage('2026-12-02', 'b1')],
  '/analytics/sources': [{ source_id: 's1', retrieval_count: 12, sync_success_count: 2, sync_failure_count: 1 }],
  '/analytics/onboarding': {
    completed_count: 2,
    steps: [
      { step: 'create_chatbot', label: 'Create your first chatbot', completed: true },
      { step: 'add_knowledge_source', label: 'Add your first knowledge source', completed: true },
      { step: 'test_widget', label: 'Test your widget', completed: false },
      { step: 'invite_teammate', label: 'Invite a teammate', completed: false },
    ],
  },
  '/developer/api-keys': [
    { id: 'k1', name: 'Website', key_prefix: 'sco_abc', is_active: true, expires_at: WHEN },
    { id: 'k2', name: 'Old', key_prefix: 'sco_def', is_active: false, expires_at: null },
  ],
  '/developer/widget-snippet': { snippet: '<script src="https://example.com/widget.js" defer></script>' },
  '/developer/connectivity-test': [{ service: 'database', status: 'healthy', response_time_ms: 3 }],
  '/admin/stats': {
    total_organizations: 3, total_chatbots: 9, total_sessions: 40, total_messages: 200, total_tokens_used: 24000,
    total_api_keys: 4, total_policies: 2, total_knowledge_sources: 12, total_llm_calls: 90,
  },
  '/admin/organizations': [
    { id: ORG, name: 'Example Shop', created_at: WHEN, suspended_at: null },
    { id: 'o2', name: 'Closed Shop', created_at: WHEN, suspended_at: WHEN },
  ],
  '/admin/audit-logs': [
    { id: 'l1', action: 'user.login', user_id: 'u1-0000-0000', details: { a: 1 }, ip_address: '192.0.2.1', timestamp: WHEN },
  ],
  '/admin/system-config': [{ id: 'c1', key: 'rate_limits', value: { per_ip: '100/minute' }, description: 'Rate limits' }],
  '/admin/health': { status: 'degraded', services: { database: { status: 'healthy' }, redis: { status: 'unhealthy', error: 'unreachable' } } },
  '/admin/onboarding/funnel': {
    summary: { total_organizations: 1, with_chatbot: 1, with_knowledge_source: 1, with_widget_session: 0, with_teammate: 0, feedback_up: 1, feedback_down: 1 },
    funnel: [{
      organization_id: ORG, name: 'Example Shop', created_at: WHEN, steps_completed: ['create_chatbot'],
      has_chatbot: true, has_knowledge_source: true, has_widget_session: false, has_teammate: false,
    }],
    feedback: [
      { id: 'f1', organization_id: ORG, org_name: 'Example Shop', rating: 'up', message: 'Good', context: 'source_sync', timestamp: WHEN },
      { id: 'f2', organization_id: ORG, org_name: 'Example Shop', rating: 'down', message: 'Slow', context: 'chatbot_test', timestamp: WHEN },
    ],
  },
};

export const PAGES = [
  '/', '/sample-shop/', '/auth/login/', '/auth/signup/',
  '/dashboard/', '/dashboard/chatbots/', '/dashboard/chatbots/new/', '/?route=/dashboard/chatbots/b1',
  '/dashboard/knowledge-sources/', '/dashboard/policies/', '/dashboard/playground/', '/dashboard/analytics/',
  '/dashboard/team/', '/dashboard/billing/', '/dashboard/settings/',
  '/developer/', '/developer/api-keys/', '/developer/docs/', '/developer/widget/', '/developer/api-test/',
  '/admin/', '/admin/organizations/', '/admin/onboarding/', '/admin/audit-logs/', '/admin/system-health/', '/admin/settings/',
];

type Reply = { status?: number; body?: unknown } | ((route: Route) => { status?: number; body?: unknown });

export class Api {
  /** Answers by "METHOD /path". A GET that is not here comes from DATA. */
  replies: Record<string, Reply> = {};
  calls: { method: string; path: string; body: unknown; headers: Record<string, string> }[] = [];
  delayMs = 0;

  constructor(readonly page: Page) {}

  async install() {
    await this.page.route('http://localhost:8000/**', async (route) => {
      const request = route.request();
      const headers = {
        'Access-Control-Allow-Origin': '*', 'Access-Control-Allow-Headers': '*',
        'Access-Control-Allow-Methods': '*', 'Access-Control-Expose-Headers': '*',
      };
      const method = request.method();
      if (method === 'OPTIONS') return route.fulfill({ status: 204, headers });
      const path = new URL(request.url()).pathname.replace('/api/v1', '');
      let body: unknown = null;
      try { body = request.postDataJSON(); } catch { /* a file */ }
      this.calls.push({ method, path, body, headers: request.headers() });
      if (this.delayMs) await new Promise((done) => setTimeout(done, this.delayMs));
      let reply = this.replies[`${method} ${path}`];
      if (typeof reply === 'function') reply = reply(route);
      reply ??= method === 'GET' && path in DATA ? { body: DATA[path] } : { status: method === 'GET' ? 404 : 200, body: { detail: 'Not found' } };
      const status = reply.status ?? 200;
      await route.fulfill(
        status === 204 ? { status, headers } : { status, headers, json: reply.body ?? {} },
      ).catch(() => {}); // the page has gone on
    });
  }

  sent(method: string, path: string) {
    return this.calls.filter((call) => call.method === method && call.path === path);
  }
}

export const test = base.extend<{ api: Api; signedIn: void }>({
  api: [async ({ page }, use) => {
    const api = new Api(page);
    await api.install();
    await use(api);
  }, { auto: true }],
  signedIn: [async ({ page }, use) => {
    await page.addInitScript(() => {
      if (!sessionStorage.getItem('prepared')) {
        localStorage.setItem('access_token', 'test');
        localStorage.setItem('refresh_token', 'test-refresh');
        sessionStorage.setItem('prepared', 'yes');
      }
    });
    await use();
  }, { auto: true }],
});

/** Open a page and wait until everything it asked for has arrived. */
export async function open(page: Page, path: string) {
  await page.goto(path);
  await page.waitForLoadState('networkidle');
  await expect(page.locator('main, body > div').first()).toBeVisible();
}
export { expect };
