import { request, EModelEndpoint } from 'librechat-data-provider';
import type { TEndpointsConfig } from 'librechat-data-provider';

export type DocumentScope = 'corporate' | 'personal' | 'reference';
export type ScopeFilter = 'all' | DocumentScope;

export interface CompanyDocument {
  id: string;
  name: string;
  size: number;
  status: string;
  scope?: DocumentScope;
  is_owner?: boolean;
  version_number?: number;
  sector?: string | null;
  classification?: string | null;
  group_id?: string | null;
  group_name?: string | null;
  deposited_by?: string | null;
  deposited_at?: string | null;
  deposited_source_sha256?: string | null;
  error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentVersionInfo {
  id: string;
  document_id: string;
  version_number: number;
  size: number;
  sha256: string;
  extension: string;
  actor_id?: string | null;
  change_note?: string | null;
  created_at: string;
}

export interface DocumentContentResponse {
  document_id: string;
  name: string;
  extension: string;
  scope: DocumentScope;
  editable: boolean;
  version_number: number;
  content: string;
  versions: DocumentVersionInfo[];
}

export interface DocumentVersionsResponse {
  document_id: string;
  current_version: number;
  versions: DocumentVersionInfo[];
}

export interface DocumentUpdateContentResponse {
  document: CompanyDocument;
  version_number: number;
  versions: DocumentVersionInfo[];
}

export interface ClauseDiffItem {
  index: number;
  type: 'equal' | 'added' | 'removed' | 'modified';
  left_text: string;
  right_text: string;
}

export interface CompanyAccess {
  user: { id?: string; role?: string; name?: string };
  can_manage: boolean;
  can_upload_personal?: boolean;
  company_name: string;
  chat_url: string;
}

export interface PiiScanFinding {
  type: string;
  label: string;
  severity: string;
  count: number;
  masked_samples: string[];
}

export interface PiiScanResult {
  has_pii: boolean;
  total_matches: number;
  summary: string;
  findings: PiiScanFinding[];
  scanner_mode: string;
}

export interface VaultTransparencyResponse {
  user_role: string;
  personal_documents_count: number;
  deposited_corporate_count: number;
  groups: Array<{ id: string; name: string }>;
  what_company_cannot_see: string[];
  what_company_sees: string[];
  your_rights: string[];
  backup_window_note: string;
}

export interface DepositPreviewResponse {
  document_id: string;
  name: string;
  content_sha256: string;
  preview_excerpt: string;
  pii_scan: PiiScanResult;
  available_groups: Array<{ id: string; name: string }>;
  requires_explicit_confirmation: boolean;
}

export interface DepositResponse {
  corporate_document: CompanyDocument;
  source_sha256: string;
  deposited_by: string;
  deposited_at: string;
  pii_scan: PiiScanResult;
  removed_from_vault: boolean;
}

export interface DocumentsResponse {
  documents: CompanyDocument[];
  total: number;
  corporate_total?: number;
  personal_total?: number;
  reference_total?: number;
  max_file_mb: number;
}

export interface UploadResponse {
  documents: CompanyDocument[];
  duplicates: Array<string | { id?: string; name?: string }> | number;
}

export interface ComplianceFrameworkAssessment {
  framework_id: string;
  name: string;
  authority: string;
  needs_compliance: boolean;
  status: 'REQUER_ACAO' | 'ATENCAO' | 'CONFORME_BASICO' | 'NAO_APLICAVEL' | string;
  triggers_found: string[];
  missing_controls: string[];
  recommended_actions: string[];
}

export interface ComplianceAssessment {
  score: number;
  verdict: 'CONFORME' | 'REQUER_REVISAO' | 'RISCO_ELEVADO' | string;
  verdict_label: string;
  needs_compliance: boolean;
  needs_compliance_summary: string;
  applicable_count: number;
  frameworks: ComplianceFrameworkAssessment[];
}

export interface ValidationFinding {
  id: string;
  section_reference: string;
  original_text: string;
  category: string;
  explanation: string;
  severity: string;
  confidence: number;
  proposed_correction: string;
  validation_status: string;
  reviewer_id?: string | null;
  reviewed_at?: string | null;
  review_note?: string | null;
  source_references?: string[];
}

export interface AppliedCorrectionRecord {
  finding_id: string;
  section_reference: string;
  category: string;
  mode: string;
  accepted_by: string;
  accepted_at?: string | null;
  summary: string;
}

export interface ApplyCorrectionsResponse {
  document: CompanyDocument;
  previous_version: number;
  version_number: number;
  versions: DocumentVersionInfo[];
  applied_count: number;
  applied_findings: AppliedCorrectionRecord[];
  diff_summary: { added: number; removed: number; modified: number; unchanged: number };
  clause_diffs: ClauseDiffItem[];
  redline_download_url: string;
  audit: {
    applied_by: string;
    applied_at: string;
    job_id: string;
    accepted_by: string[];
  };
}

export interface ValidationReferenceLink {
  id: string;
  name: string;
  sector?: string | null;
  classification?: string | null;
  page?: number | null;
  excerpt: string;
}

export interface ValidationResponse {
  job: {
    id: string;
    document_id: string;
    document_name: string;
    review_type: string;
    disclaimer: string;
    proposed_revision?: string;
    created_at?: string;
  };
  findings: ValidationFinding[];
  compliance_assessment: ComplianceAssessment;
  reference_links: ValidationReferenceLink[];
  proposed_revision: string;
}

export interface DocumentTemplate {
  id: string;
  title: string;
  category: string;
  description: string;
  default_frameworks: string[];
  recommended_for: string;
}

export interface StudioFramework {
  id: string;
  name: string;
  authority: string;
  clause_version?: string;
  clause_updated_at?: string;
  clause_revision_note?: string;
}

export interface ClauseVersionMeta {
  framework_id: string;
  name: string;
  version: string;
  updated_at: string;
  revision_note: string;
}

export interface ReferenceAnnexItem {
  name: string;
  scope: string;
  page?: number | null;
  excerpt: string;
}

export interface TemplatesCatalogResponse {
  templates: DocumentTemplate[];
  frameworks: StudioFramework[];
  disclaimer: string;
}

export interface CompareResponse {
  left: { id: string; name: string; compliance?: ComplianceAssessment | null };
  right: { id: string; name: string; compliance?: ComplianceAssessment | null };
  differences: Array<{ dimension: string; only_in_left: string[]; only_in_right: string[] }>;
  clause_diffs?: ClauseDiffItem[];
  diff_summary?: { added: number; removed: number; modified: number; unchanged: number };
  shared_references: string[];
  identical_text: boolean;
  disclaimer: string;
}

export interface DocumentXrayResponse {
  document_id: string;
  document_name: string;
  page_count: number;
  word_count: number;
  parties: string[];
  dates: string[];
  deadlines: string[];
  values: string[];
  references: string[];
  obligations: string[];
  renewal: string[];
  termination: string[];
  compliance_summary: {
    score: number;
    verdict: string;
    verdict_label: string;
    applicable_count: number;
    applicable_frameworks: Array<{
      framework_id: string;
      name: string;
      authority: string;
      status: string;
    }>;
  };
  disclaimer: string;
}

export interface GenerateDraftPayload {
  template_id: string;
  title?: string;
  company_name?: string;
  counterparty?: string;
  objective?: string;
  duration_or_value?: string;
  vigencia?: string;
  pre_aviso?: string;
  valor?: string;
  limite_responsabilidade?: string;
  foro?: string;
  prazo_sanacao?: string;
  extra_notes?: string;
  frameworks?: string[];
  reference_doc_ids?: string[];
  use_ai?: boolean;
  edited_content?: string;
  save_scope?: 'personal' | 'corporate';
}

export interface GenerateDraftResponse {
  template_id: string;
  title: string;
  suggested_filename: string;
  suggested_docx_filename: string;
  frameworks: string[];
  clause_versions?: ClauseVersionMeta[];
  unfilled_placeholders?: string[];
  ready_for_final_export?: boolean;
  ai_refined: boolean;
  ai_refinement_status?: 'not_requested' | 'accepted' | 'rejected' | 'unavailable' | string;
  ai_refinement_reasons?: string[];
  ai_refinement_num_ctx?: number;
  ai_sections_refined?: number;
  ai_proposed_content?: string | null;
  ai_proposed_diff?: ClauseDiffItem[] | null;
  reference_count?: number;
  reference_annex_title?: string | null;
  reference_annex_markdown?: string | null;
  reference_items?: ReferenceAnnexItem[];
  content: string;
  disclaimer: string;
  saved_document?: CompanyDocument | null;
}

export const COMPANY_ENDPOINT = 'Talk to Data';
export const COMPANY_MODEL = 'cliente-dados:4b';
export const MAX_UPLOAD_FILES = 10;
export const MAX_UPLOAD_MB = 10;

/**
 * Esta API é uma extensão privada do cliente, não um segundo sistema de login.
 * O transporte do LibreChat acrescenta o bearer atual e renova a sessão quando
 * necessário; nunca lemos, copiamos ou persistimos credenciais nesta funcionalidade.
 * Mantemos o contrato local porque a integração não altera os pacotes partilhados.
 */
const API_ROOT = '/api/company-data';

/** Apenas códigos HTTP chegam à UI: mensagens técnicas podem conter dados do documento. */
export class CompanyApiError extends Error {
  constructor(public readonly status: number) {
    super('Company documents request failed');
    this.name = 'CompanyApiError';
  }
}

async function response(path: string, options: RequestInit = {}): Promise<Response> {
  const result = await request.authenticatedFetch(`${API_ROOT}${path}`, options);
  // A renovação da sessão pode terminar depois do unmount. Mesmo que um transporte
  // ignore o cancelamento, não aceitamos o resultado de uma operação já cancelada.
  options.signal?.throwIfAborted();
  if (!result.ok) {
    throw new CompanyApiError(result.status);
  }
  return result;
}

async function json<T>(path: string, options: RequestInit = {}): Promise<T> {
  const result = await response(path, options);
  const data: T = await result.json();
  options.signal?.throwIfAborted();
  return data;
}

const documentPath = (id: string) => `/documents/${encodeURIComponent(id)}`;
const mutationHeaders = { 'X-TTD-Client': 'library' };

export const companyApi = {
  me: (signal?: AbortSignal) => json<CompanyAccess>('/me', { signal, cache: 'no-store' }),
  documents: (signal?: AbortSignal) =>
    json<DocumentsResponse>('/documents', { signal, cache: 'no-store' }),
  upload: (files: File[], signal: AbortSignal, scope?: DocumentScope, groupId?: string) => {
    const body = new FormData();
    if (scope) {
      body.append('scope', scope);
    }
    if (groupId) {
      body.append('group_id', groupId);
    }
    files.forEach((file) => body.append('files', file));
    // O browser tem de gerar o boundary multipart; não fixar Content-Type.
    return json<UploadResponse>('/documents', {
      method: 'POST',
      headers: mutationHeaders,
      body,
      signal,
    });
  },
  retry: async (id: string, signal: AbortSignal) => {
    await response(`${documentPath(id)}/retry`, {
      method: 'POST',
      headers: mutationHeaders,
      signal,
    });
  },
  remove: async (id: string, signal: AbortSignal) => {
    // DELETE pode responder sem corpo (204); não tentar descodificar JSON.
    await response(documentPath(id), { method: 'DELETE', headers: mutationHeaders, signal });
  },
  download: async (id: string, signal: AbortSignal) => {
    const result = await response(`${documentPath(id)}/download`, { signal });
    const blob = await result.blob();
    signal.throwIfAborted();
    return blob;
  },
  validate: (id: string, reviewType: string, signal?: AbortSignal) =>
    json<ValidationResponse>(`${documentPath(id)}/validate`, {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify({ review_type: reviewType }),
      signal,
    }),
  decideFinding: (
    findingId: string,
    decision: 'ACCEPTED' | 'REJECTED' | 'DEFERRED' | 'PENDING_REVIEW',
    note?: string,
    signal?: AbortSignal,
  ) =>
    json<{ finding: ValidationFinding }>(
      `/document-intelligence/findings/${encodeURIComponent(findingId)}/decision`,
      {
        method: 'POST',
        headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision, note: note || undefined }),
        signal,
      },
    ),
  applyCorrections: (
    documentId: string,
    payload: { job_id?: string; finding_ids?: string[]; change_note?: string } = {},
    signal?: AbortSignal,
  ) =>
    json<ApplyCorrectionsResponse>(`${documentPath(documentId)}/apply-corrections`, {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    }),
  downloadVersionRedlineDocx: async (
    documentId: string,
    versionNumber: number,
    againstVersion?: number,
    signal?: AbortSignal,
  ) => {
    const qs = againstVersion ? `?against=${encodeURIComponent(String(againstVersion))}` : '';
    const result = await response(
      `${documentPath(documentId)}/versions/${encodeURIComponent(String(versionNumber))}/redline-docx${qs}`,
      { signal },
    );
    return result.blob();
  },
  xray: (id: string, signal?: AbortSignal) =>
    json<DocumentXrayResponse>(`${documentPath(id)}/xray`, { signal, cache: 'no-store' }),
  downloadValidationReport: async (
    id: string,
    format: 'docx' | 'md' | 'pdf' | 'redline_docx',
    signal?: AbortSignal,
  ) => {
    const result = await response(`${documentPath(id)}/validation-export?format=${format}`, {
      signal,
    });
    return result.blob();
  },
  templates: (signal?: AbortSignal) =>
    json<TemplatesCatalogResponse>('/documents/templates', { signal, cache: 'no-store' }),
  compare: (left: string, right: string, signal?: AbortSignal) =>
    json<CompareResponse>('/documents/compare', {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify({ left_document_id: left, right_document_id: right }),
      signal,
    }),
  compareRedlineDocx: async (left: string, right: string, signal?: AbortSignal) => {
    const result = await response('/documents/compare-redline-docx', {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify({ left_document_id: left, right_document_id: right }),
      signal,
    });
    return result.blob();
  },
  generateDraft: (payload: GenerateDraftPayload, signal?: AbortSignal) =>
    json<GenerateDraftResponse>('/documents/generate', {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    }),
  exportDocx: async (
    title: string,
    content: string,
    signal?: AbortSignal,
    exportMode?: 'draft' | 'final',
  ) => {
    const body: Record<string, string> = { title, content };
    if (exportMode) {
      body.export_mode = exportMode;
    }
    const result = await response('/documents/export-docx', {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
    return result.blob();
  },
  exportPdf: async (
    title: string,
    content: string,
    signal?: AbortSignal,
    exportMode?: 'draft' | 'final',
  ) => {
    const body: Record<string, string> = { title, content };
    if (exportMode) {
      body.export_mode = exportMode;
    }
    const result = await response('/documents/export-pdf', {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal,
    });
    return result.blob();
  },
  getContent: (id: string, signal?: AbortSignal) =>
    json<DocumentContentResponse>(`${documentPath(id)}/content`, { signal, cache: 'no-store' }),
  updateContent: (
    id: string,
    content: string,
    changeNote?: string,
    signal?: AbortSignal,
  ) =>
    json<DocumentUpdateContentResponse>(`${documentPath(id)}/content`, {
      method: 'PUT',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify({ content, change_note: changeNote || undefined }),
      signal,
    }),
  listVersions: (id: string, signal?: AbortSignal) =>
    json<DocumentVersionsResponse>(`${documentPath(id)}/versions`, { signal, cache: 'no-store' }),
  restoreVersion: (id: string, versionNumber: number, signal?: AbortSignal) =>
    json<DocumentUpdateContentResponse>(`${documentPath(id)}/versions/${versionNumber}/restore`, {
      method: 'POST',
      headers: mutationHeaders,
      signal,
    }),
  getPlaceholders: (id: string, signal?: AbortSignal) =>
    json<{ document_id: string; name: string; placeholders: string[] }>(
      `${documentPath(id)}/placeholders`,
      { signal, cache: 'no-store' },
    ),
  fillTemplateBlob: async (
    id: string,
    values: Record<string, string>,
    outputName?: string,
    signal?: AbortSignal,
  ) => {
    const result = await response(`${documentPath(id)}/fill-template`, {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify({ values, output_name: outputName || undefined }),
      signal,
    });
    return result.blob();
  },
  fillTemplateSave: (
    id: string,
    values: Record<string, string>,
    saveScope: 'personal' | 'corporate',
    outputName?: string,
    signal?: AbortSignal,
  ) =>
    json<{ replaced: number; saved_document: CompanyDocument }>(
      `${documentPath(id)}/fill-template`,
      {
        method: 'POST',
        headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
        body: JSON.stringify({
          values,
          output_name: outputName || undefined,
          save_scope: saveScope,
        }),
        signal,
      },
    ),
  vaultTransparency: (signal?: AbortSignal) =>
    json<VaultTransparencyResponse>('/vault/transparency', { signal, cache: 'no-store' }),
  depositPreview: (id: string, signal?: AbortSignal) =>
    json<DepositPreviewResponse>(`${documentPath(id)}/deposit-preview`, {
      method: 'POST',
      headers: mutationHeaders,
      signal,
    }),
  depositToMemory: (
    id: string,
    payload: { confirmed: boolean; group_id?: string | null; remove_from_vault?: boolean },
    signal?: AbortSignal,
  ) =>
    json<DepositResponse>(`${documentPath(id)}/deposit`, {
      method: 'POST',
      headers: { ...mutationHeaders, 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal,
    }),
};

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = window.document.createElement('a');
  link.href = url;
  link.download = filename;
  window.document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Chaves com identidade: nunca reutilizar a biblioteca ou permissões de outro utilizador. */
export const companyKeys = {
  all: (userId: string) => ['company-documents', userId] as const,
  me: (userId: string) => [...companyKeys.all(userId), 'me'] as const,
  documents: (userId: string) => [...companyKeys.all(userId), 'documents'] as const,
};

/** Só os trabalhos ainda em curso justificam polling. Erros exigem intervenção explícita. */
export function needsPolling(data?: DocumentsResponse): boolean {
  return !!data?.documents.some((document) =>
    [
      'queued',
      'queue',
      'pending',
      'uploaded',
      'processing',
      'indexing',
      'retrying',
      'deleting',
    ].includes(document.status),
  );
}

/** Validar o lote inteiro antes do POST evita uploads parciais pouco claros. */
export function validateFiles(
  files: File[],
  maxFileMB = MAX_UPLOAD_MB,
): 'count' | 'type' | 'size' | null {
  if (!files.length || files.length > MAX_UPLOAD_FILES) {
    return 'count';
  }
  if (files.some((file) => !/\.(txt|md|pdf)$/i.test(file.name))) {
    return 'type';
  }
  const limit = Math.min(MAX_UPLOAD_MB, maxFileMB) * 1024 * 1024;
  if (files.some((file) => file.size > limit || file.size === 0)) {
    return 'size';
  }
  // PDFs digitalizados são rejeitados pelo processador do servidor, que verifica
  // a existência de texto extraível. A extensão no cliente não comprova o conteúdo.
  return null;
}

/** Um preset explícito impede preferências anteriores/model specs de trocar este destino. */
export function companyConversationOptions(endpoints?: TEndpointsConfig) {
  if (
    !endpoints?.[COMPANY_ENDPOINT] ||
    endpoints[COMPANY_ENDPOINT].type !== EModelEndpoint.custom
  ) {
    return null;
  }
  const selection = {
    endpoint: COMPANY_ENDPOINT as EModelEndpoint,
    endpointType: EModelEndpoint.custom,
    model: COMPANY_MODEL,
  };
  // Não incluir conversationId no template: useNewConvo reduz os templates de
  // endpoints paramétricos com id "new" e poderia descartar o modelo escolhido.
  return { template: selection, preset: selection };
}
