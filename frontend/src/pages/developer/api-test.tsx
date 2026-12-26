import { useState } from 'react';
import DeveloperLayout from '../../components/DeveloperLayout';
import FeedbackWidget from '../../components/FeedbackWidget';
import { Badge, Field, Loaded, Notice, PageHeader, Table, type Tone } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad, useSubmit } from '../../lib/hooks';
import { accessToken } from '../../lib/session';

const TONES: Record<string, Tone> = { healthy: 'success', degraded: 'warning', unhealthy: 'error' };

const ENDPOINTS = [
  ['/health', 'Basic health check'],
  ['/health/ready', 'Readiness with dependencies'],
  ['/auth/me', 'Your account'],
  ['/organizations/me', 'Your organization'],
  ['/chatbots', 'List chatbots'],
  ['/knowledge-sources', 'List knowledge sources'],
  ['/developer/api-keys', 'List API keys'],
  ['/developer/widget-snippet', 'Widget embed code'],
  ['/debug/retrieve?query=test', 'What a search finds'],
];

export default function ApiTestPage() {
  return (
    <DeveloperLayout>
      <PageHeader title="API testing" />
      <ChatbotTest />
      <Endpoints />
      <Connectivity />
    </DeveloperLayout>
  );
}

interface ChatbotAnswer {
  chatbot_name: string;
  behaviour: string;
  response: string;
  response_time_ms: number;
  cached: boolean;
}

function ChatbotTest() {
  const chatbots = useLoad(() => api.getAll<{ id: string; name: string; behaviour: string }>('/chatbots'));
  const [chatbot, setChatbot] = useState('');
  const [message, setMessage] = useState('Hello, what can you do?');
  const [answer, setAnswer] = useState<(ChatbotAnswer & { chatbot: string }) | null>(null);
  const form = useSubmit(async () => {
    setAnswer({ ...(await api.post<ChatbotAnswer>(`/developer/test-chatbot/${chatbot}`, { message })), chatbot });
  });
  return (
    <section aria-label="Test a chatbot" className="card mb-6 p-6">
      <h2 className="section-title mb-4">Test a chatbot</h2>
      <Loaded load={chatbots}>
        {(rows) => (
          <form ref={form.form} onSubmit={form.submit} className="space-y-4">
            {form.error && <Notice className="">{form.error.message}</Notice>}
            <Field label="Chatbot" required>
              {(props) => (
                <select {...props} value={chatbot} onChange={(e) => setChatbot(e.target.value)}>
                  <option value="">Select a chatbot</option>
                  {rows.map((bot) => <option key={bot.id} value={bot.id}>{bot.name} ({bot.behaviour})</option>)}
                </select>
              )}
            </Field>
            <Field label="Message" required error={form.fields.message}>
              {(props) => <textarea {...props} rows={3} value={message} onChange={(e) => setMessage(e.target.value)} />}
            </Field>
            <button type="submit" disabled={form.busy} className="btn-primary">{form.busy ? 'Waiting for the answer...' : 'Test chatbot'}</button>
          </form>
        )}
      </Loaded>
      <div role="status">
        {answer && (
          <div className="mt-6 space-y-3 border-t pt-4 text-sm">
            <p className="text-gray-600">
              {answer.chatbot_name} ({answer.behaviour}) after {answer.response_time_ms} ms{answer.cached ? ', from the cache' : ''}
            </p>
            <p className="whitespace-pre-wrap rounded-lg bg-gray-50 p-3 text-gray-900">{answer.response}</p>
          </div>
        )}
      </div>
      {answer && (
        <div className="mt-4">
          <FeedbackWidget key={answer.chatbot} context="chatbot_test" chatbotId={answer.chatbot} prompt="Was the answer useful?" />
        </div>
      )}
    </section>
  );
}

interface EndpointResult {
  endpoint: string;
  success: boolean;
  status_code: number;
  response_time_ms: number;
  response_data?: unknown;
  error?: string;
}

function Endpoints() {
  const [endpoint, setEndpoint] = useState(ENDPOINTS[0][0]);
  const [results, setResults] = useState<EndpointResult[]>([]);
  const form = useSubmit(async () => {
    const result = await api.post<EndpointResult>('/developer/api-test', {
      endpoint,
      method: 'GET',
      headers: { Authorization: `Bearer ${accessToken()}` },
    });
    setResults((all) => [result, ...all].slice(0, 10));
  });
  return (
    <section aria-label="Try an endpoint" className="card mb-6 p-6">
      <h2 className="section-title mb-4">Try an endpoint</h2>
      <form ref={form.form} onSubmit={form.submit} className="space-y-4">
        {form.error && <Notice className="">{form.error.message}</Notice>}
        <Field label="Endpoint" hint="It is called as you, with your own access.">
          {(props) => (
            <select {...props} value={endpoint} onChange={(e) => setEndpoint(e.target.value)}>
              {ENDPOINTS.map(([path, text]) => <option key={path} value={path}>GET {path} ({text})</option>)}
            </select>
          )}
        </Field>
        <button type="submit" disabled={form.busy} className="btn-primary">Send request</button>
      </form>
      <p role="status" className="sr-only">{results[0] && `Status ${results[0].status_code}`}</p>
      {results.length > 0 && (
        <div className="mt-6">
          <Table label="Results" head={['Endpoint', 'Status', 'Time', 'Response']}>
            {results.map((result, i) => (
              <tr key={results.length - i}>
                <td className="font-mono text-gray-900">{result.endpoint}</td>
                <td><Badge tone={result.success ? 'success' : 'error'}>{result.status_code}</Badge></td>
                <td className="whitespace-nowrap">{result.response_time_ms} ms</td>
                <td className="max-w-xs truncate">{result.error || JSON.stringify(result.response_data ?? null).slice(0, 100)}</td>
              </tr>
            ))}
          </Table>
        </div>
      )}
    </section>
  );
}

interface ServiceResult {
  service: string;
  status: string;
  response_time_ms?: number;
  details?: unknown;
  error?: string;
}

function Connectivity() {
  const [results, setResults] = useState<ServiceResult[] | null>(null);
  const form = useSubmit(async () => setResults(await api.get<ServiceResult[]>('/developer/connectivity-test')));
  return (
    <section aria-label="Check connections" className="card p-6">
      <h2 className="section-title mb-2">Check connections</h2>
      <p className="mb-4 text-sm text-gray-600">Whether the server reaches its database, cache, search index and model providers.</p>
      {form.error && <Notice>{form.error.message}</Notice>}
      <button type="button" onClick={() => form.submit()} disabled={form.busy} className="btn-primary">{form.busy ? 'Checking...' : 'Check now'}</button>
      <div role="status"><ul className="mt-6 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {results?.map((result) => (
          <li key={result.service} className="rounded-lg border p-4 text-sm">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium text-gray-900">{result.service}</span>
              <Badge tone={TONES[result.status]}>{result.status.replace('_', ' ')}</Badge>
            </div>
            {result.response_time_ms !== undefined && result.response_time_ms !== null && <p className="mt-2 text-gray-600">{result.response_time_ms} ms</p>}
            {result.details ? <pre className="code mt-2 max-h-32 text-xs" tabIndex={0} aria-label={`Details of ${result.service}`}>{JSON.stringify(result.details, null, 2)}</pre> : null}
            {result.error && <p className="mt-2 text-red-700">{result.error}</p>}
          </li>
        ))}
      </ul></div>
    </section>
  );
}
