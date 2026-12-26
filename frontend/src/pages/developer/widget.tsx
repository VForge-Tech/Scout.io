import { useState } from 'react';
import CopyButton from '../../components/CopyButton';
import DeveloperLayout from '../../components/DeveloperLayout';
import { Field, Loaded, PageHeader, Skeleton } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad } from '../../lib/hooks';

export default function WidgetIntegration() {
  const chatbots = useLoad(() => api.getAll<{ id: string; name: string }>('/chatbots'));
  const [chatbot, setChatbot] = useState('');
  const [theme, setTheme] = useState('light');

  return (
    <DeveloperLayout>
      <PageHeader title="Widget integration" note="Choose a chatbot and put the code into the pages where it should appear." />
      <Loaded load={chatbots}>
        {(rows) => (
          <div className="card max-w-3xl space-y-4 p-6">
            <Field label="Chatbot">
              {(props) => (
                <select {...props} value={chatbot} onChange={(e) => setChatbot(e.target.value)}>
                  <option value="">Select a chatbot</option>
                  {rows.map((bot) => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
                </select>
              )}
            </Field>
            <Field label="Widget theme">
              {(props) => (
                <select {...props} value={theme} onChange={(e) => setTheme(e.target.value)}>
                  <option value="light">Light</option>
                  <option value="dark">Dark</option>
                </select>
              )}
            </Field>
            {chatbot && <Snippet key={`${chatbot}${theme}`} chatbot={chatbot} theme={theme} />}
          </div>
        )}
      </Loaded>
    </DeveloperLayout>
  );
}

function Snippet({ chatbot, theme }: { chatbot: string; theme: string }) {
  const snippet = useLoad(() => api.get<{ snippet: string }>(`/developer/widget-snippet?chatbot_id=${chatbot}&theme=${theme}`));
  return (
    <Loaded load={snippet} skeleton={<Skeleton rows={1} height="h-24" />}>
      {(data) => (
        <>
          <h2 className="section-title">Embed code</h2>
          <pre className="code" tabIndex={0} aria-label="Embed code">{data.snippet}</pre>
          <CopyButton text={data.snippet} />
        </>
      )}
    </Loaded>
  );
}
