import { useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Building2,
  Download,
  Edit3,
  FilePlus2,
  FileText,
  Files,
  FolderLock,
  GitCompare,
  MessageSquare,
  RefreshCw,
  Scale,
  ScanSearch,
  Search,
  ShieldCheck,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import {
  Button,
  Spinner,
  OGDialog,
  OGDialogContent,
  OGDialogHeader,
  OGDialogTitle,
} from '@librechat/client';
import type { CompanyDocument, DocumentScope, ScopeFilter } from './api';
import { useAuthContext } from '~/hooks';
import useNewConvo from '~/hooks/useNewConvo';
import { useGetEndpointsQuery } from '~/data-provider';
import OpenSidebar from '~/components/Chat/Menus/OpenSidebar';
import { useSetConvoContext } from '~/Providers/SetConvoContext';
import useDrawerViewport from '~/hooks/Nav/useDrawerViewport';
import { cn } from '~/utils';
import { companyConversationOptions, MAX_UPLOAD_FILES, MAX_UPLOAD_MB, validateFiles } from './api';
import {
  documentStatus,
  fileSize,
  humanizeClassification,
  humanizeSector,
  libraryCopy,
  libraryError,
  updatedDate,
} from './presentation';
import useLibrary from './useLibrary';
import {
  ClientTemplateModal,
  CompareModal,
  DepositToMemoryModal,
  DocumentEditorModal,
  DocumentStudioModal,
  ValidationModal,
  VaultTransparencyModal,
  XrayModal,
} from './Workspace';

/** Root já exige autenticação. A key também isola estado local quando a conta muda. */
export default function CompanyDocuments() {
  const { user, isAuthenticated } = useAuthContext();
  if (!isAuthenticated || !user?.id) {
    return null;
  }
  return <CompanyLibrary key={user.id} userId={user.id} />;
}

export function CompanyLibrary({ userId }: { userId: string }) {
  const library = useLibrary(userId);
  const endpoints = useGetEndpointsQuery();
  const { newConversation } = useNewConvo();
  const hasSetConversation = useSetConvoContext();
  const isSmallScreen = useDrawerViewport();
  const [params] = useSearchParams();
  const selectedId = params.get('document');
  const selectedRow = useRef<HTMLLIElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const deleteTrigger = useRef<HTMLButtonElement | null>(null);
  const [deleteDocument, setDeleteDocument] = useState<CompanyDocument | null>(null);
  const [notice, setNotice] = useState('');
  const [validationError, setValidationError] = useState('');
  const [dragging, setDragging] = useState(false);
  const [scopeFilter, setScopeFilter] = useState<ScopeFilter>('all');
  const [searchQuery, setSearchQuery] = useState('');
  const [uploadScope, setUploadScope] = useState<DocumentScope>('corporate');
  const initialAction = params.get('action');
  const [studioOpen, setStudioOpen] = useState(initialAction === 'create');
  const [compareOpen, setCompareOpen] = useState(initialAction === 'compare');
  const [validateDoc, setValidateDoc] = useState<CompanyDocument | null>(null);
  const [xrayDoc, setXrayDoc] = useState<CompanyDocument | null>(null);
  const [depositDoc, setDepositDoc] = useState<CompanyDocument | null>(null);
  const [privacyOpen, setPrivacyOpen] = useState(false);
  const [editDoc, setEditDoc] = useState<CompanyDocument | null>(null);
  const [templateDoc, setTemplateDoc] = useState<CompanyDocument | null>(null);
  const { access, documents, upload, retry, remove, download } = library;
  const canManage = access.isSuccess && access.data.can_manage === true;
  const canUploadPersonal = access.isSuccess && access.data.can_upload_personal === true;
  const canUpload = canManage || canUploadPersonal;
  const effectiveUploadScope: DocumentScope = canManage ? uploadScope : 'personal';
  const rows = documents.data?.documents ?? [];
  const corporateCount =
    documents.data?.corporate_total ??
    rows.filter((document) => (document.scope ?? 'corporate') === 'corporate').length;
  const personalCount =
    documents.data?.personal_total ??
    rows.filter((document) => document.scope === 'personal').length;
  const referenceCount =
    documents.data?.reference_total ??
    rows.filter((document) => document.scope === 'reference').length;
  const totalCount = documents.data?.total ?? rows.length;
  const normalizedQuery = searchQuery.trim().toLowerCase();
  const visibleRows = rows.filter((document) => {
    if (scopeFilter !== 'all' && (document.scope ?? 'corporate') !== scopeFilter) {
      return false;
    }
    if (!normalizedQuery) {
      return true;
    }
    const haystack = [
      document.name,
      humanizeSector(document.sector),
      humanizeClassification(document.classification),
    ]
      .join(' ')
      .toLowerCase();
    return haystack.includes(normalizedQuery);
  });
  const maxFileMB = Math.min(MAX_UPLOAD_MB, documents.data?.max_file_mb ?? MAX_UPLOAD_MB);
  const conversationOptions = companyConversationOptions(endpoints.data);
  const canAsk = access.isSuccess && endpoints.isSuccess && !!conversationOptions;
  const mutationError = [upload, retry, remove, download].find(
    (mutation) => mutation.isError,
  )?.error;
  const pendingDeleteId = remove.isLoading ? remove.variables : undefined;
  let chatUnavailable =
    'O endpoint “Talk to Data” não está configurado como endpoint personalizado. Peça ao administrador para habilitá-lo com o modelo “cliente-dados:4b”.';
  if (endpoints.isError) {
    chatUnavailable =
      'Não foi possível verificar o chat. Atualize a configuração e tente novamente.';
  } else if (!endpoints.isSuccess || access.isLoading) {
    chatUnavailable = 'Verificando o acesso e a configuração do chat…';
  } else if (!access.isSuccess) {
    chatUnavailable = 'O chat da biblioteca ficará disponível após validar seu acesso.';
  }

  // Links de fontes apontam para a mesma rota. Só realçam registros que a API
  // autoriza; o parâmetro não permite buscar um documento fora desta biblioteca.
  const selectedExists = rows.some((document) => document.id === selectedId);
  useEffect(() => {
    if (selectedExists) {
      selectedRow.current?.scrollIntoView({ block: 'nearest', behavior: 'auto' });
      selectedRow.current?.focus({ preventScroll: true });
    }
  }, [selectedId, selectedExists]);

  useEffect(() => {
    if (!canUpload) {
      setDragging(false);
    }
    if (!canManage && deleteDocument && !deleteDocument.is_owner) {
      setDeleteDocument(null);
    }
  }, [canManage, canUpload, deleteDocument]);

  const resetMutationErrors = () => {
    // Resetar uma operação em curso esconderia o estado «Excluindo/Enviando» e
    // permitiria um segundo clique. Limpar apenas os erros já concluídos.
    [upload, retry, remove, download].forEach((mutation) => {
      if (mutation.isError) {
        mutation.reset();
      }
    });
  };

  const uploadFiles = (files: File[]) => {
    if (!canUpload || upload.isLoading) {
      return;
    }
    setNotice('');
    const invalid = validateFiles(files, maxFileMB);
    const messages = {
      count: `Selecione de 1 a ${MAX_UPLOAD_FILES} arquivos por envio.`,
      type: 'Use apenas arquivos TXT, MD ou PDF com texto selecionável.',
      size: `Cada arquivo deve ter conteúdo e no máximo ${maxFileMB} MB.`,
    };
    setValidationError(invalid ? messages[invalid] : '');
    if (invalid) {
      return;
    }
    resetMutationErrors();
    // Callbacks do observer não são executados depois do unmount; o hook também
    // aborta o transporte e descarta resultados se a sessão/página terminar.
    const onUploadSuccess = (result: { documents: CompanyDocument[]; duplicates?: unknown }) => {
      const duplicateCount = Array.isArray(result.duplicates)
        ? result.duplicates.length
        : typeof result.duplicates === 'number'
          ? result.duplicates
          : 0;
      setNotice(
        `${result.documents.length} documento(s) recebido(s).` +
          (duplicateCount ? ` ${duplicateCount} duplicado(s) ignorado(s).` : '') +
          ' Acompanhe o processamento na lista.',
      );
    };
    if (canManage && effectiveUploadScope === 'corporate') {
      upload.mutate(files, { onSuccess: onUploadSuccess });
      return;
    }
    upload.mutate({ files, scope: effectiveUploadScope }, { onSuccess: onUploadSuccess });
  };

  const askDocuments = () => {
    // Verificar novamente no clique. O chat oficial gere draft, anexos, estado e
    // navegação; não montamos outro composer nem inventamos parâmetros de URL.
    const options = companyConversationOptions(endpoints.data);
    if (!canAsk || !options) {
      return;
    }
    // Ao entrar diretamente na biblioteca, ChatRoute ainda não foi montado.
    // Marcar a seleção explícita antes de navegar impede uma segunda criação
    // de conversa que substituiria Talk to Data pelo preset geral do utilizador.
    const previouslyInitialized = hasSetConversation.current;
    hasSetConversation.current = true;
    try {
      newConversation(options);
    } catch (error) {
      hasSetConversation.current = previouslyInitialized;
      throw error;
    }
  };

  return (
    <section
      aria-labelledby="company-documents-title"
      className="bg-surface-canvas text-text-primary flex h-full w-full flex-col overflow-hidden"
    >
      <header className="border-border-light bg-surface-primary/95 flex shrink-0 items-center justify-between gap-3 border-b px-4 py-3.5 shadow-2xs backdrop-blur-sm sm:px-6">
        <div className="flex min-w-0 items-center gap-3">
          {isSmallScreen && <OpenSidebar testId="company-documents-open-sidebar" />}
          <img
            src="/assets/aegisbox/aegisbox-emblem.png"
            alt="AegisBox Europe"
            className="h-10 w-10 shrink-0 rounded-xl object-cover shadow-sm ring-1 ring-black/10 dark:ring-white/15"
          />
          <div className="min-w-0 flex-1">
            <h1 id="company-documents-title" className="truncate text-lg font-semibold tracking-tight">
              {libraryCopy.title}
            </h1>
            <p className="text-text-secondary truncate text-xs font-medium">
              {access.data?.company_name ? `${access.data.company_name} · ` : ''}
              {libraryCopy.subtitle}
            </p>
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={() => setPrivacyOpen(true)}>
            <ShieldCheck className="size-4 text-emerald-600" aria-hidden="true" />
            A minha privacidade
          </Button>
          <Button variant="outline" size="sm" onClick={() => setCompareOpen(true)}>
            <GitCompare className="size-4" aria-hidden="true" />
            Comparar
          </Button>
          <Button
            size="sm"
            onClick={() => setStudioOpen(true)}
            className="bg-indigo-600 text-white shadow-sm hover:bg-indigo-700 dark:bg-indigo-600 dark:hover:bg-indigo-500"
          >
            <FilePlus2 className="size-4" aria-hidden="true" />
            Criar Documento
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={askDocuments}
            disabled={!canAsk}
            aria-describedby={!canAsk ? 'company-chat-unavailable' : undefined}
          >
            <MessageSquare className="size-4" aria-hidden="true" />
            {libraryCopy.ask}
          </Button>
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <div className="mx-auto flex w-full max-w-5xl flex-col gap-4">
          {documents.data && (
            <div
              role="group"
              aria-label="Filtrar por origem"
              className="grid grid-cols-2 gap-3 lg:grid-cols-4"
            >
              {(
                [
                  {
                    id: 'all',
                    label: 'Todos',
                    count: totalCount,
                    hint: 'Toda a biblioteca acessível',
                    icon: Files,
                    topAccent: 'border-t-[3px] border-t-slate-600',
                    iconCls: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200',
                  },
                  {
                    id: 'reference',
                    label: libraryCopy.scopeReference,
                    count: referenceCount,
                    hint: 'Legislação oficial e modelos',
                    icon: Scale,
                    topAccent: 'border-t-[3px] border-t-amber-500',
                    iconCls: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300',
                  },
                  {
                    id: 'corporate',
                    label: libraryCopy.scopeCorporate,
                    count: corporateCount,
                    hint: 'Partilhados com a empresa',
                    icon: Building2,
                    topAccent: 'border-t-[3px] border-t-indigo-600',
                    iconCls: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300',
                  },
                  {
                    id: 'personal',
                    label: libraryCopy.scopePersonal,
                    count: personalCount,
                    hint: 'Os seus rascunhos privados',
                    icon: FolderLock,
                    topAccent: 'border-t-[3px] border-t-teal-600',
                    iconCls: 'bg-teal-100 text-teal-700 dark:bg-teal-950/60 dark:text-teal-300',
                  },
                ] as const
              ).map((tab) => {
                const active = scopeFilter === tab.id;
                const TabIcon = tab.icon;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    aria-label={`${tab.label} (${tab.count})`}
                    aria-pressed={active}
                    onClick={() => setScopeFilter(tab.id)}
                    className={cn(
                      'border-border-light bg-surface-primary hover:bg-surface-hover flex flex-col justify-between rounded-2xl border p-3.5 text-left shadow-sm transition-all',
                      tab.topAccent,
                      active &&
                        'border-indigo-500 bg-indigo-50/40 ring-2 ring-indigo-500/70 dark:border-indigo-400 dark:bg-indigo-950/30',
                    )}
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="text-text-secondary text-xs font-semibold">{tab.label}</span>
                      <span className={cn('flex h-7 w-7 items-center justify-center rounded-lg', tab.iconCls)}>
                        <TabIcon className="size-3.5" aria-hidden="true" />
                      </span>
                    </div>
                    <div className="mt-2 flex items-baseline justify-between gap-2">
                      <span className="text-2xl font-bold tracking-tight tabular-nums">{tab.count}</span>
                      <span className="text-text-secondary truncate text-[11px]">{tab.hint}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
          {!canAsk && (
            <p id="company-chat-unavailable" className="text-text-secondary text-sm">
              {chatUnavailable}
              {endpoints.isError && (
                <Button variant="link" onClick={() => void endpoints.refetch()}>
                  {libraryCopy.tryAgain}
                </Button>
              )}
            </p>
          )}
          {access.isLoading && (
            <p role="status" className="flex items-center gap-2 text-sm">
              <Spinner className="size-4" />
              {libraryCopy.loadingAccess}
            </p>
          )}
          {access.isError && (
            <div role="alert" className="text-text-destructive text-sm">
              <p>{libraryError(access.error)}</p>
              <Button variant="outline" className="mt-2" onClick={() => void access.refetch()}>
                {libraryCopy.tryAgain}
              </Button>
            </div>
          )}
          {access.isSuccess && (
            <>
              {!canManage && <p className="text-text-secondary text-sm">{libraryCopy.reader}</p>}
              {canUpload && (
                <div
                  className={cn(
                    'border-border-medium bg-surface-primary flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-dashed px-4 py-3 shadow-sm transition-colors',
                    dragging && 'bg-surface-hover border-indigo-400',
                  )}
                  onDragOver={(event) => {
                    event.preventDefault();
                    if (!upload.isLoading) {
                      event.dataTransfer.dropEffect = 'copy';
                      setDragging(true);
                    }
                  }}
                  onDragLeave={(event) => {
                    if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                      setDragging(false);
                    }
                  }}
                  onDrop={(event) => {
                    event.preventDefault();
                    setDragging(false);
                    uploadFiles(Array.from(event.dataTransfer.files));
                  }}
                  aria-busy={upload.isLoading}
                >
                  <h2 className="text-sm font-semibold">{libraryCopy.uploadTitle}</h2>
                  {canManage ? (
                    <div
                      role="group"
                      aria-label="Destino do envio"
                      className="flex flex-wrap gap-1.5"
                    >
                      <Button
                        type="button"
                        size="sm"
                        variant={uploadScope === 'corporate' ? 'default' : 'outline'}
                        aria-pressed={uploadScope === 'corporate'}
                        onClick={() => setUploadScope('corporate')}
                        className="h-7 px-2.5 text-xs"
                      >
                        <Building2 className="size-3.5" aria-hidden="true" />
                        Base Corporativa (toda a empresa)
                      </Button>
                      <Button
                        type="button"
                        size="sm"
                        variant={uploadScope === 'personal' ? 'default' : 'outline'}
                        aria-pressed={uploadScope === 'personal'}
                        onClick={() => setUploadScope('personal')}
                        className="h-7 px-2.5 text-xs"
                      >
                        <FolderLock className="size-3.5" aria-hidden="true" />
                        Meus Documentos (só para mim)
                      </Button>
                    </div>
                  ) : (
                    <p className="inline-flex items-center gap-1.5 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-xs font-medium text-teal-800 dark:border-teal-800/50 dark:bg-teal-950/40 dark:text-teal-200">
                      <FolderLock className="size-3.5" aria-hidden="true" />
                      Privado · {libraryCopy.scopePersonal}
                    </p>
                  )}
                  <p id="company-upload-help" className="text-text-secondary text-xs">
                    TXT, MD ou PDF (máx. {maxFileMB} MB) · Arraste para aqui
                  </p>
                  <input
                    ref={fileInput}
                    type="file"
                    multiple
                    accept=".txt,.md,.pdf,text/plain,text/markdown,application/pdf"
                    className="sr-only"
                    tabIndex={-1}
                    aria-label="Selecionar documentos"
                    aria-describedby="company-upload-help"
                    disabled={upload.isLoading}
                    onChange={(event) => {
                      uploadFiles(Array.from(event.target.files ?? []));
                      event.target.value = '';
                    }}
                  />
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={upload.isLoading}
                    onClick={() => fileInput.current?.click()}
                  >
                    {upload.isLoading ? (
                      <Spinner className="size-4" />
                    ) : (
                      <Upload className="size-4" aria-hidden="true" />
                    )}
                    {upload.isLoading ? 'Enviando arquivos…' : 'Selecionar arquivos'}
                  </Button>
                </div>
              )}
              {validationError && (
                <p role="alert" className="text-text-destructive text-sm">
                  {validationError}
                </p>
              )}
              {mutationError && (
                <p role="alert" className="text-text-destructive text-sm">
                  {libraryError(mutationError)}
                </p>
              )}
              {notice && (
                <p
                  role="status"
                  className="rounded-xl border border-teal-200 bg-teal-50 px-4 py-2.5 text-sm text-teal-900 dark:border-teal-800/50 dark:bg-teal-950/40 dark:text-teal-100"
                >
                  {notice}
                </p>
              )}
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-sm font-semibold">
                  {libraryCopy.files}{' '}
                  {documents.data && (
                    <span className="text-text-secondary font-normal">
                      ({visibleRows.length})
                    </span>
                  )}
                </h2>
                <div className="flex flex-1 flex-wrap items-center justify-end gap-2">
                  <div className="relative min-w-[200px] max-w-xs flex-1">
                    <Search className="text-text-secondary pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2" aria-hidden="true" />
                    <input
                      type="search"
                      aria-label="Pesquisar documentos"
                      placeholder="Pesquisar por nome ou área…"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      className="border-border-light bg-surface-primary focus:border-indigo-500 h-8 w-full rounded-lg border pr-7 pl-8 text-xs outline-none"
                    />
                    {searchQuery && (
                      <button
                        type="button"
                        aria-label="Limpar pesquisa"
                        onClick={() => setSearchQuery('')}
                        className="text-text-secondary hover:text-text-primary absolute top-1/2 right-2 -translate-y-1/2"
                      >
                        <X className="size-3.5" />
                      </button>
                    )}
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={documents.isFetching}
                    onClick={() => void documents.refetch()}
                  >
                    {documents.isFetching ? (
                      <Spinner className="size-4" />
                    ) : (
                      <RefreshCw className="size-4" aria-hidden="true" />
                    )}
                    {libraryCopy.refresh}
                  </Button>
                </div>
              </div>
              {documents.isLoading && (
                <p role="status" className="flex items-center gap-2 text-sm">
                  <Spinner className="size-4" />
                  {libraryCopy.loadingDocuments}
                </p>
              )}
              {documents.isError && (
                <p role="alert" className="text-text-destructive text-sm">
                  {libraryError(documents.error)}
                </p>
              )}
              {selectedId && documents.isSuccess && !selectedExists && (
                <p role="status" className="text-text-secondary text-sm">
                  {libraryCopy.missingSource}
                </p>
              )}
              {documents.isSuccess && visibleRows.length === 0 && (
                <div className="border-border-light bg-surface-primary rounded-2xl border p-6 shadow-sm">
                  <p className="font-medium">{libraryCopy.empty}</p>
                  <p className="text-text-secondary mt-1 text-sm">
                    {scopeFilter === 'personal'
                      ? 'Envie documentos individuais nesta área para complementar a base corporativa nas suas consultas.'
                      : canManage
                        ? 'Envie o primeiro arquivo para começar a consultar os documentos da empresa.'
                        : 'Um administrador ainda precisa adicionar os documentos da empresa.'}
                  </p>
                </div>
              )}
              {visibleRows.length > 0 && (
                <ul
                  aria-label="Documentos compartilhados"
                  className="border-border-light divide-border-light bg-surface-primary divide-y rounded-2xl border shadow-sm"
                >
                  {visibleRows.map((document) => {
                    const deleting =
                      document.status === 'deleting' || pendingDeleteId === document.id;
                    const status = documentStatus(deleting ? 'deleting' : document.status);
                    const selected = document.id === selectedId;
                    const isPersonal = document.scope === 'personal';
                    const isReference = document.scope === 'reference';
                    const canManageRow = canManage || (isPersonal && Boolean(document.is_owner));
                    return (
                      <li
                        key={document.id}
                        ref={selected ? selectedRow : undefined}
                        tabIndex={selected ? -1 : undefined}
                        data-document-id={document.id}
                        className={cn(
                          'flex flex-wrap items-center gap-3 p-4 transition-colors',
                          selected &&
                            'bg-surface-hover ring-focus-control rounded-2xl ring-2 ring-inset',
                        )}
                      >
                        <div
                          className={cn(
                            'flex h-9 w-9 shrink-0 items-center justify-center rounded-xl',
                            isReference
                              ? 'bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300'
                              : isPersonal
                                ? 'bg-teal-50 text-teal-700 dark:bg-teal-950/50 dark:text-teal-300'
                                : 'bg-indigo-50 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300',
                          )}
                        >
                          {isReference ? (
                            <Scale className="size-4" aria-hidden="true" />
                          ) : isPersonal ? (
                            <FolderLock className="size-4" aria-hidden="true" />
                          ) : (
                            <Files className="size-4" aria-hidden="true" />
                          )}
                        </div>
                        <div className="min-w-0 flex-1 basis-44">
                          <div className="flex flex-wrap items-center gap-2">
                            <h3 className="font-medium break-words">{document.name}</h3>
                            {(document.version_number ?? 1) > 1 && (
                              <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
                                v{document.version_number}
                              </span>
                            )}
                            <span
                              className={cn(
                                'rounded-full border px-2 py-0.5 text-[11px] font-medium',
                                isReference
                                  ? 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/50 dark:bg-amber-950/40 dark:text-amber-300'
                                  : isPersonal
                                    ? 'border-teal-200 bg-teal-50 text-teal-700 dark:border-teal-800/50 dark:bg-teal-950/40 dark:text-teal-300'
                                    : 'border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-800/50 dark:bg-indigo-950/40 dark:text-indigo-300',
                              )}
                            >
                              {isReference
                                ? libraryCopy.badgeReference
                                : isPersonal
                                  ? libraryCopy.badgePersonal
                                  : libraryCopy.badgeCorporate}
                            </span>
                            {isReference && document.classification && (
                              <span className="border-border-light bg-surface-primary-alt text-text-secondary rounded-full border px-2 py-0.5 text-[10px] font-medium">
                                {humanizeClassification(document.classification)}
                              </span>
                            )}
                            {isReference && document.sector && (
                              <span className="text-text-secondary text-[11px] font-medium">
                                {humanizeSector(document.sector)}
                              </span>
                            )}
                            {!isReference && !isPersonal && document.group_name && (
                              <span
                                data-testid="doc-group-badge"
                                className="border-indigo-200 bg-indigo-50/70 text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-200 rounded-full border px-2 py-0.5 text-[10px] font-medium"
                              >
                                {document.group_name}
                              </span>
                            )}
                            {!isReference && !isPersonal && document.deposited_by && (
                              <span
                                data-testid="doc-deposited-badge"
                                title={document.deposited_source_sha256 ? `SHA-256: ${document.deposited_source_sha256}` : undefined}
                                className="border-emerald-200 bg-emerald-50/70 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/50 dark:text-emerald-200 rounded-full border px-2 py-0.5 text-[10px] font-medium"
                              >
                                Depositado · SHA-256
                              </span>
                            )}
                          </div>
                          <div className="text-text-secondary mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
                            <span>
                              {libraryCopy.metadata(
                                fileSize(document.size),
                                updatedDate(document.updated_at || document.created_at),
                              )}
                            </span>
                            <span
                              className={cn(
                                'inline-flex items-center gap-1.5 font-medium',
                                status.error ? 'text-text-destructive' : 'text-text-secondary',
                              )}
                            >
                              {status.busy ? (
                                <Spinner className="size-3" />
                              ) : (
                                <span
                                  aria-hidden="true"
                                  className={cn(
                                    'h-1.5 w-1.5 rounded-full',
                                    status.error ? 'bg-red-500' : 'bg-emerald-500',
                                  )}
                                />
                              )}
                              {status.label}
                            </span>
                          </div>
                          {status.error && document.error && (
                            <p className="text-text-destructive mt-1 text-sm break-words">
                              {document.error}
                            </p>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-2">
                          {document.status === 'ready' && (
                            <>
                              <Button
                                variant="outline"
                                size="sm"
                                aria-label={`Raio-X ${document.name}`}
                                onClick={() => setXrayDoc(document)}
                                className="border-amber-200 bg-amber-50/70 text-amber-800 hover:bg-amber-100 dark:border-amber-800/60 dark:bg-amber-950/40 dark:text-amber-200 dark:hover:bg-amber-950/70"
                              >
                                <ScanSearch className="size-4" aria-hidden="true" />
                                Raio-X
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                aria-label={`Validar compliance ${document.name}`}
                                onClick={() => setValidateDoc(document)}
                                className="border-emerald-200 bg-emerald-50/70 text-emerald-800 hover:bg-emerald-100 dark:border-emerald-800/60 dark:bg-emerald-950/40 dark:text-emerald-200 dark:hover:bg-emerald-950/70"
                              >
                                <ShieldCheck className="size-4" aria-hidden="true" />
                                Validar Compliance
                              </Button>
                              {/\.(md|txt|docx)$/i.test(document.name) && (
                                <Button
                                  variant="outline"
                                  size="sm"
                                  aria-label={`Editar ${document.name}`}
                                  onClick={() => setEditDoc(document)}
                                >
                                  <Edit3 className="size-4" aria-hidden="true" />
                                  {canManageRow ? 'Editar / Versões' : 'Ver / Versões'}
                                </Button>
                              )}
                              {/\.docx$/i.test(document.name) && (
                                <Button
                                  variant="outline"
                                  size="sm"
                                  aria-label={`Preencher modelo ${document.name}`}
                                  onClick={() => setTemplateDoc(document)}
                                >
                                  <FileText className="size-4" aria-hidden="true" />
                                  Preencher
                                </Button>
                              )}
                              {isPersonal && document.is_owner && (
                                <Button
                                  variant="outline"
                                  size="sm"
                                  aria-label={`Depositar na memória ${document.name}`}
                                  onClick={() => setDepositDoc(document)}
                                >
                                  <Building2 className="size-4" aria-hidden="true" />
                                  Depositar na memória
                                </Button>
                              )}
                            </>
                          )}
                          <Button
                            variant="outline"
                            size="sm"
                            aria-label={`Baixar ${document.name}`}
                            disabled={deleting || download.isLoading}
                            onClick={() => {
                              resetMutationErrors();
                              download.mutate(document);
                            }}
                          >
                            <Download className="size-4" aria-hidden="true" />
                            {libraryCopy.download}
                          </Button>
                          {canManageRow && status.error && (
                            <Button
                              variant="outline"
                              size="sm"
                              aria-label={`Reprocessar ${document.name}`}
                              disabled={retry.isLoading || deleting}
                              onClick={() => {
                                resetMutationErrors();
                                retry.mutate(document.id);
                              }}
                            >
                              <RefreshCw className="size-4" aria-hidden="true" />
                              {libraryCopy.retry}
                            </Button>
                          )}
                          {canManageRow && (
                            <Button
                              variant="destructive-soft"
                              size="sm"
                              aria-label={`Excluir ${document.name}`}
                              disabled={deleting || remove.isLoading}
                              onClick={(event) => {
                                deleteTrigger.current = event.currentTarget;
                                remove.reset();
                                setDeleteDocument(document);
                              }}
                            >
                              <Trash2 className="size-4" aria-hidden="true" />
                              {deleting ? 'Excluindo…' : 'Excluir'}
                            </Button>
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </>
          )}
        </div>
      </div>
      {xrayDoc && (
        <XrayModal
          doc={xrayDoc}
          onClose={() => setXrayDoc(null)}
          onOpenValidate={(target) => setValidateDoc(target)}
        />
      )}
      {validateDoc && (
        <ValidationModal
          doc={validateDoc}
          onClose={() => setValidateDoc(null)}
          onUpdated={() => void documents.refetch()}
        />
      )}
      {editDoc && (
        <DocumentEditorModal
          doc={editDoc}
          onClose={() => setEditDoc(null)}
          onSaved={() => void documents.refetch()}
        />
      )}
      {templateDoc && (
        <ClientTemplateModal
          doc={templateDoc}
          canManage={canManage}
          onClose={() => setTemplateDoc(null)}
          onSaved={() => void documents.refetch()}
        />
      )}
      {studioOpen && (
        <DocumentStudioModal
          canManage={canManage}
          onClose={() => setStudioOpen(false)}
          onSaved={() => void documents.refetch()}
        />
      )}
      {compareOpen && <CompareModal docs={rows} onClose={() => setCompareOpen(false)} />}
      {privacyOpen && <VaultTransparencyModal onClose={() => setPrivacyOpen(false)} />}
      {depositDoc && (
        <DepositToMemoryModal
          doc={depositDoc}
          onClose={() => setDepositDoc(null)}
          onDeposited={() => void documents.refetch()}
        />
      )}
      {(canManage || Boolean(deleteDocument?.is_owner)) && deleteDocument && (
        <OGDialog
          open
          onOpenChange={(open) => {
            if (!open && !remove.isLoading) {
              setDeleteDocument(null);
            }
          }}
          triggerRef={deleteTrigger}
        >
          <OGDialogContent className="w-11/12 max-w-md" showCloseButton={false}>
            <OGDialogHeader>
              <OGDialogTitle>{libraryCopy.deleteQuestion}</OGDialogTitle>
            </OGDialogHeader>
            <p className="text-text-secondary text-sm break-words">
              {libraryCopy.deleteHelp(deleteDocument.name)}
            </p>
            {remove.isError && (
              <p role="alert" className="text-text-destructive text-sm">
                {libraryError(remove.error)}
              </p>
            )}
            <div className="flex justify-end gap-3 pt-4">
              <Button
                variant="outline"
                disabled={remove.isLoading}
                onClick={() => setDeleteDocument(null)}
              >
                {libraryCopy.cancel}
              </Button>
              <Button
                variant="destructive"
                disabled={remove.isLoading}
                onClick={() => {
                  remove.mutate(deleteDocument.id, { onSuccess: () => setDeleteDocument(null) });
                }}
              >
                {remove.isLoading && <Spinner className="size-4" />}
                {remove.isLoading ? 'Excluindo…' : 'Confirmar exclusão'}
              </Button>
            </div>
          </OGDialogContent>
        </OGDialog>
      )}
    </section>
  );
}
