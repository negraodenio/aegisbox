import { renderHook, waitFor, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { request } from 'librechat-data-provider';
import { CompanyApiError, companyKeys } from './api';
import useLibrary from './useLibrary';

jest.mock('librechat-data-provider', () => ({
  request: { authenticatedFetch: jest.fn() },
  EModelEndpoint: { custom: 'custom' },
}));
const fetchMock = request.authenticatedFetch as jest.Mock;
const document = {
  id: 'one',
  name: 'private.txt',
  size: 8,
  status: 'ready',
  created_at: '',
  updated_at: '',
};
const response = (data: unknown) => ({ ok: true, json: async () => data });

function setup(canManage = true) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    logger: { log: jest.fn(), warn: jest.fn(), error: jest.fn() },
  });
  fetchMock.mockImplementation(async (url: string) => {
    if (url.endsWith('/me'))
      return response({ can_manage: canManage, company_name: 'Empresa', user: {} });
    return response({ documents: [document], total: 1, max_file_mb: 10 });
  });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  const hook = renderHook(({ userId }) => useLibrary(userId), {
    wrapper,
    initialProps: { userId: 'user-one' },
  });
  return { ...hook, client };
}

describe('Library session ownership', () => {
  it('does not start the document request before /me authorizes access', async () => {
    const { result, unmount } = setup();
    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true));
    expect(fetchMock.mock.calls[0][0]).toBe('/api/company-data/me');
    expect(fetchMock.mock.calls[1][0]).toBe('/api/company-data/documents');
    unmount();
  });

  it('rejects management operations without can_manage even if invoked outside the UI', async () => {
    const { result, unmount } = setup(false);
    await waitFor(() => expect(result.current.access.isSuccess).toBe(true));
    let failure: unknown;
    await act(async () => {
      try {
        await result.current.remove.mutateAsync('one');
      } catch (error) {
        failure = error;
      }
    });
    expect(failure).toEqual(new CompanyApiError(403));
    expect(fetchMock.mock.calls.some(([, options]) => options.method === 'DELETE')).toBe(false);
    unmount();
  });

  it('aborts late uploads and removes private query and mutation caches on unmount', async () => {
    const { result, client, unmount } = setup();
    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true));
    let finish: (value: unknown) => void = () => undefined;
    let signal: AbortSignal | undefined;
    fetchMock.mockImplementation((_url, options) => {
      signal = options.signal;
      return new Promise((resolve) => {
        finish = resolve;
      });
    });
    let operation: Promise<unknown>;
    act(() => {
      operation = result.current.upload
        .mutateAsync([new File(['secret'], 'private.txt')])
        .catch((error) => error);
    });
    await waitFor(() => expect(signal).toBeDefined());
    unmount();
    expect(signal?.aborted).toBe(true);
    expect(client.getQueriesData(companyKeys.all('user-one'))).toEqual([]);
    expect(client.getMutationCache().findAll({ mutationKey: companyKeys.all('user-one') })).toEqual(
      [],
    );
    finish(response({ documents: [document], duplicates: [] }));
    const error = await operation!;
    expect(error).toMatchObject({ name: 'AbortError' });
    expect(client.getQueriesData(companyKeys.all('user-one'))).toEqual([]);
  });

  it('never retains the old identity data after a user change', async () => {
    const { result, rerender, client, unmount } = setup();
    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true));
    rerender({ userId: 'user-two' });
    expect(result.current.documents.data).toBeUndefined();
    expect(client.getQueriesData(companyKeys.all('user-one'))).toEqual([]);
    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true));
    unmount();
  });

  it('uses a temporary object URL for download and revokes it when leaving the page', async () => {
    const { result, unmount } = setup();
    await waitFor(() => expect(result.current.documents.isSuccess).toBe(true));
    const create = jest.fn(() => 'blob:private');
    const revoke = jest.fn();
    Object.defineProperty(URL, 'createObjectURL', { configurable: true, value: create });
    Object.defineProperty(URL, 'revokeObjectURL', { configurable: true, value: revoke });
    const click = jest
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => undefined);
    fetchMock.mockResolvedValue({ ok: true, blob: async () => new Blob(['text']) });
    await act(async () => {
      await result.current.download.mutateAsync(document);
    });
    expect(create).toHaveBeenCalledTimes(1);
    expect(click).toHaveBeenCalledTimes(1);
    expect(window.document.querySelector('a[download]')).toBeNull();
    unmount();
    expect(revoke).toHaveBeenCalledWith('blob:private');
  });
});
