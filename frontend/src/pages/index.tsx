import Head from 'next/head';
import Link from 'next/link';
import { useRouter } from 'next/router';
import DemoButton from '../components/DemoButton';

// Set when the site is built and a demo server exists; see deploy-frontend.yml.
const DEMO_RUNS = process.env.NEXT_PUBLIC_DEMO_ENABLED === 'true';
const SOURCE = 'https://github.com/VForge-Tech/Scout.io';

const THINGS_TO_TRY = [
  {
    title: 'Ask the support chatbot',
    text: 'It answers from the shipping, returns, warranty and product pages of the sample shop.',
  },
  {
    title: 'Ask it something from the staff handbook',
    text: 'It should not know. Each chatbot reads only its own documents.',
  },
  {
    title: 'Look around the dashboard',
    text: 'Chatbots, documents, usage and the embed code are visible. The server refuses changes.',
  },
];

export default function Home() {
  const { query } = useRouter();
  return (
    <>
      <Head>
        <title>Scout.io: chatbots that answer from your documents</title>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
      </Head>
      <main className="min-h-screen bg-gradient-to-br from-amber-50 via-white to-amber-50 px-4 py-12 sm:py-20">
        <div className="max-w-3xl mx-auto">
          <p className="text-amber-700 font-semibold">Scout.io</p>
          <h1 className="mt-2 text-3xl sm:text-5xl font-bold text-gray-900">
            Chatbots that answer from your documents
          </h1>
          <p className="mt-5 text-lg text-gray-700">
            An organization connects documents, websites, databases or Git repositories, sets
            policies, and puts a chat widget on its own site. Every organization&apos;s data is kept
            apart in the database.
          </p>

          {query.demo === 'ended' && (
            <p className="mt-6 p-3 rounded-lg bg-amber-100 text-amber-900" role="status">
              Your demo session has ended. You can open a new one.
            </p>
          )}

          {DEMO_RUNS ? (
            <>
              <div className="mt-8 flex flex-wrap items-start gap-4">
                <DemoButton />
                <Link href="/sample-shop" className="px-4 py-3 text-lg font-medium text-amber-700 hover:underline">
                  See the widget on a page
                </Link>
              </div>

              <p className="text-sm text-gray-600">
                No account is needed. The demo shows an invented shop with sample documents; the
                answers come from a language model. Conversations are stored for up to a week, so
                please do not enter personal data. There is a limit per visitor and a daily budget
                for the model.
              </p>

              <h2 className="mt-12 text-xl font-semibold text-gray-900">What to try</h2>
              <ul className="mt-4 grid gap-4 sm:grid-cols-3">
                {THINGS_TO_TRY.map(({ title, text }) => (
                  <li key={title} className="bg-white rounded-lg shadow p-4">
                    <h3 className="font-medium text-gray-900">{title}</h3>
                    <p className="mt-1 text-sm text-gray-600">{text}</p>
                  </li>
                ))}
              </ul>
            </>
          ) : (
            <p className="mt-8 text-gray-700">
              A public demo is not running at the moment. The source code describes how to run
              Scout.io yourself.
            </p>
          )}

          <p className="mt-12 text-sm text-gray-600">
            <Link href="/auth/login" className="text-amber-700 hover:underline">Sign in</Link>
            {' with an account · '}
            <a href={SOURCE} className="text-amber-700 hover:underline">Source code on GitHub</a>
          </p>
        </div>
      </main>
    </>
  );
}
