import DeveloperLayout from '../../components/DeveloperLayout';
import { PageHeader } from '../../components/ui';
import { apiUrl } from '../../lib/api';

const BASE = apiUrl('');
const SERVER = BASE.replace(/\/api\/v1$/, '');

export default function ApiDocs() {
  return (
    <DeveloperLayout>
      <PageHeader title="API documentation" />
      <div className="card max-w-3xl space-y-6 p-6 text-gray-600">
        <section>
          <h2 className="section-title mb-2">Base URL</h2>
          <code className="code">{BASE}</code>
        </section>
        <section>
          <h2 className="section-title mb-2">Authentication</h2>
          <p className="mb-2">Send your API key in this header:</p>
          <code className="code">X-API-Key: sco_your_api_key_here</code>
          <p className="mt-2 text-sm">The access token from the login endpoint also works, as a Bearer token.</p>
        </section>
        <section>
          <h2 className="section-title mb-2">Interactive reference</h2>
          <p className="mb-2">Every endpoint with its fields, unless this server has the reference switched off:</p>
          <ul className="space-y-1">
            {['docs', 'redoc'].map((page) => (
              <li key={page}>
                <a href={`${SERVER}/${page}`} target="_blank" rel="noopener noreferrer" className="link break-all">
                  {SERVER}/{page}<span className="sr-only"> (opens in a new tab)</span>
                </a>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </DeveloperLayout>
  );
}
