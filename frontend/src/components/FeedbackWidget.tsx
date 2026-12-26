import { useState } from 'react';
import { api } from '../lib/api';
import { useSubmit } from '../lib/hooks';
import { Field, Notice } from './ui';

export default function FeedbackWidget({ context, chatbotId, sourceId, prompt = 'How was your experience?' }: {
  context: string;
  chatbotId?: string;
  sourceId?: string;
  prompt?: string;
}) {
  const [rating, setRating] = useState<'up' | 'down' | null>(null);
  const [message, setMessage] = useState('');
  const [sent, setSent] = useState(false);
  const form = useSubmit(async () => {
    await api.post('/analytics/feedback', {
      rating,
      message: message.trim() || null,
      context,
      chatbot_id: chatbotId || null,
      source_id: sourceId || null,
    });
    setSent(true);
  });

  if (sent) return <div role="status"><Notice tone="success" className="">Thanks for the feedback!</Notice></div>;

  return (
    <form ref={form.form} onSubmit={form.submit} className="card p-4 space-y-3">
      <p className="text-sm text-gray-700">{prompt}</p>
      <div className="flex gap-3">
        {(['up', 'down'] as const).map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={rating === value}
            onClick={() => setRating(value)}
            className="btn-secondary aria-pressed:border-amber-600 aria-pressed:bg-amber-50"
          >
            {value === 'up' ? 'Looks good' : 'Needs work'}
          </button>
        ))}
      </div>
      {rating === 'down' && (
        <Field label="What went wrong?" error={form.fields.message}>
          {(props) => <textarea {...props} rows={2} value={message} onChange={(e) => setMessage(e.target.value)} />}
        </Field>
      )}
      {form.error && <Notice className="">{form.error.message}</Notice>}
      <button type="submit" disabled={!rating || form.busy} className="btn-primary">Send feedback</button>
    </form>
  );
}
