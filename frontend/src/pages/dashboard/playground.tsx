import { useCallback, useEffect, useRef, useState } from 'react';
import { api, streamRequest, SSEEvent } from '../../lib/api';
import { DEMO_QUESTIONS } from '../../lib/demo';
import { asApiError } from '../../lib/errors';
import DashboardLayout from '../../components/DashboardLayout';
import { Field, Notice, PageHeader } from '../../components/ui';
import { formatReply } from '../../lib/reply';

interface PlaygroundChatbot {
  id: string;
  name: string;
  behaviour: string;
}

interface PlayMessage {
  role: 'user' | 'assistant';
  content: string;
}

export default function Playground() {
  const [chatbots, setChatbots] = useState<PlaygroundChatbot[]>([]);
  const [chatbotId, setChatbotId] = useState('');
  const [input, setInput] = useState('');
  const [messages, setMessages] = useState<PlayMessage[]>([]);
  const [streaming, setStreaming] = useState(false);
  const [latency, setLatency] = useState<{ ttft: number; total: number } | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await api.getAll<PlaygroundChatbot>('/chatbots');
        if (cancelled) return;
        setChatbots(data);
        if (data.length > 0) setChatbotId((prev) => prev || data[0].id);
      } catch (e) {
        if (!cancelled) setError(asApiError(e).message);
      }
    })();
    return () => { cancelled = true; };
  }, []);

  const send = useCallback(async (question?: string) => {
    const content = (question ?? input).trim();
    if (!content || !chatbotId || streaming) return;
    setInput('');
    setError('');
    setLatency(null);
    setMessages((prev) => [...prev, { role: 'user', content }, { role: 'assistant', content: '' }]);
    setStreaming(true);

    let acc = '';
    let finished = false;
    // Without a single word of an answer the empty bubble only confuses.
    const dropEmptyReply = () => {
      if (!acc) setMessages((prev) => prev.slice(0, -1));
    };
    try {
      await streamRequest(`/chatbots/${chatbotId}/messages/stream`, { content }, (evt: SSEEvent) => {
        if (evt.type === 'token') {
          acc += String(evt.content ?? '');
          setMessages((prev) => [...prev.slice(0, -1), { role: 'assistant', content: acc }]);
        } else if (evt.type === 'done') {
          finished = true;
          if (typeof evt.reply === 'string') acc = evt.reply;
          setMessages((prev) => [...prev.slice(0, -1), { role: 'assistant', content: acc }]);
          setLatency({
            ttft: Number(evt.time_to_first_token_ms) || 0,
            total: Number(evt.total_latency_ms) || 0,
          });
        } else if (evt.type === 'error') {
          finished = true;
          setError(String(evt.message ?? 'Stream error'));
          dropEmptyReply();
        }
      });
      if (!finished) {
        setError('The connection ended before the answer was complete.');
        dropEmptyReply();
      }
    } catch (e) {
      setError(asApiError(e).message);
      dropEmptyReply();
    } finally {
      setStreaming(false);
    }
  }, [chatbotId, input, streaming]);

  // Only the conversation scrolls; the page stays where the reader has it.
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [messages]);

  const last = messages[messages.length - 1];
  const suggestions = DEMO_QUESTIONS[chatbotId];

  return (
    <DashboardLayout>
      <div className="max-w-4xl">
        <PageHeader title="Playground" note="Ask a chatbot and see the answer arrive as it does in the widget, with the time it took." />
        {error && <Notice>{error}</Notice>}

        <div className="card mb-6 p-6">
          <Field label="Chatbot">
            {(props) => (
              <select {...props} value={chatbotId} onChange={(e) => setChatbotId(e.target.value)} disabled={streaming}>
                {chatbots.length === 0 && <option value="">No chatbots yet</option>}
                {chatbots.map((bot) => <option key={bot.id} value={bot.id}>{bot.name} ({bot.behaviour})</option>)}
              </select>
            )}
          </Field>
        </div>

        <div className="card p-6">
          <h2 className="section-title mb-4">Conversation</h2>
          <div ref={log} tabIndex={0} role="region" aria-label="Conversation" className="h-96 space-y-3 overflow-y-auto rounded-lg border bg-gray-50 p-4">
            {messages.length === 0 && <p className="py-8 text-center text-sm text-gray-600">Send a message to begin.</p>}
            {messages.map((message, i) => (
              <div key={i} className={`flex ${message.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                <p className={`max-w-[80%] whitespace-pre-wrap break-words rounded-lg px-4 py-2 text-sm ${message.role === 'user' ? 'bg-amber-700 text-white' : 'border bg-white'}`}>
                  <span className="sr-only">{message.role === 'user' ? 'You: ' : 'Answer: '}</span>
                  {message.role === 'user' ? message.content : formatReply(message.content.trimEnd() || '...')}
                </p>
              </div>
            ))}
          </div>
          {/* Word by word would be unbearable to listen to, so the whole answer is read once. */}
          <p role="status" className="sr-only">
            {streaming ? 'The chatbot is answering.' : last?.role === 'assistant' ? last.content : ''}
          </p>
          <p className="mt-3 h-5 text-sm text-gray-600">
            {streaming && 'Answering...'}
            {latency && !streaming && `First word after ${latency.ttft.toFixed(0)} ms, complete after ${latency.total.toFixed(0)} ms.`}
          </p>

          {suggestions && (
            <div className="mt-4 flex flex-wrap gap-2">
              {suggestions.map((question) => (
                <button
                  key={question}
                  type="button"
                  onClick={() => send(question)}
                  disabled={streaming}
                  className="rounded-full border border-amber-300 bg-amber-50 px-3 py-1.5 text-left text-sm text-amber-800 hover:bg-amber-100 disabled:opacity-50"
                >
                  {question}
                </button>
              ))}
            </div>
          )}

          <form
            className="mt-4 space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              send();
            }}
          >
            <Field label="Message" hint="Enter sends it, Shift and Enter starts a new line.">
              {(props) => (
                <textarea
                  {...props}
                  rows={2}
                  maxLength={4000}
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                      e.preventDefault();
                      send();
                    }
                  }}
                />
              )}
            </Field>
            <button type="submit" disabled={streaming || !chatbotId || !input.trim()} className="btn-primary">Send</button>
          </form>
        </div>
      </div>
    </DashboardLayout>
  );
}
