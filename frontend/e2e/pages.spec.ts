import AxeBuilder from '@axe-core/playwright';
import type { Page } from '@playwright/test';
import { DATA, expect, open, PAGES, test } from './fixtures';

async function violations(page: Page) {
  const { violations: found } = await new AxeBuilder({ page }).analyze();
  return found.flatMap(({ id, nodes }) => nodes.map((node) => `${id}: ${node.target.join(' ')} ${node.failureSummary}`));
}

/** What moved, by how much, while nobody touched anything. */
const watchLayout = () => {
  const moved: string[] = [];
  Object.assign(window, { moved, score: 0 });
  new PerformanceObserver((list) => {
    for (const shift of list.getEntries() as unknown as { value: number; hadRecentInput: boolean; sources: { node: Element | null }[] }[]) {
      if (shift.hadRecentInput) continue;
      (window as unknown as { score: number }).score += shift.value;
      moved.push(`${shift.value.toFixed(3)} ${shift.sources.map(({ node }) => node?.nodeName + '.' + (node as HTMLElement)?.className).join(', ')}`);
    }
  }).observe({ type: 'layout-shift', buffered: true });
};

for (const path of PAGES) {
  test(`${path} has no accessibility faults and does not jump`, async ({ page, api }) => {
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('console', (message) => {
      if (message.type() === 'error' && !message.text().includes('Failed to load resource')) errors.push(message.text());
    });
    api.delayMs = 200; // long enough to see the page wait
    await page.addInitScript(watchLayout);
    await open(page, path);
    await expect(page.locator('h1')).toHaveCount(1);
    await expect(page).toHaveTitle(/Scout\.io|Fernhill/);
    expect(await page.locator('body').innerText()).not.toMatch(/\b(undefined|NaN)\b|\[object/);
    const { score, moved } = await page.evaluate(() => {
      const seen = window as unknown as { score: number; moved: string[] };
      return { score: seen.score, moved: seen.moved };
    });
    expect(score, moved.join('\n')).toBeLessThan(0.05);
    expect(await violations(page)).toEqual([]);
    await page.evaluate(async () => {
      document.documentElement.classList.add('dark');
      // Colours fade, and axe would measure one on the way.
      const fades = document.getAnimations().filter((animation) => animation instanceof CSSTransition);
      await Promise.allSettled(fades.map((fade) => fade.finished));
    });
    expect(await violations(page), 'in the dark theme').toEqual([]);
    expect(errors).toEqual([]);
  });
}

const BEHIND_SIGN_IN = PAGES.filter((path) => /dashboard|admin/.test(path) && !path.endsWith('/new/'));

for (const path of BEHIND_SIGN_IN) {
  test(`${path} says so when the server fails`, async ({ page, api }) => {
    for (const route of Object.keys(DATA)) api.replies[`GET ${route}`] = { status: 500, body: { detail: 'It is broken' } };
    await open(page, path);
    await expect(page.locator('main').getByRole('alert').first()).toContainText('It is broken');
    expect(await violations(page)).toEqual([]);
  });
}

for (const path of BEHIND_SIGN_IN) {
  test(`${path} works without any data`, async ({ page, api }) => {
    for (const [route, body] of Object.entries(DATA)) if (Array.isArray(body)) api.replies[`GET ${route}`] = { body: [] };
    await open(page, path);
    await expect(page.locator('h1')).toBeVisible();
    await expect(page.locator('main').getByRole('alert')).toHaveCount(0);
    expect(await violations(page)).toEqual([]);
  });
}

test('pages fit on a phone', async ({ page }) => {
  test.setTimeout(60_000);
  await page.setViewportSize({ width: 360, height: 740 });
  const wide: string[] = [];
  for (const path of PAGES) {
    await open(page, path);
    if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)) wide.push(path);
  }
  expect(wide).toEqual([]);
});
