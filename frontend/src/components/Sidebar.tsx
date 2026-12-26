import Link from 'next/link';
import React from 'react';
import { useRouter } from 'next/router';

interface SidebarItem {
  label: string;
  href: string;
  icon?: string;
}

interface SidebarProps {
  items: SidebarItem[];
  title: string;
}

export default function Sidebar({ items, title }: SidebarProps) {
  const router = useRouter();
  const isActive = (href: string) =>
    router.pathname === href || (href.split('/').length > 2 && router.pathname.startsWith(`${href}/`));
  return (
    <>
      {/* Small screens: one row that scrolls sideways */}
      <nav className="lg:hidden flex gap-1 overflow-x-auto bg-white border-b border-gray-100 px-2 py-2" aria-label={title}>
        {items.map((item) => (
          <Link
            key={item.href}
            href={item.href}
            className={`whitespace-nowrap px-3 py-2 rounded-lg text-sm font-medium ${
              isActive(item.href) ? 'bg-amber-50 text-amber-700' : 'text-gray-600'
            }`}
          >
            {item.label}
          </Link>
        ))}
      </nav>
      <aside className="w-64 bg-white border-r border-gray-100 min-h-screen hidden lg:block">
        <div className="p-4 border-b border-gray-100">
          <h2 className="text-lg font-semibold text-gray-900 flex items-center gap-2">
            <span className="text-amber-600">●</span>
            {title}
          </h2>
        </div>
        <nav className="p-2 space-y-1" aria-label={title}>
          {items.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className={`sidebar-link ${isActive(item.href) ? 'sidebar-link-active' : 'sidebar-link-inactive'}`}
            >
              {item.icon && <span className="text-lg">{item.icon}</span>}
              <span className="flex-1 truncate">{item.label}</span>
              {isActive(item.href) && <span className="w-1.5 h-1.5 bg-amber-500 rounded-full" />}
            </Link>
          ))}
        </nav>
      </aside>
    </>
  );
}
