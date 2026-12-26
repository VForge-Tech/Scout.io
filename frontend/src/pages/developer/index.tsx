import Link from 'next/link';
import DeveloperLayout from '../../components/DeveloperLayout';
import { PageHeader } from '../../components/ui';

const LINKS = [
  { href: '/developer/api-keys', label: 'API keys', text: 'Create and revoke keys for your own programs' },
  { href: '/developer/docs', label: 'API documentation', text: 'Addresses, authentication and the interactive reference' },
  { href: '/developer/widget', label: 'Widget integration', text: 'The code that puts a chatbot on your site' },
  { href: '/developer/api-test', label: 'API testing', text: 'Try endpoints, connections and chatbots' },
];

export default function DeveloperDashboard() {
  return (
    <DeveloperLayout>
      <PageHeader title="Developer portal" note="Use Scout.io from your own programs and pages." />
      <ul className="grid gap-6 md:grid-cols-2">
        {LINKS.map(({ href, label, text }) => (
          <li key={href}>
            <Link href={href} className="card block h-full p-6 hover:border-amber-600">
              <span className="font-medium text-gray-900">{label}</span>
              <span className="mt-1 block text-sm text-gray-600">{text}</span>
            </Link>
          </li>
        ))}
      </ul>
    </DeveloperLayout>
  );
}
