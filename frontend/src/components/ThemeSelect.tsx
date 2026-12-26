import { useEffect, useState } from 'react';
import { applyTheme, followSystem, readTheme, type Theme } from '../lib/theme';

export default function ThemeSelect() {
  const [theme, setTheme] = useState<Theme>('system');
  useEffect(() => {
    setTheme(readTheme());
    return followSystem();
  }, []);
  return (
    <select
      aria-label="Colour theme"
      value={theme}
      onChange={(event) => {
        const chosen = event.target.value as Theme;
        applyTheme(chosen);
        setTheme(chosen);
      }}
      className="rounded-lg border border-gray-300 bg-white px-2 py-1 text-sm text-gray-700"
    >
      <option value="system">System theme</option>
      <option value="light">Light</option>
      <option value="dark">Dark</option>
    </select>
  );
}
