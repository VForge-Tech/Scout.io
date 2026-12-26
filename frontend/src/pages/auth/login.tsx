import Link from 'next/link';
import { useRouter } from 'next/router';
import { useState } from 'react';
import AuthCard from '../../components/AuthCard';
import { Field, Notice } from '../../components/ui';
import { api } from '../../lib/api';
import { useSubmit } from '../../lib/hooks';
import { keepTokens, nextPage } from '../../lib/session';

interface Answer {
  access_token: string;
  refresh_token: string;
  mfa_required?: boolean;
  mfa_token?: string;
}

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState('');

  const form = useSubmit(async () => {
    const answer = mfaToken
      ? await api.post<Answer>('/auth/mfa/verify-login', { mfa_token: mfaToken, code })
      : await api.post<Answer>('/auth/login', { email, password });
    if (answer.mfa_required && answer.mfa_token) {
      setMfaToken(answer.mfa_token);
      return;
    }
    keepTokens(answer);
    await router.push(nextPage(router.query.next));
  });

  return (
    <AuthCard
      title={mfaToken ? 'Two-factor authentication' : 'Sign in'}
      footer={<>No account yet? <Link href="/auth/signup" className="link font-medium underline">Create an account</Link></>}
    >
      <form ref={form.form} onSubmit={form.submit} className="space-y-6">
        {router.query.expired && !form.error && <Notice tone="info" className="">Your session has ended. Please sign in again.</Notice>}
        {form.error && <Notice className="">{form.error.message}</Notice>}
        {mfaToken ? (
          <Field label="Code" required hint="From your authenticator app, or one of your recovery codes." error={form.fields.code}>
            {(props) => <input {...props} type="text" autoFocus autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />}
          </Field>
        ) : (
          <>
            <Field label="Email" required error={form.fields.email}>
              {(props) => <input {...props} type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />}
            </Field>
            <Field label="Password" required error={form.fields.password}>
              {(props) => <input {...props} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
            </Field>
          </>
        )}
        <button type="submit" disabled={form.busy} className="btn-primary w-full py-3">{form.busy ? 'Signing in...' : 'Sign in'}</button>
      </form>
    </AuthCard>
  );
}
