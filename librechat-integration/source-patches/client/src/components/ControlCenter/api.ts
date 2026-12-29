import { request } from 'librechat-data-provider';
import type {
  AISecurityAssessment,
  AuditData,
  ControlCenterSnapshot,
  SecurityFindingRecord,
  SecurityScanJobRecord,
} from './types';

const CONTROL_CENTER_ENDPOINT = '/api/company-data/control-center';
const CONTROL_CENTER_AUDIT_ENDPOINT = '/api/company-data/control-center/audit';

export class ControlCenterApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = 'ControlCenterApiError';
  }
}

async function handleResponse<T>(response: Response, fallbackMsg: string): Promise<T> {
  if (!response.ok) {
    let detail = '';
    try {
      const parsed = await response.json();
      if (parsed?.detail) detail = String(parsed.detail);
    } catch {
      /* ignore parse failures */
    }
    if (response.status === 401) {
      throw new ControlCenterApiError(
        401,
        detail
          ? `${detail} (HTTP 401).`
          : 'A sessão do LibreChat expirou. Inicie sessão novamente (HTTP 401).',
      );
    }
    if (response.status === 403) {
      throw new ControlCenterApiError(
        403,
        detail ? `${detail} (HTTP 403).` : 'Acesso negado para esta operação (HTTP 403).',
      );
    }
    throw new ControlCenterApiError(
      response.status,
      `${fallbackMsg} (HTTP ${response.status}${detail ? `: ${detail}` : ''}).`,
    );
  }
  return (await response.json()) as T;
}

async function mutateControlCenter<T>(
  path: string,
  method: 'POST' | 'PATCH' | 'DELETE',
  body?: unknown,
): Promise<T> {
  const response = await request.authenticatedFetch(`/api/company-data/control-center${path}`, {
    method,
    cache: 'no-store',
    headers: {
      'X-TTD-Client': 'library',
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  });
  return handleResponse<T>(response, 'Operação administrativa falhou');
}

export async function fetchControlCenterSnapshot(signal?: AbortSignal): Promise<ControlCenterSnapshot> {
  const response = await request.authenticatedFetch(CONTROL_CENTER_ENDPOINT, { cache: 'no-store', signal });
  signal?.throwIfAborted();
  const snapshot = await handleResponse<ControlCenterSnapshot>(
    response,
    'Não foi possível consultar o Centro de Controlo',
  );
  signal?.throwIfAborted();
  return snapshot;
}

export async function fetchControlCenterAudit(
  limit = 50,
  offset = 0,
  signal?: AbortSignal,
  source?: string,
  q?: string,
): Promise<AuditData> {
  const safeLimit = Math.max(1, Math.min(200, Math.floor(limit)));
  const safeOffset = Math.max(0, Math.min(100_000, Math.floor(offset)));
  const params = new URLSearchParams({ limit: String(safeLimit), offset: String(safeOffset) });
  if (source && source !== 'all') params.set('source', source);
  if (q && q.trim()) params.set('q', q.trim().slice(0, 64));
  const response = await request.authenticatedFetch(
    `${CONTROL_CENTER_AUDIT_ENDPOINT}?${params.toString()}`,
    { cache: 'no-store', signal },
  );
  signal?.throwIfAborted();
  return handleResponse<AuditData>(response, 'Não foi possível consultar o registo de auditoria');
}

export async function triggerSecurityScan(scannerId: string, targetId: string): Promise<{ job: SecurityScanJobRecord }> {
  return mutateControlCenter('/security/scans', 'POST', { scanner_id: scannerId, target_id: targetId });
}

export async function fetchSecurityFindings(params?: {
  scanner_id?: string;
  severity?: string;
  status?: string;
}): Promise<{ findings: SecurityFindingRecord[]; total_count: number }> {
  const qs = new URLSearchParams();
  if (params?.scanner_id) qs.set('scanner_id', params.scanner_id);
  if (params?.severity) qs.set('severity', params.severity);
  if (params?.status) qs.set('status', params.status);
  const query = qs.toString() ? `?${qs.toString()}` : '';
  const response = await request.authenticatedFetch(`/api/company-data/control-center/security/findings${query}`, {
    cache: 'no-store',
  });
  return handleResponse(response, 'Falha ao listar achados de segurança');
}

export async function updateFindingStatus(findingId: string, status: string, note = '') {
  return mutateControlCenter(`/security/findings/${encodeURIComponent(findingId)}`, 'PATCH', { status, note });
}

export async function runAISecurityAssessment(targetModel?: string): Promise<{ assessment: AISecurityAssessment }> {
  return mutateControlCenter('/ai-security/assessments', 'POST', targetModel ? { target_model: targetModel } : {});
}

export async function updateComplianceControl(
  controlId: string,
  payload: { assessment_status: string; gaps_text: string; remediation_action: string },
) {
  return mutateControlCenter(`/compliance/controls/${encodeURIComponent(controlId)}`, 'PATCH', payload);
}

export async function addComplianceEvidence(
  controlId: string,
  payload: { evidence_type: string; title: string; reference: string; notes?: string },
) {
  return mutateControlCenter(`/compliance/controls/${encodeURIComponent(controlId)}/evidence`, 'POST', payload);
}

export async function fetchComplianceMarkdownReport(): Promise<string> {
  const response = await request.authenticatedFetch('/api/company-data/control-center/compliance/report?format=markdown', {
    cache: 'no-store',
  });
  if (!response.ok) throw new ControlCenterApiError(response.status, 'Falha ao exportar relatório de conformidade.');
  return response.text();
}

export async function createSovereigntyRecord(payload: Record<string, string>) {
  return mutateControlCenter('/sovereignty/records', 'POST', payload);
}

export async function updateSovereigntyRecord(recordId: string, payload: Record<string, string>) {
  return mutateControlCenter(`/sovereignty/records/${encodeURIComponent(recordId)}`, 'PATCH', payload);
}

export async function switchActiveChatModel(model: string) {
  return mutateControlCenter<{ ok: boolean; configured_chat_model: string }>('/models/active-chat', 'POST', { model });
}

export async function deleteOllamaModel(model: string) {
  return mutateControlCenter<{ ok: boolean; deleted: string }>(`/models/${encodeURIComponent(model)}`, 'DELETE');
}

export async function runRagEvaluation(queries: string[]) {
  return mutateControlCenter<{
    collection_name: string;
    retrieval_distance_threshold: number;
    ready_documents: number;
    results: Array<{ query: string; hits_count: number; usable_hits: number; best_distance: number | null; status: string }>;
  }>('/rag/evaluate', 'POST', { queries });
}

export async function updatePlatformConfig(payload: { deployment_profile?: string; instance_label?: string }) {
  return mutateControlCenter('/platform/config', 'PATCH', payload);
}

export async function fetchSanitizedExport(kind: 'config' | 'diagnostics'): Promise<unknown> {
  const response = await request.authenticatedFetch(`/api/company-data/control-center/export/${kind}`, {
    cache: 'no-store',
  });
  return handleResponse(response, `Falha ao exportar ${kind}`);
}

export async function triggerKnowledgeExtraction(documentId: string, domain?: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/knowledge/extraction/${encodeURIComponent(documentId)}`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify(domain ? { domain } : {}),
    },
  );
  return handleResponse(response, 'Falha na extração de conhecimento');
}

export async function traverseKnowledgeGraph(entityId: string, depth = 2) {
  const response = await request.authenticatedFetch('/api/company-data/knowledge/graph/traverse', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ entity_id: entityId, depth, limit: 60 }),
  });
  return handleResponse<{
    seed_entity: Record<string, unknown> | null;
    nodes: Array<{ id: string; entity_type: string; canonical_name: string; domain: string; validation_status: string; hop?: number }>;
    edges: Array<{ id: string; source_entity_id: string; target_entity_id: string; relationship_type: string; description?: string; source_document_id?: string }>;
  }>(response, 'Falha ao atravessar o Grafo de Conhecimento');
}

export async function runGraphRagSearch(query: string, strategy = 'AUTO', domain?: string) {
  const response = await request.authenticatedFetch('/api/company-data/knowledge/graphrag/search', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ query, strategy, ...(domain ? { domain } : {}) }),
  });
  return handleResponse<{
    effective_strategy: string;
    latency_ms: number;
    total_results: number;
    results: Array<{ document_name: string; section_reference: string; excerpt: string; score: number; channels: string[] }>;
    graph_context: { matched_entities: Array<{ canonical_name: string; entity_type: string }>; relationships: Array<{ source_name?: string; relationship_type: string; target_name?: string }> };
  }>(response, 'Falha na pesquisa GraphRAG');
}

export async function fetchSupportDiagnosticsPreview() {
  const response = await request.authenticatedFetch('/api/company-data/support/diagnostics/preview', {
    method: 'GET',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
  });
  return handleResponse<Record<string, unknown>>(
    response,
    'Falha ao gerar diagnóstico de suporte sem conteúdo',
  );
}

export async function fetchSupportSessions() {
  const response = await request.authenticatedFetch('/api/company-data/support/sessions', {
    method: 'GET',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
  });
  return handleResponse<import('./types').SupportSessionsData>(
    response,
    'Falha ao consultar sessões de suporte',
  );
}

export async function createSupportSession(ttlMinutes: number, reason: string) {
  const response = await request.authenticatedFetch('/api/company-data/support/sessions', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ ttl_minutes: ttlMinutes, reason }),
  });
  return handleResponse<{
    session: import('./types').SupportSessionRecord;
    temporary_code: string;
  }>(response, 'Falha ao gerar código temporário de suporte');
}

export async function revokeSupportSession(sessionId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/support/sessions/${encodeURIComponent(sessionId)}/revoke`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: '{}',
    },
  );
  return handleResponse<{ session: import('./types').SupportSessionRecord }>(
    response,
    'Falha ao cortar sessão de suporte',
  );
}

export async function fetchHealthAlerts() {
  const response = await request.authenticatedFetch('/api/company-data/support/alerts', {
    method: 'GET',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
  });
  return handleResponse<import('./types').HealthAlertsData>(
    response,
    'Falha ao consultar alertas de saúde',
  );
}

export async function updateHealthAlertsPolicy(payload: {
  enabled?: boolean;
  disk_threshold_pct?: number;
  cert_warn_days?: number;
  update_stale_days?: number;
  rules?: Partial<import('./types').HealthAlertRuleMap>;
}) {
  const response = await request.authenticatedFetch('/api/company-data/support/alerts/policy', {
    method: 'PATCH',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<import('./types').HealthAlertsData>(
    response,
    'Falha ao guardar política de alertas de saúde',
  );
}

export async function fetchMonthlyReport(format: 'json' | 'markdown' | 'pdf', month?: string) {
  const params = new URLSearchParams({ format });
  if (month) params.set('month', month);
  const response = await request.authenticatedFetch(
    `/api/company-data/support/monthly-report?${params.toString()}`,
    {
      method: 'GET',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  if (!response.ok) {
    throw new Error(`HTTP ${response.status}: Falha ao gerar relatório mensal.`);
  }
  if (format === 'json') {
    return (await response.json()) as Record<string, unknown>;
  }
  if (format === 'markdown') {
    return await response.text();
  }
  return await response.blob();
}

export async function fetchUpdatesStatus() {
  const response = await request.authenticatedFetch('/api/company-data/updates/status', {
    method: 'GET',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
  });
  return handleResponse<import('./types').UpdatesStatusData>(
    response,
    'Falha ao consultar estado das atualizações assinadas',
  );
}

export async function updateUpdatesPolicy(payload: {
  channel?: string;
  approval_mode?: string;
  maintenance_window?: string;
  auto_updates_enabled?: boolean;
  emergency_window_contract?: boolean;
  update_server_url?: string;
  monthly_schedule?: Partial<import('./types').MonthlyUpdateSchedule>;
}) {
  const response = await request.authenticatedFetch('/api/company-data/updates/policy', {
    method: 'PATCH',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<import('./types').UpdatesStatusData>(
    response,
    'Falha ao guardar política de atualizações',
  );
}

export async function importUsbUpdatePackage(file: File) {
  const form = new FormData();
  form.append('file', file);
  const response = await request.authenticatedFetch('/api/company-data/updates/import-usb', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
    body: form,
  });
  return handleResponse<{ staged: import('./types').PendingUpdateRecord }>(
    response,
    'Falha na verificação do pacote USB',
  );
}

export async function schedulePendingUpdate(packageId: string, scheduledFor: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/updates/pending/${encodeURIComponent(packageId)}/schedule`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ scheduled_for: scheduledFor }),
    },
  );
  return handleResponse<{ pending: import('./types').PendingUpdateRecord }>(
    response,
    'Falha ao agendar atualização',
  );
}

export async function deferPendingUpdate(packageId: string, deferUntil: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/updates/pending/${encodeURIComponent(packageId)}/defer`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ defer_until: deferUntil }),
    },
  );
  return handleResponse<{ pending: import('./types').PendingUpdateRecord }>(
    response,
    'Falha ao adiar atualização',
  );
}

export async function pinUpdateVersion(packageType: 'stack' | 'models' | 'content', version: string | null) {
  const response = await request.authenticatedFetch('/api/company-data/updates/pin', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ package_type: packageType, version }),
  });
  return handleResponse<{ pinned_versions: Record<string, string> }>(
    response,
    'Falha ao atualizar fixação de versão',
  );
}

export async function checkUpdatesNow(serverUrl?: string) {
  const response = await request.authenticatedFetch('/api/company-data/updates/check-now', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(serverUrl !== undefined ? { server_url: serverUrl } : {}),
  });
  return handleResponse<{
    status: string;
    detail?: string;
    version?: string;
    staged?: import('./types').PendingUpdateRecord;
  }>(response, 'Falha ao verificar atualizações no servidor HTTPS');
}

export async function approvePendingUpdate(packageId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/updates/pending/${encodeURIComponent(packageId)}/approve`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: '{}',
    },
  );
  return handleResponse<{ status: string; current_version?: string; error?: string }>(
    response,
    'Falha ao aplicar atualização',
  );
}

export async function rollbackUpdateSnapshot(snapshotId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/updates/rollback/${encodeURIComponent(snapshotId)}`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: '{}',
    },
  );
  return handleResponse<{ status: string; snapshot_id: string }>(
    response,
    'Falha ao executar rollback para o snapshot',
  );
}

export async function acknowledgeUpdateNotice(noticeId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/updates/notices/${encodeURIComponent(noticeId)}/ack`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: '{}',
    },
  );
  return handleResponse<import('./types').UpdatesStatusData>(
    response,
    'Falha ao reconhecer aviso',
  );
}

export async function fetchKnowledgeGraph(filters?: { documentId?: string; groupId?: string }) {
  const params = new URLSearchParams();
  if (filters?.groupId) {
    params.set('group_id', filters.groupId);
  }
  if (filters?.documentId) {
    params.set('document_id', filters.documentId);
  }
  const qs = params.toString();
  const url = qs
    ? `/api/company-data/knowledge/statistics?${qs}`
    : '/api/company-data/knowledge/statistics';
  const response = await request.authenticatedFetch(url, {
    method: 'GET',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
  });
  return handleResponse<import('./types').KnowledgeGraphData>(
    response,
    'Falha ao carregar grafo de conhecimento',
  );
}

export async function runImpactAnalysis(entityId?: string, query?: string, depth = 3) {
  const response = await request.authenticatedFetch('/api/company-data/knowledge/impact/analyze', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...(entityId ? { entity_id: entityId } : {}), ...(query ? { query } : {}), depth }),
  });
  return handleResponse<{
    found: boolean;
    total_affected?: number;
    confirmed_impact: Array<{ entity_id: string; canonical_name: string; entity_type: string; hop: number }>;
    inferred_impact: Array<{ entity_id: string; canonical_name: string; entity_type: string; hop: number }>;
    disclaimer: string;
  }>(response, 'Falha na análise de impacto');
}

export async function updateKnowledgeEntityStatus(entityId: string, validationStatus: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/knowledge/entities/${encodeURIComponent(entityId)}/status`,
    {
      method: 'PATCH',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ validation_status: validationStatus }),
    },
  );
  return handleResponse(response, 'Falha ao atualizar estado da entidade');
}

export async function analyzeDocumentIntelligence(payload: { document_id?: string; text?: string; document_name?: string; review_type?: string }) {
  const response = await request.authenticatedFetch('/api/company-data/document-intelligence/analyze', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse(response, 'Falha na análise Document Intelligence');
}

export async function decideDocIntelFinding(findingId: string, decision: string, note = '') {
  const response = await request.authenticatedFetch(
    `/api/company-data/document-intelligence/findings/${encodeURIComponent(findingId)}/decision`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision, note }),
    },
  );
  return handleResponse(response, 'Falha ao registar decisão humana');
}

export async function compareDocIntelDocuments(leftId: string, rightId: string) {
  const response = await request.authenticatedFetch('/api/company-data/document-intelligence/compare', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ left_document_id: leftId, right_document_id: rightId }),
  });
  return handleResponse<{
    left: { id: string; name: string };
    right: { id: string; name: string };
    differences: Array<{ dimension: string; only_in_left: string[]; only_in_right: string[] }>;
    shared_references: string[];
    identical_text: boolean;
  }>(response, 'Falha na comparação documental');
}

export async function updateAdaptiveIngestionConfig(payload: {
  profile?: string;
  batch_size?: number;
  max_workers?: number;
  overlap_tokens?: number;
  paused?: boolean;
}) {
  const response = await request.authenticatedFetch('/api/company-data/adaptive-ingestion/config', {
    method: 'PATCH',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<{ profile: string; batch_size: number; max_workers: number; paused: boolean }>(
    response,
    'Falha ao atualizar configuração Adaptive Ingestion',
  );
}

export async function pauseAdaptiveIngestion() {
  const response = await request.authenticatedFetch('/api/company-data/adaptive-ingestion/pause', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  return handleResponse(response, 'Falha ao pausar ingestão adaptativa');
}

export async function resumeAdaptiveIngestion() {
  const response = await request.authenticatedFetch('/api/company-data/adaptive-ingestion/resume', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  return handleResponse(response, 'Falha ao retomar ingestão adaptativa');
}

export async function runAdaptiveBenchmark() {
  const response = await request.authenticatedFetch('/api/company-data/adaptive-ingestion/benchmark', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({}),
  });
  return handleResponse<import('./types').AdaptiveBenchmarkResult>(
    response,
    'Falha ao executar benchmark de ingestão adaptativa',
  );
}

export async function fetchManagedUsers(signal?: AbortSignal) {
  const response = await request.authenticatedFetch('/api/company-data/users', {
    method: 'GET',
    cache: 'no-store',
    signal,
  });
  return handleResponse<import('./types').UsersListResponse>(
    response,
    'Falha ao listar utilizadores',
  );
}

export async function createManagedUser(payload: import('./types').CreateUserPayload) {
  const response = await request.authenticatedFetch('/api/company-data/users', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<{ user: import('./types').ManagedUser }>(
    response,
    'Falha ao criar utilizador',
  );
}

export async function updateManagedUserRole(userId: string, role: 'USER' | 'ADMIN') {
  const response = await request.authenticatedFetch(
    `/api/company-data/users/${encodeURIComponent(userId)}/role`,
    {
      method: 'PATCH',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ role }),
    },
  );
  return handleResponse<{ user: import('./types').ManagedUser }>(
    response,
    'Falha ao atualizar perfil do utilizador',
  );
}

export async function deleteManagedUser(userId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/users/${encodeURIComponent(userId)}`,
    {
      method: 'DELETE',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  return handleResponse<{ ok: boolean; id: string }>(
    response,
    'Falha ao remover utilizador',
  );
}

export async function fetchUserInvites(signal?: AbortSignal) {
  const response = await request.authenticatedFetch('/api/company-data/users/invites', {
    method: 'GET',
    cache: 'no-store',
    signal,
  });
  return handleResponse<{ invites: import('./types').UserInviteRecord[] }>(
    response,
    'Falha ao carregar convites',
  );
}

export async function createUserInvite(payload: {
  name: string;
  email: string;
  role: 'USER' | 'ADMIN';
  expires_in_hours?: number;
}) {
  const response = await request.authenticatedFetch('/api/company-data/users/invites', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<{
    invite: import('./types').UserInviteRecord;
    invite_token: string;
    invite_path: string;
  }>(response, 'Falha ao criar convite');
}

export async function revokeUserInvite(inviteId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/users/invites/${encodeURIComponent(inviteId)}`,
    {
      method: 'DELETE',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  return handleResponse<{ ok: boolean; id: string }>(response, 'Falha ao revogar convite');
}

export async function regenerateMyRecoveryCodes() {
  const response = await request.authenticatedFetch(
    '/api/company-data/users/recovery-codes/regenerate',
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  return handleResponse<{ ok: boolean; recovery_codes: string[] }>(
    response,
    'Falha ao gerar códigos de recuperação',
  );
}

export async function fetchAccessGroups(signal?: AbortSignal) {
  const response = await request.authenticatedFetch('/api/company-data/groups', {
    method: 'GET',
    cache: 'no-store',
    signal,
  });
  return handleResponse<{ groups: import('./types').AccessGroupRecord[] }>(
    response,
    'Falha ao carregar grupos',
  );
}

export async function createAccessGroup(payload: { name: string; description?: string }) {
  const response = await request.authenticatedFetch('/api/company-data/groups', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return handleResponse<{ group: import('./types').AccessGroupRecord }>(
    response,
    'Falha ao criar grupo',
  );
}

export async function deleteAccessGroup(groupId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/groups/${encodeURIComponent(groupId)}`,
    {
      method: 'DELETE',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  return handleResponse<{ ok: boolean; id: string }>(response, 'Falha ao remover grupo');
}

export async function addGroupMember(groupId: string, userId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/groups/${encodeURIComponent(groupId)}/members`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ user_id: userId }),
    },
  );
  return handleResponse<{ group: import('./types').AccessGroupRecord }>(
    response,
    'Falha ao adicionar membro ao grupo',
  );
}

export async function removeGroupMember(groupId: string, userId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/groups/${encodeURIComponent(groupId)}/members/${encodeURIComponent(userId)}`,
    {
      method: 'DELETE',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  return handleResponse<{ ok: boolean }>(response, 'Falha ao remover membro do grupo');
}

export async function fetchMfaStatus(signal?: AbortSignal) {
  const response = await request.authenticatedFetch('/api/company-data/auth/mfa/status', {
    method: 'GET',
    cache: 'no-store',
    signal,
  });
  return handleResponse<import('./types').MfaStatusResponse>(
    response,
    'Falha ao consultar estado MFA',
  );
}

export async function enrollMfaTotp() {
  const response = await request.authenticatedFetch('/api/company-data/auth/mfa/enroll', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library' },
  });
  return handleResponse<{ secret: string; otpauth_uri: string; issuer: string; account: string }>(
    response,
    'Falha ao iniciar configuração TOTP',
  );
}

export async function verifyMfaTotp(code: string) {
  const response = await request.authenticatedFetch('/api/company-data/auth/mfa/verify', {
    method: 'POST',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ code }),
  });
  return handleResponse<{
    ok: boolean;
    mfa: import('./types').MfaStatusResponse;
    recovery_codes: string[];
  }>(response, 'Código TOTP inválido');
}

export async function updateMfaPolicy(usersMfaRequired: boolean) {
  const response = await request.authenticatedFetch('/api/company-data/auth/mfa/policy', {
    method: 'PATCH',
    cache: 'no-store',
    headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
    body: JSON.stringify({ admin_mfa_required: true, users_mfa_required: usersMfaRequired }),
  });
  return handleResponse<import('./types').MfaPolicyState>(
    response,
    'Falha ao atualizar política MFA',
  );
}

export async function fetchAggregatedUsageReport(days = 30, signal?: AbortSignal) {
  const response = await request.authenticatedFetch(
    `/api/company-data/control-center/usage-report?days=${encodeURIComponent(String(days))}`,
    {
      method: 'GET',
      cache: 'no-store',
      signal,
    },
  );
  return handleResponse<import('./types').UsageReportResponse>(
    response,
    'Falha ao carregar relatório agregado de utilização',
  );
}

export async function suspendManagedUser(userId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/users/${encodeURIComponent(userId)}/suspend`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library' },
    },
  );
  return handleResponse<{ ok: boolean; suspended: boolean; sessions_revoked: number }>(
    response,
    'Falha ao suspender conta e revogar sessões',
  );
}

export async function exportUserConversations(userId: string, purge = false) {
  const response = await request.authenticatedFetch(
    `/api/company-data/users/${encodeURIComponent(userId)}/conversations-export`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ purge }),
    },
  );
  return handleResponse<{
    ok: boolean;
    conversations: Array<Record<string, unknown>>;
    conversations_count: number;
    messages_count: number;
    purged: boolean;
  }>(response, 'Falha ao exportar conversas do utilizador');
}

export async function exportOffboardingZip(userId: string, conversations: Array<Record<string, unknown>> = []) {
  const response = await request.authenticatedFetch(
    `/api/company-data/offboarding/${encodeURIComponent(userId)}/export-zip`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ conversations }),
    },
  );
  if (!response.ok) throw new ControlCenterApiError(response.status, 'Falha ao exportar cofre em ZIP.');
  return response.blob();
}

export async function eraseOffboardingVault(userId: string, deletedConversationsCount: number) {
  const response = await request.authenticatedFetch(
    `/api/company-data/offboarding/${encodeURIComponent(userId)}/erase`,
    {
      method: 'POST',
      cache: 'no-store',
      headers: { 'X-TTD-Client': 'library', 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirmed: true, deleted_conversations_count: deletedConversationsCount }),
    },
  );
  return handleResponse<{
    certificate_id: string;
    deleted_documents_count: number;
    deleted_conversations_count: number;
    corporate_preserved_count: number;
    certificate_pdf_url: string;
    backup_window_note: string;
  }>(response, 'Falha ao eliminar cofre pessoal');
}

export async function downloadOffboardingCertificatePdf(certificateId: string) {
  const response = await request.authenticatedFetch(
    `/api/company-data/offboarding/certificates/${encodeURIComponent(certificateId)}/pdf`,
    { method: 'GET', cache: 'no-store' },
  );
  if (!response.ok) throw new ControlCenterApiError(response.status, 'Falha ao descarregar certificado PDF.');
  return response.blob();
}

export function formatBytes(value?: number | null): string {
  if (value == null || !Number.isFinite(value) || value < 0) return '—';
  if (value === 0) return '0 B';
  if (value < 1024) return `${value} B`;
  const kb = value / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

export function formatUptime(seconds?: number | null): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '—';
  const hrs = Math.floor(seconds / 3600);
  const mins = Math.floor((seconds % 3600) / 60);
  const secs = Math.floor(seconds % 60);
  if (hrs > 0) return `${hrs}h ${mins}m`;
  if (mins > 0) return `${mins}m ${secs}s`;
  return `${secs}s`;
}

export function formatTimestamp(value?: string | number | null): string {
  if (value == null || value === '') return '—';
  const date = typeof value === 'number' ? new Date(value * 1000) : new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('pt-PT');
}

export function statusInfo(status?: string): {
  label: string;
  dotClass: string;
  badgeClass: string;
} {
  switch (status) {
    case 'healthy':
    case 'operational':
    case 'available':
    case 'active':
    case 'ready':
    case 'completed':
    case 'pass':
    case 'implemented':
    case 'verified':
    case 'resolved':
      return {
        label:
          status === 'implemented'
            ? 'Implementado'
            : status === 'verified'
              ? 'Verificado'
              : status === 'pass'
                ? 'Passou'
                : status === 'completed'
                  ? 'Concluído'
                  : status === 'resolved'
                    ? 'Resolvido'
                    : status === 'ready'
                      ? 'Pronto'
                      : 'Operacional',
        dotClass: 'bg-green-500',
        badgeClass: 'border-green-500/30 bg-green-500/10 text-green-700 dark:text-green-300',
      };
    case 'starting':
    case 'degraded':
    case 'queued':
    case 'running':
    case 'in_progress':
    case 'partially_implemented':
    case 'partially_verified':
    case 'evidence_insufficient':
    case 'not_assessed':
    case 'ready_for_integration':
    case 'interface_ready':
    case 'worker_awaiting_binaries':
    case 'not_configured':
    case 'not_instrumented':
    case 'disabled':
    case 'disabled_by_default':
    case 'not_installed':
    case 'scaffolded':
    case 'unverified':
      return {
        label: status.replace(/_/g, ' '),
        dotClass: 'bg-amber-500',
        badgeClass: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300',
      };
    case 'error':
    case 'critical':
    case 'fail':
    case 'failed':
    case 'high':
    case 'not_implemented':
      return {
        label: status.replace(/_/g, ' '),
        dotClass: 'bg-red-500',
        badgeClass: 'border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300',
      };
    default:
      return {
        label: status ? status.replace(/_/g, ' ') : 'Indisponível',
        dotClass: 'bg-red-500',
        badgeClass: 'border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300',
      };
  }
}

const AUDIT_LABELS: Record<string, string> = {
  graphrag_executed: 'Pesquisa GraphRAG executada',
  adhoc_document_analyzed: 'Análise documental executada',
  document_analyzed: 'Auditoria documental concluída',
  document_uploaded: 'Documento carregado',
  document_deleted: 'Documento eliminado',
  document_downloaded: 'Documento transferido',
  document_draft_generated: 'Minuta documental gerada',
  document_extracted: 'Extração de conhecimento concluída',
  knowledge_extracted: 'Extração de conhecimento concluída',
  entity_status_updated: 'Estado de entidade KG atualizado',
  adaptive_document_ingested: 'Ingestão adaptativa concluída',
  adaptive_profile_updated: 'Perfil de ingestão atualizado',
  adaptive_ingestion_paused: 'Ingestão adaptativa pausada',
  adaptive_ingestion_resumed: 'Ingestão adaptativa retomada',
  adaptive_benchmark_executed: 'Benchmark de ingestão executado',
  rag_evaluation_executed: 'Avaliação RAG executada',
  rag_question_asked: 'Consulta RAG executada',
  active_chat_model_updated: 'Modelo de chat ativo atualizado',
  model_deleted: 'Modelo local removido',
  platform_config_updated: 'Perfil de hardware atualizado',
  finding_status_updated: 'Estado de achado atualizado',
  control_assessed: 'Controlo de conformidade avaliado',
  evidence_added: 'Evidência de conformidade adicionada',
  sovereignty_record_created: 'Registo de soberania criado',
  sovereignty_record_updated: 'Registo de soberania atualizado',
  ai_security_assessment_executed: 'Avaliação AI Security executada',
  tenant_access_denied: 'Acesso inter-tenant bloqueado',
  alerts_policy_updated: 'Política de alertas de saúde atualizada',
  monthly_report_generated: 'Relatório mensal local gerado',
  scan_completed: 'Verificação de segurança concluída',
  scan_queued: 'Verificação de segurança iniciada',
};

export function humanizeAuditLabel(raw: string): string {
  const clean = raw.trim();
  const key = clean.toLowerCase();
  if (AUDIT_LABELS[key]) return AUDIT_LABELS[key];
  if (key.startsWith('scan_completed:')) {
    return `Verificação concluída (${clean.slice('scan_completed:'.length)})`;
  }
  if (key.startsWith('scan_queued:')) {
    return `Verificação iniciada (${clean.slice('scan_queued:'.length)})`;
  }
  if (key.startsWith('correction_decision:')) {
    const decision = clean.slice('correction_decision:'.length);
    return `Decisão documental: ${decision}`;
  }
  if (key.startsWith('sensor_ingest:')) {
    return `Telemetria de sensor (${clean.slice('sensor_ingest:'.length)})`;
  }
  return raw;
}

export function shortActor(actor?: string | null): string {
  if (!actor) return 'sistema';
  if (/^[a-fA-F0-9]{24}$/.test(actor)) {
    return `ID …${actor.slice(-6)}`;
  }
  return actor;
}
