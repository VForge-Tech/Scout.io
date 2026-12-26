import Link from 'next/link';
import { useRouter } from 'next/router';
import { useState } from 'react';
import AuthCard from '../../components/AuthCard';
import { Field, Notice } from '../../components/ui';
import { api } from '../../lib/api';
import { useSubmit } from '../../lib/hooks';
import { keepTokens } from '../../lib/session';

const FIELDS = [
  { name: 'full_name', label: 'Full name', type: 'text', autoComplete: 'name' },
  { name: 'organization_name', label: 'Organization name', type: 'text', autoComplete: 'organization' },
  { name: 'email', label: 'Email', type: 'email', autoComplete: 'email', required: true },
  { name: 'password', label: 'Password', type: 'password', autoComplete: 'new-password', required: true, minLength: 8, hint: 'At least 8 characters.' },
];

export default function SignupPage() {
  const router = useRouter();
  const [values, setValues] = useState<Record<string, string>>({ full_name: '', organization_name: '', email: '', password: '' });
  const form = useSubmit(async () => {
    keepTokens(await api.post('/auth/register', values));
    await router.push('/dashboard');
  });

  return (
    <AuthCard
      title="Create your account"
      footer={<>Already have an account? <Link href="/auth/login" className="link font-medium underline">Sign in</Link></>}
    >
      <form ref={form.form} onSubmit={form.submit} className="space-y-4">
        {form.error && <Notice className="">{form.error.message}</Notice>}
        {FIELDS.map(({ name, label, hint, required, ...input }) => (
          <Field key={name} label={label} hint={hint} required={required} error={form.fields[name]}>
            {(props) => <input {...props} {...input} value={values[name]} onChange={(e) => setValues({ ...values, [name]: e.target.value })} />}
          </Field>
        ))}
        <button type="submit" disabled={form.busy} className="btn-primary w-full py-3">{form.busy ? 'Creating the account...' : 'Create account'}</button>
      </form>
    </AuthCard>
  );
}
