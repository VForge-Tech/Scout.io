import Link from 'next/link';
import { useRouter } from 'next/router';
import { useState } from 'react';
import AddSource from '../../../components/AddSource';
import { ChatbotFields, DeleteChatbot, type Chatbot } from '../../../components/chatbots';
import CopyButton from '../../../components/CopyButton';
import DashboardLayout from '../../../components/DashboardLayout';
import Policies from '../../../components/Policies';
import SyncBadge from '../../../components/SyncBadge';
import { useToast } from '../../../components/Toasts';
import { EmptyState, Field, Loaded, Notice, PageHeader, Skeleton } from '../../../components/ui';
import { api } from '../../../lib/api';
import { useLoad, useRemove, useSubmit } from '../../../lib/hooks';
import { sourceName } from '../../../lib/sourceName';

interface Source {
  id: string;
  source_type: string;
  uri: string;
  config: Record<string, unknown>;
  sync_status: string;
}

export default function ChatbotEdit() {
  const { id } = useRouter().query;
  return (
    <DashboardLayout>
      <div className="max-w-4xl">
        <Link href="/dashboard/chatbots" className="link text-sm">Back to chatbots</Link>
        {/* The address is not known until the page runs in the browser. */}
        {typeof id === 'string' ? <Editor key={id} id={id} /> : <><PageHeader title="Chatbot" /><Skeleton rows={4} height="h-24" /></>}
      </div>
    </DashboardLayout>
  );
}

function Editor({ id }: { id: string }) {
  const router = useRouter();
  const chatbot = useLoad(() => api.get<Chatbot>(`/chatbots/${id}`));
  const sources = useLoad(() => api.getAll<Source>(`/chatbots/${id}/knowledge-sources`), [], 5000);
  const [open, setOpen] = useState<'widget' | 'delete' | null>(null);

  return (
    <>
    {!chatbot.data && <PageHeader title="Chatbot" />}
    <Loaded load={chatbot} skeleton={<Skeleton rows={4} height="h-24" />}>
      {(bot) => (
        <>
          <PageHeader title={bot.name}>
            <button type="button" aria-expanded={open === 'widget'} onClick={() => setOpen(open === 'widget' ? null : 'widget')} className="btn-secondary">
              Widget snippet
            </button>
            <button type="button" onClick={() => setOpen('delete')} className="btn-danger">Delete</button>
          </PageHeader>
          {open === 'widget' && <Widget id={id} />}
          <Details chatbot={bot} onSaved={chatbot.setData} />
          <Loaded load={sources}>
            {(rows) => (
              <>
                <Sources chatbot={bot} sources={rows} onAdded={sources.reload} />
                <Policies path={`/chatbots/${id}/policies`} sources={rows} title="Policies" />
              </>
            )}
          </Loaded>
          {open === 'delete' && (
            <DeleteChatbot chatbot={bot} onClose={() => setOpen(null)} onDeleted={() => router.push('/dashboard/chatbots')} />
          )}
        </>
      )}
    </Loaded>
    </>
  );
}

function Details({ chatbot, onSaved }: { chatbot: Chatbot; onSaved: (chatbot: Chatbot) => void }) {
  const toast = useToast();
  const [values, setValues] = useState({
    name: chatbot.name,
    description: chatbot.description ?? '',
    behaviour: chatbot.behaviour || 'balanced',
  });
  const form = useSubmit(async () => {
    onSaved(await api.put<Chatbot>(`/chatbots/${chatbot.id}`, values));
    toast('The chatbot was saved.');
  });
  return (
    <form ref={form.form} onSubmit={form.submit} className="card mb-8 space-y-6 p-6">
      <h2 className="section-title">Details</h2>
      {form.error && <Notice className="">{form.error.message}</Notice>}
      <ChatbotFields values={values} onChange={setValues} errors={form.fields} />
      <div className="flex justify-end border-t pt-4">
        <button type="submit" disabled={form.busy} className="btn-primary">{form.busy ? 'Saving...' : 'Save changes'}</button>
      </div>
    </form>
  );
}

function Widget({ id }: { id: string }) {
  const [theme, setTheme] = useState('light');
  const snippet = useLoad(() => api.get<{ snippet: string }>(`/developer/widget-snippet?chatbot_id=${id}&theme=${theme}`), [theme]);
  return (
    <section aria-label="Widget snippet" className="card mb-8 space-y-4 p-6">
      <h2 className="section-title">Widget snippet</h2>
      <Field label="Widget theme">
        {(props) => (
          <select {...props} value={theme} onChange={(e) => setTheme(e.target.value)}>
            <option value="light">Light</option>
            <option value="dark">Dark</option>
          </select>
        )}
      </Field>
      <Loaded load={snippet} skeleton={<Skeleton rows={1} height="h-24" />}>
        {(data) => (
          <>
            <pre className="code" tabIndex={0} aria-label="Snippet">{data.snippet}</pre>
            <CopyButton text={data.snippet} />
          </>
        )}
      </Loaded>
    </section>
  );
}

function Sources({ chatbot, sources, onAdded }: { chatbot: Chatbot; sources: Source[]; onAdded: () => void }) {
  const remove = useRemove();
  const [adding, setAdding] = useState(false);
  return (
    <section aria-label="Knowledge sources" className="card mb-8">
      <div className="flex items-center justify-between gap-3 p-6 pb-4">
        <h2 className="section-title">Knowledge sources</h2>
        <button type="button" onClick={() => setAdding(true)} className="btn-primary">Add source</button>
      </div>
      {sources.length === 0 ? (
        <EmptyState title="No knowledge sources yet">
          <p>The chatbot answers from its sources. Without one it has nothing to answer from.</p>
        </EmptyState>
      ) : (
        <ul className="divide-y divide-gray-200 px-6 pb-2">
          {sources.map((source) => (
            <li key={source.id} className="flex items-center justify-between gap-4 py-3">
              <div className="min-w-0">
                <p className="break-words font-medium text-gray-900">{sourceName(source)}</p>
                <p className="mt-1 text-sm text-gray-600">{source.source_type} <SyncBadge status={source.sync_status} /></p>
              </div>
              <button
                type="button"
                onClick={() => remove(`/chatbots/${chatbot.id}/knowledge-sources/${source.id}`, 'The source')}
                className="link-danger text-sm"
                aria-label={`Delete ${sourceName(source)}`}
              >
                Delete
              </button>
            </li>
          ))}
        </ul>
      )}
      {adding && <AddSource chatbots={[chatbot]} onClose={() => setAdding(false)} onAdded={onAdded} />}
    </section>
  );
}
