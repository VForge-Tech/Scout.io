import Head from 'next/head';
import Link from 'next/link';
import { useEffect, useState } from 'react';
import { DEMO_BOTS } from '../lib/demo';
import { apiUrl } from '../lib/api';
import { sitePath } from '../lib/session';

interface WidgetWindow {
  ScoutWidget?: { init: (options: object) => { destroy: () => void } | undefined };
}

/** A page the way a customer would have it: the published script and nothing else. */
export default function SampleShop() {
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let widget: { destroy: () => void } | undefined;
    let gone = false;
    const script = document.createElement('script');
    script.src = sitePath('/widget/v1/scout-widget.js');
    script.onload = () => {
      if (gone) return;
      widget = (window as unknown as WidgetWindow).ScoutWidget?.init({
        chatbotId: DEMO_BOTS.customers,
        apiUrl: apiUrl('').replace(/\/api\/v1$/, ''),
        theme: 'light',
        welcomeMessage: 'Hello! Ask me about delivery, returns, repairs or our tents.',
      });
    };
    script.onerror = () => setFailed(true);
    document.body.appendChild(script);
    return () => {
      gone = true;
      widget?.destroy();
      script.remove();
    };
  }, []);

  return (
    <>
      <Head>
        <title>Fernhill Outdoor (sample shop)</title>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>
      <div className="bg-amber-100 text-amber-900 text-sm px-4 py-2 text-center">
        This shop is invented. The page shows the Scout.io chat widget on a customer&apos;s site.{' '}
        <Link href="/" className="underline">Back to Scout.io</Link>
      </div>
      <main className="min-h-screen bg-green-50 px-4 py-12">
        <div className="max-w-2xl mx-auto">
          <h1 className="text-3xl font-bold text-green-900">Fernhill Outdoor</h1>
          <p className="mt-3 text-green-900">Tents, backpacks and sleeping bags for walks in India.</p>
          <ul className="mt-8 grid gap-4 sm:grid-cols-3 text-green-900">
            {['Kestrel 2 tent', 'Trail 50 backpack', 'Ember 0 sleeping bag'].map((name) => (
              <li key={name} className="bg-white rounded-lg shadow p-4 h-28 flex items-end">{name}</li>
            ))}
          </ul>
          <p className="mt-8 text-green-900">
            Questions? Open the chat in the corner. If the server was asleep, the first answer can
            take about a minute.
          </p>
          {failed && <p className="mt-4 text-red-700">The chat widget could not be loaded.</p>}
        </div>
      </main>
    </>
  );
}
