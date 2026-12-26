/* What the pages about chatbots share. */
import { useState } from 'react';
import { useRemove } from '../lib/hooks';
import Dialog from './Dialog';
import { Choices, Field } from './ui';

export interface Chatbot {
  id: string;
  name: string;
  description: string | null;
  behaviour: string;
  created_at?: string;
}

const BEHAVIOURS = [
  { value: 'fast', label: 'Fast', description: 'Quick answers to simple questions. Lowest cost.' },
  { value: 'balanced', label: 'Balanced', description: 'For most uses.' },
  { value: 'accurate', label: 'Accurate', description: 'For complex questions. Highest cost.' },
];

export interface ChatbotValues {
  name: string;
  description: string;
  behaviour: string;
}

export function ChatbotFields({ values, onChange, errors }: {
  values: ChatbotValues;
  onChange: (values: ChatbotValues) => void;
  errors: Record<string, string>;
}) {
  return (
    <>
      <Field label="Name" required error={errors.name}>
        {(props) => <input {...props} type="text" value={values.name} onChange={(e) => onChange({ ...values, name: e.target.value })} />}
      </Field>
      <Field label="Description" error={errors.description}>
        {(props) => <textarea {...props} rows={3} value={values.description} onChange={(e) => onChange({ ...values, description: e.target.value })} />}
      </Field>
      <Choices label="Model tier" name="behaviour" options={BEHAVIOURS} value={values.behaviour} onChange={(behaviour) => onChange({ ...values, behaviour })} />
    </>
  );
}

/** Asks first: a chatbot takes its sources and policies with it, and its widget stops. */
export function DeleteChatbot({ chatbot, onClose, onDeleted }: { chatbot: Chatbot; onClose: () => void; onDeleted?: () => void }) {
  const remove = useRemove();
  const [busy, setBusy] = useState(false);
  const confirm = async () => {
    setBusy(true);
    const done = await remove(`/chatbots/${chatbot.id}`, `"${chatbot.name}"`);
    onClose();
    if (done) onDeleted?.();
  };
  return (
    <Dialog title="Delete chatbot" onClose={onClose}>
      <p className="text-sm text-gray-600">
        Delete &quot;{chatbot.name}&quot; with its knowledge sources, policies and conversations? Its widget stops
        answering at once. You can undo this for ten minutes.
      </p>
      <div className="mt-6 flex justify-end gap-3">
        <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
        <button type="button" onClick={confirm} disabled={busy} className="btn-danger">{busy ? 'Deleting...' : 'Delete'}</button>
      </div>
    </Dialog>
  );
}
