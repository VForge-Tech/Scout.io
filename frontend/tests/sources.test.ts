import { afterEach, expect, it, vi } from 'vitest';
import { api, Once } from '../src/lib/api';
import { addSource } from '../src/lib/sources';

const source = { source_type: 'url', uri: 'https://example.com', connector_type: null, config: {} };

afterEach(() => vi.restoreAllMocks());

it('starts indexing a source it adds', async () => {
  const post = vi.spyOn(api, 'post').mockResolvedValue({ id: 's1' });
  expect(await addSource('b1', source, new Once())).toBeNull();
  expect(post.mock.calls).toEqual([
    ['/chatbots/b1/knowledge-sources', source, expect.any(String)],
    ['/chatbots/b1/knowledge-sources/s1/sync'],
  ]);
});

it('says so when the source was saved but indexing did not start', async () => {
  vi.spyOn(api, 'post').mockResolvedValueOnce({ id: 's1' }).mockRejectedValueOnce(new Error('No workers'));
  expect(await addSource('b1', source, new Once())).toContain('No workers');
});
