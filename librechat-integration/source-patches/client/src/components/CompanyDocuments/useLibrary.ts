import { useEffect, useRef } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import type { CompanyDocument, DocumentScope } from './api';
import { companyApi, companyKeys, CompanyApiError, needsPolling } from './api';

export type UploadPayload = File[] | { files: File[]; scope?: DocumentScope };

/**
 * A página é montada com key=user.id. O cleanup aborta os pedidos desta instância
 * e elimina os resultados privados, tanto ao sair da página como ao mudar de conta.
 * Não há keepPreviousData, persistência ou dados demonstrativos nesta biblioteca.
 */
export default function useLibrary(userId: string) {
  const queryClient = useQueryClient();
  const controllers = useRef(new Set<AbortController>());
  const objectURLs = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const active = useRef(true);

  useEffect(() => {
    active.current = true;
    const activeControllers = controllers.current;
    const activeURLs = objectURLs.current;
    return () => {
      active.current = false;
      activeControllers.forEach((controller) => controller.abort());
      activeControllers.clear();
      activeURLs.forEach((timer, url) => {
        clearTimeout(timer);
        URL.revokeObjectURL(url);
      });
      activeURLs.clear();
      void queryClient.cancelQueries(companyKeys.all(userId));
      queryClient.removeQueries(companyKeys.all(userId));
      // Mutações também guardam variáveis/resultados (incluindo nomes de arquivos).
      const mutationCache = queryClient.getMutationCache();
      mutationCache.findAll({ mutationKey: companyKeys.all(userId) }).forEach((mutation) => {
        mutationCache.remove(mutation);
      });
    };
  }, [queryClient, userId]);

  /** React Query fornece signal às queries, mas não às mutações: criamos um por operação. */
  const cancellable = async <T>(operation: (signal: AbortSignal) => Promise<T>): Promise<T> => {
    const controller = new AbortController();
    controllers.current.add(controller);
    try {
      const result = await operation(controller.signal);
      controller.signal.throwIfAborted();
      return result;
    } finally {
      controllers.current.delete(controller);
    }
  };

  const access = useQuery(companyKeys.me(userId), ({ signal }) => companyApi.me(signal), {
    cacheTime: 0,
    staleTime: 0,
    retry: false,
    refetchOnWindowFocus: true,
  });
  const documents = useQuery(
    companyKeys.documents(userId),
    ({ signal }) => companyApi.documents(signal),
    {
      enabled: access.isSuccess,
      cacheTime: 0,
      staleTime: 0,
      retry: false,
      refetchOnWindowFocus: true,
      // Não manter polling se a API falhar, a aba estiver oculta ou todos os
      // documentos estiverem prontos/com erro. Reabrir/focar revalida a lista.
      refetchInterval: (data, query) =>
        query.state.status !== 'error' && needsPolling(data) ? 2500 : false,
      refetchIntervalInBackground: false,
    },
  );

  const invalidate = () => {
    if (active.current) {
      return queryClient.invalidateQueries(companyKeys.documents(userId));
    }
  };
  const mutationError = (error: Error) => {
    if (active.current && error instanceof CompanyApiError && error.status === 403) {
      // A autorização pertence ao servidor; revalidar se a função foi revogada
      // enquanto a página estava aberta, sem confiar num papel guardado no browser.
      void queryClient.invalidateQueries(companyKeys.me(userId));
      void invalidate();
    }
  };
  const canManage = active.current && access.isSuccess && access.data.can_manage === true;
  const canUploadPersonal =
    active.current && access.isSuccess && access.data.can_upload_personal === true;

  const isOwnerOfDocument = (id: string) =>
    Boolean(documents.data?.documents.find((item) => item.id === id)?.is_owner);

  const requireUploadAccess = (requestedScope?: DocumentScope) => {
    if (!active.current || !access.isSuccess) {
      throw new CompanyApiError(403);
    }
    if (canManage) {
      return requestedScope;
    }
    if (canUploadPersonal && (!requestedScope || requestedScope === 'personal')) {
      return 'personal' as const;
    }
    throw new CompanyApiError(403);
  };

  const requireDocumentManageAccess = (id: string) => {
    if (!active.current || !access.isSuccess) {
      throw new CompanyApiError(403);
    }
    if (!canManage && !isOwnerOfDocument(id)) {
      throw new CompanyApiError(403);
    }
  };

  const upload = useMutation({
    mutationKey: [...companyKeys.all(userId), 'upload'],
    mutationFn: (payload: UploadPayload) => {
      const files = Array.isArray(payload) ? payload : payload.files;
      const requestedScope = Array.isArray(payload) ? undefined : payload.scope;
      const scope = requireUploadAccess(requestedScope);
      return cancellable((signal) => companyApi.upload(files, signal, scope));
    },
    onSuccess: invalidate,
    onError: mutationError,
  });
  const retry = useMutation({
    mutationKey: [...companyKeys.all(userId), 'retry'],
    mutationFn: (id: string) => {
      requireDocumentManageAccess(id);
      return cancellable((signal) => companyApi.retry(id, signal));
    },
    onSuccess: invalidate,
    onError: mutationError,
  });
  const remove = useMutation({
    mutationKey: [...companyKeys.all(userId), 'delete'],
    mutationFn: (id: string) => {
      requireDocumentManageAccess(id);
      return cancellable((signal) => companyApi.remove(id, signal));
    },
    onSuccess: invalidate,
    onError: mutationError,
  });
  const download = useMutation({
    mutationKey: [...companyKeys.all(userId), 'download'],
    mutationFn: (document: CompanyDocument) =>
      cancellable(async (signal) => {
        const blob = await companyApi.download(document.id, signal);
        signal.throwIfAborted();
        const url = URL.createObjectURL(blob);
        const anchor = window.document.createElement('a');
        anchor.href = url;
        anchor.download = document.name;
        // A revogação imediata pode interromper o download em alguns browsers.
        // O pequeno atraso mantém o URL apenas até o browser iniciar a transferência;
        // sair da página revoga-o imediatamente e cancela este timer.
        const timer = setTimeout(() => {
          URL.revokeObjectURL(url);
          objectURLs.current.delete(url);
        }, 1000);
        objectURLs.current.set(url, timer);
        try {
          window.document.body.appendChild(anchor);
          anchor.click();
        } catch (error) {
          clearTimeout(timer);
          URL.revokeObjectURL(url);
          objectURLs.current.delete(url);
          throw error;
        } finally {
          anchor.remove();
        }
      }),
    onError: mutationError,
  });

  return { access, documents, upload, retry, remove, download };
}
