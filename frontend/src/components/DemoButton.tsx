import { useState } from 'react';
import { useRouter } from 'next/router';
import { enterDemo } from '../lib/session';

const SLOW_MS = 4000;

export default function DemoButton() {
  const router = useRouter();
  const [state, setState] = useState<'idle' | 'busy' | 'waking'>('idle');
  const [error, setError] = useState('');

  const open = async () => {
    setError('');
    setState('busy');
    const slow = setTimeout(() => setState('waking'), SLOW_MS);
    try {
      await enterDemo();
      await router.push('/dashboard/playground');
    } catch (e) {
      setError(e instanceof Error ? e.message : 'The demo could not be opened.');
      setState('idle');
    } finally {
      clearTimeout(slow);
    }
  };

  return (
    <div>
      <button onClick={open} disabled={state !== 'idle'} className="btn-primary px-6 py-3 text-lg disabled:opacity-60">
        {state === 'idle' ? 'Open the demo' : 'Opening the demo...'}
      </button>
      <div aria-live="polite" className="mt-3 text-sm min-h-[2.5rem]">
        {state === 'waking' && (
          <p className="text-gray-600">
            The server was asleep and is starting. This can take about a minute.
          </p>
        )}
        {error && <p className="text-red-700">{error}</p>}
      </div>
    </div>
  );
}
