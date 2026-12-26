import { useState } from 'react';
import CopyButton from '../../components/CopyButton';
import DashboardLayout from '../../components/DashboardLayout';
import { useToast } from '../../components/Toasts';
import { Field, Loaded, Notice, PageHeader } from '../../components/ui';
import { api } from '../../lib/api';
import { useLoad, useSubmit } from '../../lib/hooks';

export default function DashboardSettings() {
  const org = useLoad(() => api.get<{ name: string }>('/organizations/me'));
  const mfa = useLoad(() => api.get<{ mfa_enabled: boolean }>('/auth/mfa/status'));
  return (
    <DashboardLayout>
      <div className="max-w-2xl">
        <PageHeader title="Settings" />
        <Loaded load={org}>{(data) => <Organization saved={data.name} />}</Loaded>
        <section aria-label="Two-factor authentication" className="card mt-6 p-6">
          <h2 className="section-title mb-4">Two-factor authentication</h2>
          <Loaded load={mfa}>
            {(data) => <TwoFactor enabled={data.mfa_enabled} onChange={(mfa_enabled) => mfa.setData({ mfa_enabled })} />}
          </Loaded>
        </section>
      </div>
    </DashboardLayout>
  );
}

function Organization({ saved }: { saved: string }) {
  const toast = useToast();
  const [name, setName] = useState(saved);
  const form = useSubmit(async () => {
    await api.put('/organizations/me', { name });
    toast('The organization name was saved.');
  });
  return (
    <form ref={form.form} onSubmit={form.submit} className="card space-y-4 p-6">
      <h2 className="section-title">Organization</h2>
      {form.error && <Notice className="">{form.error.message}</Notice>}
      <Field label="Organization name" required error={form.fields.name}>
        {(props) => <input {...props} type="text" autoComplete="organization" value={name} onChange={(e) => setName(e.target.value)} />}
      </Field>
      <button type="submit" disabled={form.busy} className="btn-primary">Save changes</button>
    </form>
  );
}

interface Setup {
  secret: string;
  qr_data_uri: string;
}
type Step = 'idle' | 'setup' | 'disable' | 'regenerate';

function TwoFactor({ enabled, onChange }: { enabled: boolean; onChange: (enabled: boolean) => void }) {
  const toast = useToast();
  const [step, setStep] = useState<Step>('idle');
  const [setup, setSetup] = useState<Setup | null>(null);
  const [password, setPassword] = useState('');
  const [code, setCode] = useState('');
  const [codes, setCodes] = useState<string[] | null>(null);

  const go = (next: Step) => {
    setStep(next);
    setPassword('');
    setCode('');
    form.clear();
  };

  const form = useSubmit(async () => {
    if (step === 'disable') {
      await api.post('/auth/mfa/disable', { password, code });
      onChange(false);
      toast('Two-factor authentication is off.');
      go('idle');
    } else if (step === 'regenerate') {
      setCodes((await api.post<{ recovery_codes: string[] }>('/auth/mfa/recovery-codes/regenerate', { password, code })).recovery_codes);
      go('idle');
    } else if (step === 'setup') {
      setCodes((await api.post<{ recovery_codes: string[] }>('/auth/mfa/enable', { secret: setup!.secret, code })).recovery_codes);
      onChange(true);
      go('idle');
    } else {
      setSetup(await api.post<Setup>('/auth/mfa/setup', { password }));
      go('setup');
    }
  });

  if (codes) {
    return (
      <div className="space-y-4">
        <Notice tone="warning" className="">
          Keep these recovery codes somewhere safe. Each one signs you in once without the app. They are not shown again.
        </Notice>
        <ul aria-label="Recovery codes" className="grid gap-2 sm:grid-cols-2">
          {codes.map((item) => <li key={item}><code className="code">{item}</code></li>)}
        </ul>
        <div className="flex gap-3">
          <CopyButton text={codes.join('\n')} label="Copy all" />
          <button type="button" onClick={() => setCodes(null)} className="btn-primary">I have saved them</button>
        </div>
      </div>
    );
  }

  if (step === 'idle' && enabled) {
    return (
      <>
        <p className="mb-4 text-sm text-gray-600">It is on. Signing in asks for a code from your authenticator app.</p>
        <div className="flex flex-wrap gap-3">
          <button type="button" onClick={() => go('regenerate')} className="btn-secondary">New recovery codes</button>
          <button type="button" onClick={() => go('disable')} className="btn-danger">Turn off</button>
        </div>
      </>
    );
  }

  const TEXT: Record<Step, [string, string]> = {
    idle: ['It is off. With it, signing in also asks for a code from an app on your phone.', 'Set up'],
    setup: ['Scan the picture with your authenticator app, or type in the key. Then enter the code that the app shows.', 'Turn on'],
    disable: ['Enter your password and a current code to turn it off.', 'Turn off'],
    regenerate: ['Enter your password and a current code. The old recovery codes stop working.', 'Create new codes'],
  };

  return (
    <form ref={form.form} onSubmit={form.submit} className="space-y-4">
      <p className="text-sm text-gray-600">{TEXT[step][0]}</p>
      {form.error && <Notice className="">{form.error.message}</Notice>}
      {step === 'setup' && setup && (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={setup.qr_data_uri} alt="QR code of the key below" width={160} height={160} className="rounded border" />
          <code aria-label="Key" className="code">{setup.secret}</code>
        </>
      )}
      {step !== 'setup' && (
        <Field label="Current password" required error={form.fields.password}>
          {(props) => <input {...props} type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />}
        </Field>
      )}
      {step !== 'idle' && (
        <Field label="Code from the app" required error={form.fields.code}>
          {(props) => <input {...props} type="text" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />}
        </Field>
      )}
      <div className="flex gap-3">
        <button type="submit" disabled={form.busy} className={step === 'disable' ? 'btn-danger' : 'btn-primary'}>{TEXT[step][1]}</button>
        {step !== 'idle' && <button type="button" onClick={() => go('idle')} className="btn-secondary">Cancel</button>}
      </div>
    </form>
  );
}
