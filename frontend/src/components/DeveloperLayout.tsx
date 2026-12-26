import React from 'react';
import Shell, { type NavItem } from './Shell';

const devItems: NavItem[] = [
  { label: 'API Keys', href: '/developer/api-keys', icon: '🔑' },
  { label: 'API Docs', href: '/developer/docs', icon: '📖' },
  { label: 'Widget Integration', href: '/developer/widget', icon: '💬' },
  { label: 'API Testing', href: '/developer/api-test', icon: '🧪' },
];

export default function DeveloperLayout({ children }: { children: React.ReactNode }) {
  return <Shell title="Developer portal" items={devItems}>{children}</Shell>;
}
