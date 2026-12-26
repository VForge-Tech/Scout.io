import { useEffect, useState } from 'react';
import AddSource from '../../components/AddSource';
import DashboardLayout from '../../components/DashboardLayout';
import FeedbackWidget from '../../components/FeedbackWidget';
import SyncBadge from '../../components/SyncBadge';
import { useToast } from '../../components/Toasts';
import { Badge, date, EmptyState, Loaded, PageHeader, Table } from '../../components/ui';
import { api } from '../../lib/api';
import { asApiError } from '../../lib/errors';
import { useLoad, useRemove } from '../../lib/hooks';
import { sourceName } from '../../lib/sourceName';

interface Source {
  id: string;
  chatbot_id: string | null;
  source_type: string;
  uri: string;
  config: Record<string, unknown>;
  connector_type?: string | null;
  sync_status: string;
  sync_error?: string | null;
  last_sync_at: string | null;
}

const PROMPTED = 'scout_feedback_prompted';

/** A source that has synced and was not asked about yet in this browser session. */
function useSyncFeedback(sources: Source[] | null): Source | null {
  const [asking, setAsking] = useState<Source | null>(null);
  useEffect(() => {
    const prompted: string[] = JSON.parse(sessionStorage.getItem(PROMPTED) || '[]');
    const synced = sources?.find((source) => source.sync_status === 'completed' && !prompted.includes(source.id));
    if (!synced) return;
    sessionStorage.setItem(PROMPTED, JSON.stringify([...prompted, synced.id]));
    setAsking(synced);
  }, [sources]);
  return asking;
}

export default function KnowledgeSourcesPage() {
  const toast = useToast();
  const remove = useRemove();
  const load = useLoad(async () => {
    const [chatbots, sources] = await Promise.all([
      api.getAll<{ id: string; name: string }>('/chatbots'),
      api.getAll<Source>('/knowledge-sources'),
    ]);
    return { chatbots, sources };
  }, [], 5000);
  const asking = useSyncFeedback(load.data?.sources ?? null);
  const [adding, setAdding] = useState(false);
  const [starting, setStarting] = useState<string | null>(null);

  const sync = async (source: Source) => {
    setStarting(source.id);
    try {
      await api.post(`/chatbots/${source.chatbot_id}/knowledge-sources/${source.id}/sync`);
      await load.reload();
    } catch (e) {
      toast(asApiError(e).message, { error: true });
    } finally {
      setStarting(null);
    }
  };

  const nameOf = (id: string | null) => load.data?.chatbots.find((bot) => bot.id === id)?.name ?? '';

  return (
    <DashboardLayout>
      <PageHeader title="Knowledge sources">
        <button type="button" disabled={!load.data} onClick={() => setAdding(true)} className="btn-primary">Add source</button>
      </PageHeader>
      <Loaded load={load}>
        {({ sources }) => (
          <div className="card overflow-hidden">
            {sources.length === 0 ? (
              <EmptyState title="No knowledge sources yet">
                <p>Add a website, a file or a database for your chatbots to answer from.</p>
              </EmptyState>
            ) : (
              <Table label="Knowledge sources" head={['Chatbot', 'Source', 'Type', 'Status', 'Last synced', 'Actions']}>
                {sources.map((source) => (
                  <tr key={source.id}>
                    <td className="font-medium text-gray-900">{nameOf(source.chatbot_id)}</td>
                    <td className="max-w-xs break-words">{sourceName(source)}</td>
                    <td className="whitespace-nowrap">
                      {source.source_type} {source.connector_type && <Badge tone="purple">{source.connector_type}</Badge>}
                    </td>
                    <td>
                      <SyncBadge status={source.sync_status} />
                      {source.sync_status === 'failed' && source.sync_error && (
                        <p className="mt-1 max-w-xs text-xs text-red-700">{source.sync_error}</p>
                      )}
                    </td>
                    <td className="whitespace-nowrap">{date(source.last_sync_at, true)}</td>
                    <td>
                      <div className="flex gap-4 whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => sync(source)}
                          disabled={source.sync_status === 'processing' || starting === source.id}
                          className="link"
                          aria-label={`${source.sync_status === 'failed' ? 'Retry' : 'Sync now'}: ${sourceName(source)}`}
                        >
                          {source.sync_status === 'failed' ? 'Retry' : 'Sync now'}
                        </button>
                        <button
                          type="button"
                          onClick={() => remove(`/chatbots/${source.chatbot_id}/knowledge-sources/${source.id}`, 'The source')}
                          className="link-danger"
                          aria-label={`Delete ${sourceName(source)}`}
                        >
                          Delete
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </div>
        )}
      </Loaded>
      {/* Below the list, so that the rows do not move when it appears. */}
      {asking && (
        <div className="mt-6">
          <FeedbackWidget
            context="source_sync"
            sourceId={asking.id}
            chatbotId={asking.chatbot_id || undefined}
            prompt={`Your source "${sourceName(asking)}" finished syncing. How did it go?`}
          />
        </div>
      )}
      {adding && load.data && (
        <AddSource chatbots={load.data.chatbots} onClose={() => setAdding(false)} onAdded={load.reload} />
      )}
    </DashboardLayout>
  );
}
