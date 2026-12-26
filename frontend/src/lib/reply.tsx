import React from 'react';

/**
 * A model's reply for people: bold text, headings and list points instead of the
 * Markdown signs. Everything else stays as written, and nothing becomes HTML.
 */
export function formatReply(text: string): React.ReactNode[] {
  const tidy = text
    .replace(/^([ \t]*)[*-][ \t]+/gm, '$1\u2022 ')
    .replace(/^#{1,6}[ \t]+(.+)$/gm, (_, title: string) => `**${title.replace(/\*\*/g, '')}**`);
  return tidy
    .split(/\*\*(?=\S)([^\n]*?\S)\*\*/)
    .map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}
