import React from 'react';
import Shell, { type NavItem } from './Shell';

const adminItems: NavItem[] = [
  { label: 'Organizations', href: '/admin/organizations', icon: '🏢' },
  { label: 'Platform Stats', href: '/admin', icon: '📊' },
  { label: 'Onboarding & Feedback', href: '/admin/onboarding', icon: '🧭' },
  { label: 'Audit Logs', href: '/admin/audit-logs', icon: '📋' },
  { label: 'System Health', href: '/admin/system-health', icon: '🔍' },
  { label: 'Settings', href: '/admin/settings', icon: '⚙️' },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  return <Shell title="Admin" items={adminItems}>{children}</Shell>;
}
