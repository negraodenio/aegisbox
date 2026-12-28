import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { request } from 'librechat-data-provider';
import useLibrary from './useLibrary';

jest.mock('librechat-data-provider', () => ({
  request: { authenticatedFetch: jest.fn() },
  EModelEndpoint: { custom: 'custom' },
}));

it('cleans the anchor, timer and object URL if the browser rejects a download click', async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    logger: { log: jest.fn(), warn: jest.fn(), error: jest.fn() },
  });
  const fetchMock = request.authenticatedFetch as jest.Mock;
  fetchMock.mockResolvedValue({
    ok: true,
    json: async () => ({ can_manage: false, documents: [] }),
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const { result, unmount } = renderHook(() => useLibrary('user-one'), { wrapper });
  await waitFor(() => expect(result.current.access.isSuccess).toBe(true));
  const revoke = jest.fn();
  Object.defineProperty(URL, 'createObjectURL', {
    configurable: true,
    value: () => 'blob:private',
  });
  Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revoke });
  jest.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {
    throw new Error('Browser rejected download');
  });
  fetchMock.mockResolvedValue({ ok: true, blob: async () => new Blob(['secret']) });
  let failure: unknown;
  await act(async () => {
    try {
      await result.current.download.mutateAsync({
        id: 'one',
        name: 'private.txt',
        size: 6,
        status: 'ready',
        created_at: '',
        updated_at: '',
      });
    } catch (error) {
      failure = error;
    }
  });
  expect(failure).toBeInstanceOf(Error);
  expect(revoke).toHaveBeenCalledWith('blob:private');
  expect(document.querySelector('a[download]')).toBeNull();
  unmount();
  expect(revoke).toHaveBeenCalledTimes(1);
});
