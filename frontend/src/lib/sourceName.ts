const LONGEST_NAME = 120;

/** What to call a knowledge source. Pasted text is its own address, so it is cut. */
export function sourceName(source: { uri: string; config?: Record<string, unknown> | null }): string {
  const title = source.config?.title;
  if (typeof title === 'string' && title) return title;
  return source.uri.length > LONGEST_NAME ? `${source.uri.slice(0, LONGEST_NAME)}...` : source.uri;
}
