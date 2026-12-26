import { api, type Once } from './api';
import { asApiError } from './errors';

/**
 * Create a knowledge source and start indexing it. Creating alone does not index.
 * Returns a message when the source was saved but indexing could not start.
 */
export async function addSource(
  chatbotId: string,
  source: { source_type: string; uri: string; connector_type: string | null; config: Record<string, unknown> },
  once: Once,
): Promise<string | null> {
  const base = `/chatbots/${chatbotId}/knowledge-sources`;
  const { id } = await once.post<{ id: string }>(base, source);
  try {
    await api.post(`${base}/${id}/sync`);
    return null;
  } catch (e) {
    return `The source was added, but indexing did not start: ${asApiError(e).message}`;
  }
}
