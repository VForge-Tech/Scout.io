import Link from 'next/link';
import { useState } from 'react';
import { DeleteChatbot, type Chatbot } from '../../components/chatbots';
import DashboardLayout from '../../components/DashboardLayout';
import { Badge, date, EmptyState, Loaded, PageHeader, Table, type Tone } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

const TONES: Record<string, Tone> = { fast: 'success', balanced: 'info', accurate: 'purple' };

export default function ChatbotsPage() {
  const chatbots = useLoad(() => api.getAll<Chatbot>('/chatbots'), [], 10_000);
  const [deleting, setDeleting] = useState<Chatbot | null>(null);

  return (
    <DashboardLayout>
      <PageHeader title="Chatbots">
        <Link href="/dashboard/chatbots/new" className="btn-primary">Create chatbot</Link>
      </PageHeader>
      <Loaded load={chatbots}>
        {(rows) => (
          <div className="card overflow-hidden">
            {rows.length === 0 ? (
              <EmptyState title="No chatbots yet">
                <Link href="/dashboard/chatbots/new" className="btn-primary">Create your first chatbot</Link>
              </EmptyState>
            ) : (
              <Table label="Chatbots" head={['Name', 'Behaviour', 'Created', 'Actions']}>
                {rows.map((bot) => (
                  <tr key={bot.id}>
                    <td>
                      <div className="font-medium text-gray-900">{bot.name}</div>
                      {bot.description && <div className="max-w-xs truncate">{bot.description}</div>}
                    </td>
                    <td><Badge tone={TONES[bot.behaviour]}>{bot.behaviour}</Badge></td>
                    <td className="whitespace-nowrap">{date(bot.created_at)}</td>
                    <td>
                      <div className="flex gap-4">
                        <Link href={`/dashboard/chatbots/${bot.id}`} className="link" aria-label={`Edit ${bot.name}`}>Edit</Link>
                        <button type="button" onClick={() => setDeleting(bot)} className="link-danger" aria-label={`Delete ${bot.name}`}>Delete</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </Table>
            )}
          </div>
        )}
      </Loaded>
      {deleting && <DeleteChatbot chatbot={deleting} onClose={() => setDeleting(null)} />}
    </DashboardLayout>
  );
}
