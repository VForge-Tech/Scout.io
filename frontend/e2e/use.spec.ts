import AxeBuilder from '@axe-core/playwright';
import { DATA, expect, open, test } from './fixtures';

test('the keyboard reaches the content directly', async ({ page }) => {
  await open(page, '/dashboard/chatbots/');
  await page.keyboard.press('Tab');
  await expect(page.getByRole('link', { name: 'Skip to content' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(page.locator('main')).toBeFocused();
});

test('a dialog keeps the focus, closes on Escape and gives the focus back', async ({ page }) => {
  await open(page, '/dashboard/knowledge-sources/');
  const button = page.getByRole('button', { name: 'Add source' });
  await button.focus();
  await page.keyboard.press('Enter');
  const dialog = page.getByRole('dialog', { name: 'Add knowledge source' });
  await expect(dialog).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  for (let i = 0; i < 12; i++) {
    await page.keyboard.press('Tab');
    // The browser's own bar is part of the round, and then nothing in the page has the focus.
    expect(await page.evaluate(() => document.activeElement === document.body || !!document.activeElement?.closest('dialog'))).toBe(true);
  }
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(button).toBeFocused();
});

test('a deleted source can be brought back', async ({ page, api }) => {
  let sources = DATA['/knowledge-sources'] as { id: string }[];
  const all = sources;
  api.replies['GET /knowledge-sources'] = () => ({ body: sources });
  api.replies['DELETE /chatbots/b1/knowledge-sources/s1'] = () => {
    sources = all.filter(({ id }) => id !== 's1');
    return { status: 204 };
  };
  api.replies['POST /chatbots/b1/knowledge-sources/s1/restore'] = () => {
    sources = all;
    return { body: all[0] };
  };
  await open(page, '/dashboard/knowledge-sources/');
  const row = page.getByRole('row', { name: /shipping/ });
  await row.getByRole('button', { name: /Delete/ }).press('Enter');
  await expect(row).toHaveCount(0);
  await expect(page.getByRole('status').filter({ hasText: 'The source was deleted.' })).toBeVisible();
  await expect(page.locator('main')).toBeFocused(); // the pressed button is gone
  await page.getByRole('button', { name: 'Undo' }).click();
  await expect(row).toBeVisible();
  await expect(page.getByRole('button', { name: 'Undo' })).toHaveCount(0);
});

test('a chatbot is deleted only after a question', async ({ page, api }) => {
  api.replies['DELETE /chatbots/b3'] = { status: 204 };
  await open(page, '/dashboard/chatbots/');
  await page.getByRole('button', { name: 'Delete Sales' }).click();
  await page.getByRole('button', { name: 'Cancel' }).click();
  expect(api.sent('DELETE', '/chatbots/b3')).toHaveLength(0);
  await page.getByRole('button', { name: 'Delete Sales' }).click();
  await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByRole('button', { name: 'Undo' })).toBeVisible();
  expect(api.sent('DELETE', '/chatbots/b3')).toHaveLength(1);
});

test('an error of the server appears at its field', async ({ page, api }) => {
  api.replies['POST /chatbots'] = {
    status: 422, body: { detail: [{ loc: ['body', 'name'], msg: 'String should have at most 255 characters' }] },
  };
  await open(page, '/dashboard/chatbots/new/');
  await page.getByLabel('Name').fill('x');
  await page.getByRole('button', { name: 'Create chatbot' }).click();
  const name = page.getByLabel('Name');
  await expect(name).toBeFocused();
  await expect(name).toHaveAttribute('aria-invalid', 'true');
  await expect(name).toHaveAccessibleDescription(/at most 255/);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
});

test('sending a form again after a failure cannot create two', async ({ page, api }) => {
  let failures = 1;
  api.replies['POST /chatbots'] = () => (failures-- > 0 ? { status: 503, body: { detail: 'Busy' } } : { body: { id: 'b1' } });
  await open(page, '/dashboard/chatbots/new/');
  await page.getByLabel('Name').fill('Support');
  await page.getByRole('button', { name: 'Create chatbot' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Busy' })).toBeVisible();
  await page.getByRole('button', { name: 'Create chatbot' }).click();
  await expect(page).toHaveURL(/chatbots\/b1/);
  const keys = api.sent('POST', '/chatbots').map(({ headers }) => headers['idempotency-key']);
  expect(keys).toHaveLength(2);
  expect(keys[0]).toMatch(/^[0-9a-f-]{36}$/);
  expect(keys[1]).toBe(keys[0]);
});

test('a policy can be created and changed', async ({ page, api }) => {
  await open(page, '/dashboard/policies/');
  await page.getByRole('button', { name: 'Add policy' }).click();
  await page.getByLabel('Name').fill('No prices');
  await page.getByLabel('Blocked terms').fill('price, cost');
  await page.getByRole('button', { name: 'Save policy' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(api.sent('POST', '/policies')[0].body).toEqual({
    name: 'No prices', policy_type: 'content_filter', rules: { blocked_terms: ['price', 'cost'] },
  });
  await page.getByRole('button', { name: 'Edit No internal words' }).click();
  await page.getByLabel('Name').fill('Renamed');
  await page.getByRole('button', { name: 'Save policy' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(api.sent('PUT', '/policies/p2')[0].body).toEqual({ name: 'Renamed', rules: { blocked_terms: ['salary'] } });
});

const EXPIRED = { status: 401, body: { detail: 'Token expired' } };
const rejected = (token: string | undefined) => token !== 'Bearer new';

test('an expired access token is renewed once for all requests', async ({ page, api }) => {
  await page.route('**/api/v1/{organizations,analytics,chatbots}**', async (route) => {
    if (route.request().method() === 'OPTIONS' || !rejected(route.request().headers().authorization)) return route.fallback();
    await route.fulfill({ status: 401, json: EXPIRED.body, headers: { 'Access-Control-Allow-Origin': '*', 'Access-Control-Expose-Headers': '*', 'WWW-Authenticate': 'Bearer' } });
  });
  await page.route('**/api/v1/{organizations,analytics}/**', async (route) => {
    if (route.request().method() === 'OPTIONS' || !rejected(route.request().headers().authorization)) return route.fallback();
    await route.fulfill({ status: 401, json: EXPIRED.body, headers: { 'Access-Control-Allow-Origin': '*', 'Access-Control-Expose-Headers': '*', 'WWW-Authenticate': 'Bearer' } });
  });
  api.replies['POST /auth/refresh'] = { body: { access_token: 'new', refresh_token: 'next' } };
  await open(page, '/dashboard/');
  await expect(page.getByText('Example Shop')).toBeVisible();
  expect(api.sent('POST', '/auth/refresh')).toHaveLength(1);
  expect(await page.evaluate(() => localStorage.getItem('refresh_token'))).toBe('next');
});

test('a session that is over leads to the sign-in page and back', async ({ page, api }) => {
  await page.route('**/api/v1/organizations/me/members', (route) =>
    route.request().headers().authorization === 'Bearer again'
      ? route.fallback()
      : route.request().method() === 'OPTIONS'
        ? route.fallback()
        : route.fulfill({ status: 401, json: EXPIRED.body, headers: { 'Access-Control-Allow-Origin': '*', 'Access-Control-Expose-Headers': '*', 'WWW-Authenticate': 'Bearer' } }),
  );
  api.replies['POST /auth/refresh'] = EXPIRED;
  api.replies['POST /auth/login'] = { body: { access_token: 'again', refresh_token: 'r' } };
  await page.goto('/dashboard/team/');
  await expect(page.getByText('Your session has ended')).toBeVisible();
  await page.getByLabel('Email').fill('owner@example.com');
  await page.getByLabel('Password').fill('not-a-real-one');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/dashboard\/team/);
  await expect(page.getByText('Asha Rao')).toBeVisible();
});

test('a wrong password in the settings does not sign out', async ({ page, api }) => {
  api.replies['POST /auth/mfa/setup'] = { status: 401, body: { detail: 'Incorrect password' } };
  await open(page, '/dashboard/settings/');
  await page.getByLabel('Current password').fill('wrong');
  await page.getByRole('button', { name: 'Set up' }).click();
  await expect(page.getByRole('alert').filter({ hasText: 'Incorrect password' })).toBeVisible();
  await expect(page).toHaveURL(/settings/);
});

test('two-factor sign-in can be turned off', async ({ page, api }) => {
  api.replies['GET /auth/mfa/status'] = { body: { mfa_enabled: true } };
  await open(page, '/dashboard/settings/');
  await page.getByRole('button', { name: 'Turn off' }).click();
  await page.getByLabel('Current password').fill('pw');
  await page.getByLabel('Code from the app').fill('123456');
  await page.getByRole('button', { name: 'Turn off' }).click();
  await expect(page.getByText('It is off.')).toBeVisible();
  expect(api.sent('POST', '/auth/mfa/disable')[0].body).toEqual({ password: 'pw', code: '123456' });
});

test('signing out ends the session on the server', async ({ page, api }) => {
  await open(page, '/dashboard/');
  await page.getByRole('button', { name: 'Logout' }).click();
  await expect(page).toHaveURL(/auth\/login/);
  expect(api.sent('POST', '/auth/logout')[0].body).toEqual({ refresh_token: 'test-refresh' });
  expect(await page.evaluate(() => localStorage.getItem('access_token'))).toBeNull();
});

test('the chosen theme stays and is there before the page is drawn', async ({ page }) => {
  await open(page, '/dashboard/');
  await page.getByLabel('Colour theme').selectOption('dark');
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.goto('/dashboard/team/', { waitUntil: 'commit' });
  await page.waitForSelector('body', { state: 'attached' });
  await expect(page.locator('html')).toHaveClass(/dark/);
  await expect(page.getByLabel('Colour theme')).toHaveValue('dark');
});

test('without a choice the theme follows the system', async ({ page }) => {
  await page.emulateMedia({ colorScheme: 'dark' });
  await open(page, '/dashboard/');
  await expect(page.locator('html')).toHaveClass(/dark/);
  await page.emulateMedia({ colorScheme: 'light' });
  await expect(page.locator('html')).not.toHaveClass(/dark/);
});

test('with a subscription, another plan changes it instead of starting a second one', async ({ page, api }) => {
  api.replies['GET /organizations/me/billing'] = { body: { ...(DATA['/organizations/me/billing'] as object), plan: 'starter', plan_name: 'Starter' } };
  api.replies['GET /organizations/me/billing/subscription'] = { body: { has_subscription: true, status: 'active', invoices: [], current_end: '2026-12-31T00:00:00Z' } };
  await open(page, '/dashboard/billing/');
  await page.getByRole('button', { name: 'Upgrade to Growth' }).click();
  await expect(page.getByText('The plan is now Growth.')).toBeVisible();
  expect(api.sent('POST', '/organizations/me/billing/checkout-session')).toHaveLength(0);
  expect(api.sent('POST', '/organizations/me/billing/subscription/change-plan')[0].body).toEqual({ plan: 'growth', schedule_change_at: 'now' });
});

test('no plan can be bought while the subscription is not known', async ({ page, api }) => {
  api.replies['GET /organizations/me/billing/subscription'] = { status: 502, body: { detail: 'No answer' } };
  await open(page, '/dashboard/billing/');
  await expect(page.getByText('Your subscription could not be loaded')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Upgrade to Growth' })).toBeDisabled();
});
