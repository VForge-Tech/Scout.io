import React from 'react';
import Shell, { type NavItem } from './Shell';

const dashboardItems: NavItem[] = [
  { label: 'Overview', href: '/dashboard', icon: '📊' },
  { label: 'Chatbots', href: '/dashboard/chatbots', icon: '🤖' },
  { label: 'Knowledge Sources', href: '/dashboard/knowledge-sources', icon: '📚' },
  { label: 'Policies', href: '/dashboard/policies', icon: '🛡️' },
  { label: 'Playground', href: '/dashboard/playground', icon: '🧪' },
  { label: 'Analytics', href: '/dashboard/analytics', icon: '📈' },
  { label: 'Team', href: '/dashboard/team', icon: '👥' },
  { label: 'Billing', href: '/dashboard/billing', icon: '💳' },
  { label: 'Settings', href: '/dashboard/settings', icon: '⚙️' },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return <Shell title="Dashboard" items={dashboardItems}>{children}</Shell>;
}
