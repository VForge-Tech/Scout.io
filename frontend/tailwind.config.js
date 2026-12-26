const colors = require('tailwindcss/colors');
const plugin = require('tailwindcss/plugin');

/*
 * Dark mode without a second set of classes. A light tint (bg-red-50), the text on it
 * (text-red-800) and its border become variables that `.dark` on <html> turns round.
 * Solid colours (bg-red-600, text-white) are the same in both themes.
 */
const HUES = ['gray', 'red', 'orange', 'amber', 'yellow', 'green', 'emerald', 'teal', 'blue', 'violet', 'purple'];
const DARK = {
  bg: { 50: 950, 100: 900, 200: 800 },
  text: { 500: 400, 600: 400, 700: 300, 800: 200, 900: 100 },
  line: { 100: 900, 200: 800, 300: 700 },
};
const DARK_GRAY = {
  bg: { 50: 950, 100: 800, 200: 700, 300: 600 },
  text: { 400: 500, 500: 400, 600: 300, 700: 200, 800: 100, 900: 50 },
  line: { 100: 800, 200: 800, 300: 600, 400: 500 },
};

const rgb = (hex) => hex.match(/[0-9a-f]{2}/gi).map((part) => parseInt(part, 16)).join(' ');
const root = {};
const dark = {};
const themed = { bg: {}, text: {}, line: {} };
for (const role of Object.keys(themed)) {
  for (const hue of HUES) {
    themed[role][hue] = {};
    for (const [shade, other] of Object.entries((hue === 'gray' ? DARK_GRAY : DARK)[role])) {
      const name = `--${role}-${hue}-${shade}`;
      root[name] = rgb(colors[hue][shade]);
      dark[name] = rgb(colors[hue][other]);
      themed[role][hue][shade] = `rgb(var(${name}) / <alpha-value>)`;
    }
  }
}
root['--surface'] = rgb('#ffffff');
dark['--surface'] = rgb(colors.gray[900]);
themed.bg.white = 'rgb(var(--surface) / <alpha-value>)';

/** @type {import('tailwindcss').Config} */
module.exports = {
  darkMode: 'class',
  content: [
    './src/pages/**/*.{js,ts,jsx,tsx,mdx}',
    './src/components/**/*.{js,ts,jsx,tsx,mdx}',
  ],
  theme: {
    extend: {
      backgroundColor: themed.bg,
      gradientColorStops: themed.bg,
      textColor: themed.text,
      placeholderColor: themed.text,
      borderColor: themed.line,
      divideColor: themed.line,
    },
  },
  plugins: [plugin(({ addBase }) => addBase({ ':root': root, '.dark': { ...dark, colorScheme: 'dark' } }))],
};
