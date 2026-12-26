import Link from 'next/link';
import { useRouter } from 'next/router';
import { useRef, useState } from 'react';
import { ChatbotFields } from '../../../components/chatbots';
import DashboardLayout from '../../../components/DashboardLayout';
import { useToast } from '../../../components/Toasts';
import { Notice, PageHeader } from '../../../components/ui';
import { Once } from '../../../lib/api';
import { useSubmit } from '../../../lib/hooks';

export default function ChatbotCreate() {
  const router = useRouter();
  const toast = useToast();
  const once = useRef(new Once());
  const [values, setValues] = useState({ name: '', description: '', behaviour: 'balanced' });
  const form = useSubmit(async () => {
    const { id } = await once.current.post<{ id: string }>('/chatbots', values);
    toast('The chatbot was created. Add knowledge sources to it next.');
    await router.push(`/dashboard/chatbots/${id}`);
  });

  return (
    <DashboardLayout>
      <div className="max-w-2xl">
        <PageHeader title="Create chatbot" />
        <form ref={form.form} onSubmit={form.submit} className="card space-y-6 p-6">
          {form.error && <Notice className="">{form.error.message}</Notice>}
          <ChatbotFields values={values} onChange={setValues} errors={form.fields} />
          <div className="flex justify-end gap-3 border-t pt-4">
            <Link href="/dashboard/chatbots" className="btn-secondary">Cancel</Link>
            <button type="submit" disabled={form.busy} className="btn-primary">{form.busy ? 'Creating...' : 'Create chatbot'}</button>
          </div>
        </form>
      </div>
    </DashboardLayout>
  );
}
