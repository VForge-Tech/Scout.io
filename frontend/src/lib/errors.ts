/** What the API refused, with a message for each field where it named one. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status = 0,
    readonly fields: Record<string, string> = {},
  ) {
    super(message);
  }
}

/** A problem found before anything was sent. */
export const fieldError = (field: string, message: string) => new ApiError(message, 0, { [field]: message });

interface Problem {
  loc?: (string | number)[];
  msg?: string;
}

export function toApiError(status: number, statusText: string, text: string): ApiError {
  let detail: unknown;
  try {
    detail = JSON.parse(text)?.detail;
  } catch {
    // Not JSON: a proxy or a crash.
  }
  if (typeof detail === 'string') return new ApiError(detail, status);
  if (Array.isArray(detail)) {
    const fields: Record<string, string> = {};
    const general: string[] = [];
    for (const { loc = [], msg = 'Not valid' } of detail as Problem[]) {
      const field = loc.slice(1).join('.');
      const message = msg.replace(/^Value error, /, '');
      if (field) fields[field] ??= message;
      else general.push(message);
    }
    const named = Object.entries(fields).map(([field, message]) => `${field}: ${message}`);
    return new ApiError([...general, ...named].join('; ') || 'The request was not valid.', status, fields);
  }
  return new ApiError((!text.startsWith('<') && text) || `Request failed (${status} ${statusText})`, status);
}

/** Words for anything that can be thrown while talking to the API. */
export function asApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  // fetch reports every network problem as a TypeError.
  if (error instanceof TypeError) return new ApiError('The server cannot be reached. Try again in a moment.');
  return new ApiError(error instanceof Error ? error.message : 'Something went wrong.');
}
