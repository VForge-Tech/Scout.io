import { useRef, useState } from 'react';
import { api, Once } from '../lib/api';
import { fieldError } from '../lib/errors';
import { useSubmit } from '../lib/hooks';
import { addSource } from '../lib/sources';
import Dialog from './Dialog';
import { useToast } from './Toasts';
import { Field, Notice } from './ui';

const ADDRESSES: Record<string, { label: string; placeholder: string }> = {
  url: { label: 'Website URL', placeholder: 'https://example.com/docs' },
  sql: { label: 'Database connection URI', placeholder: 'postgresql://user:pass@host:5432/db' },
  api: { label: 'API endpoint URL', placeholder: 'https://api.example.com/data' },
  git: { label: 'Git repository URL', placeholder: 'https://github.com/org/repo.git' },
};
const FILES: Record<string, string> = {
  pdf: '.pdf,application/pdf',
  markdown: '.md,.markdown,text/markdown',
  docx: '.docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  text: '.txt,text/plain',
};
const TYPES = [
  ['url', 'Website'], ['pdf', 'PDF document'], ['markdown', 'Markdown file'], ['docx', 'Word document (DOCX)'],
  ['text', 'Text file'], ['paste', 'Pasted text'], ['sql', 'SQL database'], ['api', 'External API'], ['git', 'Git repository'],
];

function json(field: string, text: string): unknown {
  if (!text.trim()) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    throw fieldError(field, 'This is not valid JSON.');
  }
}

/** The form for a new source, for one chatbot or with a choice of them. */
export default function AddSource({ chatbots, onClose, onAdded }: {
  chatbots: { id: string; name: string }[];
  onClose: () => void;
  onAdded: () => void;
}) {
  const toast = useToast();
  const once = useRef(new Once());
  const uploaded = useRef<{ file: File; url: string } | null>(null);
  const [chatbotId, setChatbotId] = useState(chatbots.length === 1 ? chatbots[0].id : '');
  const [type, setType] = useState('url');
  const [uri, setUri] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [sql, setSql] = useState({ query: '', limit: '1000' });
  const [call, setCall] = useState({ method: 'GET', headers: '', body: '' });
  const [git, setGit] = useState({ branch: 'main', extensions: '.md, .py, .js, .ts, .txt, .rst', maxSize: '100' });

  const settings = (): Record<string, unknown> => {
    if (type === 'sql') return { query: sql.query, limit: Number(sql.limit) || 1000 };
    if (type === 'api') {
      const headers = json('headers', call.headers);
      const body = call.method === 'POST' ? json('body', call.body) : undefined;
      return { method: call.method, ...(headers ? { headers } : {}), ...(body ? { body } : {}) };
    }
    if (type === 'git') {
      return {
        branch: git.branch,
        include_extensions: git.extensions.split(',').map((e) => e.trim()).filter(Boolean),
        max_file_size_kb: Number(git.maxSize) || 100,
      };
    }
    return {};
  };

  const form = useSubmit(async () => {
    const config = settings();
    let address = uri;
    if (type in FILES) {
      if (!file) throw fieldError('file', 'Choose a file.');
      // Sending the form again after a failure does not upload the file again.
      if (uploaded.current?.file !== file) {
        const { url } = await api.upload<{ url: string }>(`/uploads/${chatbotId}`, file);
        uploaded.current = { file, url };
      }
      address = uploaded.current!.url;
    }
    const warning = await addSource(chatbotId, {
      source_type: type === 'paste' ? 'text' : type,
      uri: address,
      connector_type: ['sql', 'api', 'git'].includes(type) ? type : null,
      config,
    }, once.current);
    onAdded();
    onClose();
    toast(warning ?? 'The source was added and is being indexed.', { error: !!warning });
  });

  return (
    <Dialog title="Add knowledge source" wide onClose={onClose}>
      <form ref={form.form} onSubmit={form.submit} className="space-y-4">
        {form.error && <Notice className="">{form.error.message}</Notice>}
        {chatbots.length !== 1 && (
          <Field label="Chatbot" required hint="Only this chatbot will answer from the source.">
            {(props) => (
              <select {...props} value={chatbotId} onChange={(e) => { setChatbotId(e.target.value); uploaded.current = null; }}>
                <option value="">Select a chatbot</option>
                {chatbots.map((bot) => <option key={bot.id} value={bot.id}>{bot.name}</option>)}
              </select>
            )}
          </Field>
        )}
        <Field label="Source type">
          {(props) => (
            <select {...props} value={type} onChange={(e) => { setType(e.target.value); setUri(''); setFile(null); }}>
              {TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          )}
        </Field>

        {type in FILES && (
          <Field label="File" required error={form.fields.file}>
            {(props) => (
              <input {...props} key={type} type="file" accept={FILES[type]} onChange={(e) => setFile(e.target.files?.[0] || null)} />
            )}
          </Field>
        )}
        {type === 'paste' && (
          <Field label="Text" required error={form.fields.uri}>
            {(props) => <textarea {...props} rows={6} value={uri} onChange={(e) => setUri(e.target.value)} />}
          </Field>
        )}
        {type in ADDRESSES && (
          <Field label={ADDRESSES[type].label} required error={form.fields.uri}>
            {(props) => (
              <input {...props} type="text" value={uri} onChange={(e) => setUri(e.target.value)} placeholder={ADDRESSES[type].placeholder} />
            )}
          </Field>
        )}

        {type === 'sql' && (
          <>
            <Field label="SQL query" required error={form.fields['config.query']}>
              {(props) => (
                <textarea {...props} rows={3} value={sql.query} onChange={(e) => setSql({ ...sql, query: e.target.value })} placeholder="SELECT * FROM documents WHERE active = true" />
              )}
            </Field>
            <Field label="Row limit">
              {(props) => <input {...props} type="number" min={1} value={sql.limit} onChange={(e) => setSql({ ...sql, limit: e.target.value })} />}
            </Field>
          </>
        )}
        {type === 'api' && (
          <>
            <Field label="HTTP method">
              {(props) => (
                <select {...props} value={call.method} onChange={(e) => setCall({ ...call, method: e.target.value })}>
                  <option>GET</option>
                  <option>POST</option>
                </select>
              )}
            </Field>
            <Field label="Headers" hint='JSON, for example {"Authorization": "Bearer ..."}. Can be left empty.' error={form.fields.headers}>
              {(props) => <textarea {...props} rows={2} value={call.headers} onChange={(e) => setCall({ ...call, headers: e.target.value })} />}
            </Field>
            {call.method === 'POST' && (
              <Field label="Request body" hint="JSON. Can be left empty." error={form.fields.body}>
                {(props) => <textarea {...props} rows={2} value={call.body} onChange={(e) => setCall({ ...call, body: e.target.value })} />}
              </Field>
            )}
          </>
        )}
        {type === 'git' && (
          <>
            <Field label="Branch">
              {(props) => <input {...props} type="text" value={git.branch} onChange={(e) => setGit({ ...git, branch: e.target.value })} />}
            </Field>
            <Field label="File extensions" hint="Separated by commas.">
              {(props) => <input {...props} type="text" value={git.extensions} onChange={(e) => setGit({ ...git, extensions: e.target.value })} />}
            </Field>
            <Field label="Largest file (KB)">
              {(props) => <input {...props} type="number" min={1} value={git.maxSize} onChange={(e) => setGit({ ...git, maxSize: e.target.value })} />}
            </Field>
          </>
        )}

        <div className="flex justify-end gap-3 border-t pt-4">
          <button type="button" onClick={onClose} className="btn-secondary">Cancel</button>
          <button type="submit" disabled={form.busy} className="btn-primary">{form.busy ? 'Adding...' : 'Add source'}</button>
        </div>
      </form>
    </Dialog>
  );
}
