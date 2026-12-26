import { useEffect, useState } from 'react';
import { demoEnd } from '../lib/session';

/** Shown on every page of a demo session, so nobody takes sample data for real. */
export default function DemoBanner() {
  const [end, setEnd] = useState<Date | null>(null);
  useEffect(() => setEnd(demoEnd()), []);
  if (!end) return null;
  return (
    <div className="bg-amber-100 border-b border-amber-200 text-amber-900 text-sm px-4 py-2 text-center" role="status">
      Demo of an invented shop with sample documents. Changes are switched off and the number of
      questions is limited. Please do not enter personal data. Ends at{' '}
      {end.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}.
    </div>
  );
}
