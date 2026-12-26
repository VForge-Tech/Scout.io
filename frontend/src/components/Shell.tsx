import Link from 'next/link';
import { useRouter } from 'next/router';
import React, { useEffect, useState } from 'react';
import { signOut, tokenRole } from '../lib/session';
import DemoBanner from './DemoBanner';
import ThemeSelect from './ThemeSelect';

export interface NavItem {
  label: string;
  href: string;
  icon: string;
}

const AREAS = [
  { label: 'Dashboard', href: '/dashboard' },
  { label: 'Developer', href: '/developer' },
  { label: 'Admin', href: '/admin', role: 'platform_admin' },
];

/** The frame of every page behind the sign-in. */
export default function Shell({ title, items, children }: { title: string; items: NavItem[]; children: React.ReactNode }) {
  const { pathname } = useRouter();
  const [role, setRole] = useState<string | null>(null);
  useEffect(() => setRole(tokenRole()), []); // not known while the page is built

  const isCurrent = (href: string) =>
    pathname === href || (href.split('/').length > 2 && pathname.startsWith(`${href}/`));

  return (
    <div className="min-h-screen bg-gray-50">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:m-2 focus:rounded focus:bg-white focus:p-3">
        Skip to content
      </a>
      <DemoBanner />
      <header className="sticky top-0 z-40 border-b bg-white">
        <div className="mx-auto flex min-h-16 max-w-7xl flex-wrap items-center justify-between gap-x-4 gap-y-2 px-4 py-2 sm:px-6 lg:px-8">
          <div className="flex items-center gap-4 sm:gap-6">
            <Link href="/dashboard" className="text-xl font-bold text-gray-900">Scout.io</Link>
            <nav aria-label="Areas" className="flex items-center gap-4 text-sm font-medium">
              {AREAS.filter((area) => !area.role || area.role === role).map(({ label, href }) => (
                <Link
                  key={href}
                  href={href}
                  aria-current={pathname.startsWith(href) || undefined}
                  className="text-gray-600 hover:text-gray-900 aria-[current]:text-amber-700"
                >
                  {label}
                </Link>
              ))}
            </nav>
          </div>
          <div className="flex items-center gap-4">
            <ThemeSelect />
            <button type="button" onClick={signOut} className="text-sm font-medium text-gray-600 hover:text-gray-900">
              Logout
            </button>
          </div>
        </div>
      </header>
      <div className="lg:flex">
        {/* A row that scrolls sideways on small screens, a column on large ones. */}
        <nav
          aria-label={title}
          className="flex gap-1 overflow-x-auto border-b bg-white p-2 lg:min-h-screen lg:w-64 lg:shrink-0 lg:flex-col lg:border-b-0 lg:border-r"
        >
          {items.map((item) => (
            <Link key={item.href} href={item.href} aria-current={isCurrent(item.href) ? 'page' : undefined} className="sidebar-link">
              <span aria-hidden="true" className="hidden text-lg lg:inline">{item.icon}</span>
              {item.label}
            </Link>
          ))}
        </nav>
        <main id="main" tabIndex={-1} className="min-w-0 flex-1 p-4 sm:p-6 lg:p-8">
          <div className="mx-auto max-w-7xl">{children}</div>
        </main>
      </div>
    </div>
  );
}
