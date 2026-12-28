import { request, EModelEndpoint } from 'librechat-data-provider';
import type { TEndpointsConfig } from 'librechat-data-provider';
import {
  companyApi,
  CompanyApiError,
  companyConversationOptions,
  COMPANY_ENDPOINT,
  COMPANY_MODEL,
  needsPolling,
  validateFiles,
} from './api';
import { documentStatus, libraryError } from './presentation';

jest.mock('librechat-data-provider', () => ({
  request: { authenticatedFetch: jest.fn() },
  EModelEndpoint: { custom: 'custom' },
}));
const fetchMock = request.authenticatedFetch as jest.Mock;
const jsonResponse = (body: unknown) => ({ ok: true, json: async () => body });

describe('Company documents API', () => {
  it('uses the existing authenticated same-origin transport and uncached GETs', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ can_manage: false }));
    await companyApi.me();
    await companyApi.documents();
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/company-data/me', {
      signal: undefined,
      cache: 'no-store',
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/company-data/documents', {
      signal: undefined,
      cache: 'no-store',
    });
  });

  it('sends repeated multipart files and mutation marker without a manual content-type or token', async () => {
    fetchMock.mockResolvedValue(jsonResponse({ documents: [], duplicates: [] }));
    const files = [new File(['one'], 'a.txt'), new File(['two'], 'b.md')];
    const controller = new AbortController();
    await companyApi.upload(files, controller.signal);
    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/company-data/documents');
    expect(options.method).toBe('POST');
    expect(options.headers).toEqual({ 'X-TTD-Client': 'library' });
    expect(options.body.getAll('files')).toEqual(files);
    expect(options.signal).toBe(controller.signal);
  });

  it('handles empty DELETE responses and encodes document identifiers', async () => {
    fetchMock.mockResolvedValue({ ok: true });
    const signal = new AbortController().signal;
    await companyApi.remove('a/b', signal);
    await companyApi.retry('a/b', signal);
    expect(fetchMock).toHaveBeenNthCalledWith(1, '/api/company-data/documents/a%2Fb', {
      method: 'DELETE',
      headers: { 'X-TTD-Client': 'library' },
      signal,
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, '/api/company-data/documents/a%2Fb/retry', {
      method: 'POST',
      headers: { 'X-TTD-Client': 'library' },
      signal,
    });
  });

  it('downloads a blob through authenticatedFetch instead of an unauthenticated link', async () => {
    const blob = new Blob(['document']);
    fetchMock.mockResolvedValue({ ok: true, blob: async () => blob });
    const signal = new AbortController().signal;
    expect(await companyApi.download('id', signal)).toBe(blob);
    expect(fetchMock).toHaveBeenCalledWith('/api/company-data/documents/id/download', { signal });
  });

  it('rejects results from a transport that ignores cancellation', async () => {
    const controller = new AbortController();
    fetchMock.mockImplementation(async () => {
      controller.abort();
      return jsonResponse({ documents: [{ name: 'private' }] });
    });
    await expect(companyApi.documents(controller.signal)).rejects.toMatchObject({
      name: 'AbortError',
    });
  });

  it('reports safe status errors without exposing the server response body', async () => {
    fetchMock.mockResolvedValue({ ok: false, status: 403 });
    await expect(companyApi.me()).rejects.toEqual(new CompanyApiError(403));
    expect(libraryError(new CompanyApiError(403))).toContain('permissão');
  });
});

describe('Company document validation and lifecycle', () => {
  it('enforces at most 10 nonempty TXT/MD/text-PDF files, each at most 10 MB', () => {
    const text = new File(['text'], 'notes.TXT');
    expect(validateFiles([text, new File(['%PDF text'], 'doc.pdf')])).toBeNull();
    expect(validateFiles([])).toBe('count');
    expect(validateFiles(Array(11).fill(text))).toBe('count');
    expect(validateFiles([new File(['bad'], 'doc.exe')])).toBe('type');
    expect(validateFiles([new File([], 'empty.md')])).toBe('size');
    const large = new File(['text'], 'large.pdf');
    Object.defineProperty(large, 'size', { configurable: true, value: 10 * 1024 * 1024 });
    expect(validateFiles([large], 20)).toBeNull();
    expect(validateFiles([large], 5)).toBe('size');
    Object.defineProperty(large, 'size', { value: 10 * 1024 * 1024 + 1 });
    expect(validateFiles([large], 20)).toBe('size');
  });

  it.each(['queued', 'processing', 'deleting'])('polls real %s work', (status) => {
    expect(needsPolling({ documents: [{ status }] } as never)).toBe(true);
    expect(documentStatus(status).busy).toBe(true);
  });

  it.each(['ready', 'error', 'unknown'])('does not poll completed/unknown state %s', (status) => {
    expect(needsPolling({ documents: [{ status }] } as never)).toBe(false);
    expect(documentStatus(status).busy).toBe(false);
  });
});

describe('Official LibreChat new conversation selection', () => {
  it('requires the configured custom endpoint and passes model in template and preset, never URL parameters', () => {
    expect(companyConversationOptions()).toBeNull();
    expect(companyConversationOptions({ [COMPANY_ENDPOINT]: {} } as unknown as TEndpointsConfig)).toBeNull();
    const configured = { [COMPANY_ENDPOINT]: { type: EModelEndpoint.custom } } as unknown as TEndpointsConfig;
    const options = companyConversationOptions(configured);
    const selection = { endpoint: 'Talk to Data', endpointType: 'custom', model: COMPANY_MODEL };
    expect(options).toEqual({ template: selection, preset: selection });
    // An explicit 'new' template id would make useNewConvo discard parametric fields.
    expect(options?.template).not.toHaveProperty('conversationId');
  });
});
