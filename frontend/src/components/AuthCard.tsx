import Head from 'next/head';
import Link from 'next/link';
import React from 'react';
import ThemeSelect from './ThemeSelect';

/** The frame of the sign-in and sign-up pages. */
export default function AuthCard({ title, children, footer }: { title: string; children: React.ReactNode; footer: React.ReactNode }) {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-6 bg-gradient-to-br from-amber-50 via-white to-amber-50 px-4 py-12">
      <Head>
        <title>{`${title} - Scout.io`}</title>
      </Head>
      <Link href="/" className="text-3xl font-bold text-gray-900">Scout.io</Link>
      <div className="card w-full max-w-md p-8">
        <h1 className="mb-6 text-center text-xl font-bold text-gray-900">{title}</h1>
        {children}
        <p className="mt-8 border-t pt-6 text-center text-sm text-gray-600">{footer}</p>
      </div>
      <ThemeSelect />
    </main>
  );
}
