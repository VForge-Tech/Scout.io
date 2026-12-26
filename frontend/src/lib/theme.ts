export type Theme = 'system' | 'light' | 'dark';

const KEY = 'theme';

/** Runs before the first paint (see _document.tsx), so the page never flashes. */
export const THEME_SCRIPT = `(function(){var t;try{t=localStorage.getItem('${KEY}')}catch(e){}
document.documentElement.classList.toggle('dark',t?t==='dark':matchMedia('(prefers-color-scheme: dark)').matches)})()`;

export function readTheme(): Theme {
  const saved = localStorage.getItem(KEY);
  return saved === 'light' || saved === 'dark' ? saved : 'system';
}

const systemIsDark = () => matchMedia('(prefers-color-scheme: dark)');

export function applyTheme(theme: Theme): void {
  if (theme === 'system') localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, theme);
  document.documentElement.classList.toggle('dark', theme === 'system' ? systemIsDark().matches : theme === 'dark');
}

/** Follow the system while the visitor has not chosen. Returns how to stop. */
export function followSystem(): () => void {
  const query = systemIsDark();
  const update = () => {
    if (readTheme() === 'system') applyTheme('system');
  };
  query.addEventListener('change', update);
  return () => query.removeEventListener('change', update);
}
