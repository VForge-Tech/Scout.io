import { useToast } from './Toasts';

export default function CopyButton({ text, label = 'Copy' }: { text: string; label?: string }) {
  const toast = useToast();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      toast('Copied.');
    } catch {
      toast('The browser did not allow copying. Select the text instead.', { error: true });
    }
  };
  return <button type="button" onClick={copy} className="btn-secondary">{label}</button>;
}
