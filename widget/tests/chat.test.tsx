import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, waitFor, within } from '@testing-library/react';
import { initWidget } from '../src';

/** The widget keeps out of the page's reach, so look inside it. */
const widgetRoot = () => document.getElementById('scout-widget-root')!.shadowRoot!;
const screen = () => within(widgetRoot() as unknown as HTMLElement);

const sse = (...events: object[]) =>
  new Response(events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(''));
const json = (body: object, status = 200) => new Response(JSON.stringify(body), { status });

function start(answer: (path: string, call: number) => Response | Promise<Response>, options = {}) {
  Element.prototype.scrollIntoView = vi.fn();
  const paths: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      const path = new URL(url).pathname.replace('/api/v1/widget/', '');
      paths.push(path);
      return answer(path, paths.filter((p) => p === path).length);
    }),
  );
  let widget: ReturnType<typeof initWidget>;
  act(() => {
    widget = initWidget({ chatbotId: 'bot', apiUrl: 'https://api.test', welcomeMessage: 'Welcome!', ...options });
  });
  act(() => widget!.open());
  return { paths, destroy: () => act(() => widget!.destroy()) };
}

function ask(text: string) {
  const input = screen().getByLabelText('Message input');
  expect((input as HTMLTextAreaElement).disabled).toBe(false);
  fireEvent.change(input, { target: { value: text } });
  fireEvent.click(screen().getByLabelText('Send message'));
}

describe('a visitor on a customer site', () => {
  let destroy = () => {};
  afterEach(() => {
    destroy();
    vi.unstubAllGlobals();
  });

  it('asks a first question and reads the answer', async () => {
    const run = start((path) =>
      path === 'sessions'
        ? json({ session_id: 's', token: 't' })
        : sse({ type: 'token', content: '3 to 5 ' }, { type: 'done', reply: '3 to 5 days' }),
    );
    destroy = run.destroy;
    expect(screen().getByText('Welcome!')).toBeTruthy();
    ask('How long does delivery take?');
    await screen().findByText('3 to 5 days');
    expect(run.paths).toEqual(['sessions', 'messages/stream']);
  });

  it('shows bold text and lists without the Markdown signs, and never HTML', async () => {
    const reply = 'We repair:\n* **Zip:** 450 rupees\n- 2 * 3 ** 4\n### Note\n<img src=x>';
    const run = start((path) =>
      path === 'sessions' ? json({ session_id: 's', token: 't' }) : sse({ type: 'done', reply }),
    );
    destroy = run.destroy;
    ask('What do you repair? **now**');
    const bold = await screen().findByText('Zip:');
    expect(bold.tagName).toBe('STRONG');
    expect(bold.parentElement!.textContent).toBe(
      'We repair:\n\u2022 Zip: 450 rupees\n\u2022 2 * 3 ** 4\nNote\n<img src=x>',
    );
    expect(widgetRoot().querySelector('img')).toBeNull();
    expect(screen().getByText('What do you repair? **now**')).toBeTruthy();
  });

  it('tells the server who the visitor is when the site says so', async () => {
    const run = start(() => json({ session_id: 's', token: 't' }), { customerId: 'c-42' });
    destroy = run.destroy;
    ask('Hello');
    await waitFor(() => expect(run.paths).toContain('sessions'));
    const [, request] = vi.mocked(fetch).mock.calls[0];
    expect(JSON.parse(request!.body as string)).toEqual({ chatbot_id: 'bot', customer_id: 'c-42' });
  });

  it('shows why the server refused, without asking twice', async () => {
    const run = start((path) =>
      path === 'sessions'
        ? json({ session_id: 's', token: 't' })
        : json({ detail: 'Too many requests. Try again later.' }, 429),
    );
    destroy = run.destroy;
    ask('hi');
    expect((await screen().findByRole('alert')).textContent).toContain('Too many requests');
    expect(run.paths).toEqual(['sessions', 'messages/stream']);
  });

  it('starts a new session when the old one ran out', async () => {
    const run = start((path, call) => {
      if (path === 'sessions') return json({ session_id: 's', token: `t${call}` });
      return call === 1 ? json({ detail: 'expired' }, 401) : sse({ type: 'done', reply: 'Back' });
    });
    destroy = run.destroy;
    ask('hi');
    await screen().findByText('Back');
    expect(run.paths).toEqual(['sessions', 'messages/stream', 'sessions', 'messages/stream']);
  });

  it('says so when the server is not there', async () => {
    const run = start(() => Promise.reject(new TypeError('Failed to fetch')));
    destroy = run.destroy;
    ask('hi');
    expect((await screen().findByRole('alert')).textContent).toContain('cannot be reached');
  });

  it("shows the visitor's messages in the site's colour", async () => {
    destroy = start(() => json({ session_id: 's', token: 't' }), { primaryColor: '#9a3412' }).destroy;
    ask('Hello');
    let element: HTMLElement | null = await screen().findByText('Hello');
    while (element && element.style.backgroundColor !== 'rgb(154, 52, 18)') element = element.parentElement;
    expect(element).toBeTruthy();
  });

  it("is out of reach of the site's styles", () => {
    destroy = start(() => json({})).destroy;
    expect(document.querySelector('header, button, textarea')).toBeNull();
    expect(widgetRoot().querySelector('header')).toBeTruthy();
  });

  it('leaves nothing behind', async () => {
    const run = start(() => json({}));
    run.destroy();
    destroy = () => {};
    await waitFor(() => expect(document.getElementById('scout-widget-root')).toBeNull());
  });
});
