import { Badge, type Tone } from './ui';

const STATES: Record<string, [Tone, string]> = {
  completed: ['success', 'Synced'],
  failed: ['error', 'Failed'],
  processing: ['info', 'Syncing'],
};

export default function SyncBadge({ status }: { status: string }) {
  const [tone, label] = STATES[status] ?? ['neutral', 'Pending'];
  return <Badge tone={tone}>{label}</Badge>;
}
