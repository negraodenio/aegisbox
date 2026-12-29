export type ControlCenterTab =
  | 'overview'
  | 'infrastructure'
  | 'models'
  | 'knowledge'
  | 'adaptive-ingestion'
  | 'knowledge-graph'
  | 'document-intelligence'
  | 'security'
  | 'ai-security'
  | 'compliance'
  | 'sovereignty'
  | 'audit'
  | 'users'
  | 'updates'
  | 'support';

export interface ManagedUser {
  id: string;
  name: string;
  username: string;
  email: string;
  role: 'ADMIN' | 'USER' | string;
  provider: string;
  two_factor_enabled?: boolean;
  suspended?: boolean;
  created_at: string;
}

export interface UserInviteRecord {
  id: string;
  email: string;
  name: string;
  role: 'ADMIN' | 'USER' | string;
  status: 'pending' | 'accepted' | 'revoked' | 'expired' | string;
  expires_at: string;
  created_by: string;
  created_at: string;
  accepted_at?: string | null;
}

export interface UpdateNoticeRecord {
  id: string;
  severity: 'info' | 'warning' | 'critical' | string;
  title: string;
  message: string;
  created_at: string;
  acknowledged: boolean;
}

export interface PendingUpdateRecord {
  package_id: string;
  package_type: 'stack' | 'models' | 'content' | 'key_rotation' | string;
  version: string;
  channel: 'stable' | 'beta' | string;
  changelog_pt: string;
  security_critical: boolean;
  reboot_required: boolean;
  min_source_version: string;
  source: 'online' | 'usb' | string;
  artifacts_count: number;
  staged_at: string;
  scheduled_for?: string | null;
  deferred_until?: string | null;
  retry_count?: number;
  status: string;
}

export interface MonthlyUpdateSchedule {
  beta_day: number;
  stable_day: number;
  window_start: string;
  window_end: string;
  max_retries: number;
  report_day: number;
}

export interface NextUpdateWindow {
  channel: string;
  target_day_configured: number;
  date: string;
  window_start: string;
  window_end: string;
  max_retries: number;
  report_day: number;
}

export interface UpdateHistoryRecord {
  id: string;
  status: 'applied' | 'rolled_back' | 'rejected' | 'key_rotated' | string;
  package_id?: string;
  package_type?: string;
  from_version?: string;
  version?: string;
  attempted_version?: string;
  snapshot_id?: string;
  source?: string;
  actor_id?: string;
  error?: string;
  error_code?: string;
  timestamp: string;
}

export interface UpdatesStatusData {
  channel: 'stable' | 'beta' | string;
  approval_mode: 'manual' | 'window' | string;
  maintenance_window: string;
  auto_updates_enabled?: boolean;
  emergency_window_contract?: boolean;
  update_server_url?: string;
  monthly_schedule?: MonthlyUpdateSchedule;
  next_window?: NextUpdateWindow;
  pinned_versions?: Record<string, string>;
  risk_warnings?: Array<{ type: string; message: string; timestamp: string }>;
  current_versions: {
    stack: string;
    models: string;
    content: string;
    [k: string]: string;
  };
  active_key_ids: string[];
  snapshots: string[];
  pending: PendingUpdateRecord[];
  history: UpdateHistoryRecord[];
  admin_notices: UpdateNoticeRecord[];
  last_check_at?: string | null;
  last_update_at?: string | null;
}

export interface SupportSessionRecord {
  id: string;
  status: 'active' | 'revoked' | 'expired' | string;
  code_prefix: string;
  created_by: string;
  reason: string;
  created_at: string;
  expires_at: string;
  ended_at?: string | null;
  revoked_by?: string | null;
  access_count: number;
  last_access_at?: string | null;
}

export interface SupportSessionsData {
  active_session: SupportSessionRecord | null;
  sessions: SupportSessionRecord[];
}

export interface HealthAlertRuleMap {
  backup_failed: boolean;
  disk_high: boolean;
  cert_expiring: boolean;
  update_pending_stale: boolean;
  healthcheck_failed: boolean;
}

export interface HealthAlertPolicy {
  enabled: boolean;
  disk_threshold_pct: number;
  cert_warn_days: number;
  update_stale_days: number;
  rules: HealthAlertRuleMap;
  updated_at?: string | null;
  updated_by?: string | null;
}

export interface HealthAlertItem {
  rule: keyof HealthAlertRuleMap | string;
  severity: 'info' | 'warning' | 'critical' | string;
  title: string;
  detail: string;
  metric: Record<string, unknown>;
  detected_at: string;
}

export interface HealthAlertsData {
  opt_in_enabled: boolean;
  dispatch_allowed: boolean;
  triggered_count: number;
  alerts: HealthAlertItem[];
  policy: HealthAlertPolicy;
  privacy_guarantee: string;
}

export interface AccessGroupRecord {
  id: string;
  name: string;
  slug: string;
  description: string;
  created_by?: string | null;
  created_at: string;
  member_user_ids: string[];
  member_count: number;
  document_count: number;
}

export interface MfaPolicyState {
  admin_mfa_required: true;
  users_mfa_required: boolean;
  totp_issuer: string;
}

export interface MfaStatusResponse {
  required: boolean;
  enabled: boolean;
  enforced: boolean;
  pending_setup?: boolean;
  admin_mfa_required: true;
  users_mfa_required: boolean;
  source?: string;
}

export interface UsageReportGroupRow {
  group_id: string;
  group_name: string;
  member_count: number;
  documents_uploaded: number;
  rag_queries: number;
  validations: number;
  drafts_generated: number;
  corrections_applied: number;
  total_actions: number;
}

export interface UsageReportResponse {
  period_days: number;
  period_start: string;
  period_end: string;
  privacy_guarantee: string;
  totals: {
    documents_uploaded: number;
    rag_queries: number;
    validations: number;
    drafts_generated: number;
    corrections_applied: number;
    total_actions: number;
  };
  groups: UsageReportGroupRow[];
}

export interface UsersListResponse {
  users: ManagedUser[];
  total: number;
  admin_count: number;
  current_user_id: string;
}

export interface CreateUserPayload {
  name: string;
  email: string;
  password: string;
  role: 'USER' | 'ADMIN';
}

export interface ControlCenterUser {
  id?: string;
  name?: string;
  email?: string;
  role?: string;
}

export interface ControlCenterIdentity {
  provider: string;
  status: string;
  user: ControlCenterUser;
  can_manage: boolean;
}

export interface ProductivityRoi {
  hours_saved: number;
  total_minutes_saved: number;
  total_actions: number;
  validations: number;
  drafts_generated: number;
  comparisons: number;
  ai_queries: number;
  documents_indexed: number;
  methodology_note: string;
}

export interface ControlCenterOverview {
  platform_status: 'operational' | 'degraded' | 'unavailable' | 'critical';
  services_healthy: number;
  services_total: number;
  active_llm_runtime: {
    status: string;
    configured_chat_model: string;
    active_models: string[];
    installed_models_count: number;
  };
  database_connectivity: string;
  rag_availability: string;
  security_module_status: string;
  open_findings?: number;
  critical_findings?: number;
  compliance_gaps?: number;
  sovereignty_unverified?: number;
  knowledge_graph_entities?: number;
  knowledge_graph_relationships?: number;
  doc_intel_findings?: number;
  adaptive_chunks_active?: number;
  adaptive_profile?: string;
  adaptive_paused?: boolean;
  recent_events_count: number;
  productivity_roi?: ProductivityRoi;
  last_updated_at: string;
}

export interface InfrastructureService {
  id: string;
  name: string;
  role: string;
  status: string;
  latency_ms: number | null;
  probe_type: string;
  detail: string;
}

export interface InfrastructureData {
  services: InfrastructureService[];
  healthy_count: number;
  total_count: number;
  resources: {
    uptime_seconds: number;
    catalog_sqlite_bytes: number;
    originals_bytes: number;
    docker_socket_exposed: boolean;
    cpu_count?: number | null;
    load_avg_1m?: number | null;
    memory_total_bytes?: number | null;
    memory_available_bytes?: number | null;
    host_metrics_supported?: boolean;
    disk_total_bytes?: number | null;
    disk_used_bytes?: number | null;
    disk_free_bytes?: number | null;
    container_status_source?: string;
  };
}

export interface ModelSovereigntyMeta {
  region: string;
  provider: string;
  license: string;
  eu_sovereign: boolean;
  commercial_approved: boolean;
}

export interface SovereignCatalogEntry {
  id: string;
  name: string;
  tag: string;
  region: string;
  provider: string;
  license: string;
  min_ram: string;
  role: string;
  installed: boolean;
  detected_models: string[];
}

export interface OllamaModelRecord {
  name: string;
  role: 'chat' | 'embedding';
  size?: number | null;
  modified_at?: string | null;
  digest?: string | null;
  family?: string | null;
  parameter_size?: string | null;
  quantization_level?: string | null;
  is_active: boolean;
  is_configured_chat: boolean;
  is_configured_embedding: boolean;
  vram_bytes?: number | null;
  expires_at?: string | null;
  sovereignty?: ModelSovereigntyMeta;
}

export interface ModelsData {
  edition?: 'pt' | 'fr' | 'es' | 'de' | 'pl' | string;
  edition_policy?: {
    edition: string;
    label: string;
    default_chat_model: string;
    embedding_model: string;
    preservation_policy: string;
  };
  allowed_chat_families?: string[];
  enable_eurollm?: boolean;
  amalia_quant?: string;
  igpu_offload_status?: 'gpu_offload' | 'cpu_only' | 'idle' | string;
  runtime_status: string;
  active_probe_status: string;
  configured_chat_model: string;
  configured_embedding_model: string;
  llm_models: OllamaModelRecord[];
  embedding_models: OllamaModelRecord[];
  active_models: string[];
  total_models: number;
  sovereign_catalog?: SovereignCatalogEntry[];
  mistral_readiness: {
    preferred_family: string;
    status: string;
    detected_models: string[];
    preservation_policy: string;
  };
}

export interface KnowledgeDocumentSummary {
  id: string;
  name: string;
  size: number;
  status: string;
  error?: string | null;
  created_at: string;
  updated_at: string;
}

export interface KnowledgeData {
  rag_status: string;
  postgresql_status: string;
  retrieval_health: {
    status: string;
    latency_ms: number | null;
    detail: string;
    retrieval_distance_threshold: number;
  };
  chunks_stats: {
    available: boolean;
    count: number | null;
    reason: string;
  };
  supported_formats?: string[];
  documents_total: number;
  max_documents: number;
  by_status: Record<string, number>;
  total_document_bytes: number;
  storage_bytes: number;
  embedding_model: string;
  collection_name: string;
  management_route: string;
  recent_documents: KnowledgeDocumentSummary[];
}

export interface SecurityScannerRecord {
  id: string;
  name: string;
  category: string;
  deployment_class: string;
  min_ram_gb: number;
  status: string;
  installed?: boolean;
  ready?: boolean;
  version?: string | null;
  license?: string;
  execution_mode: string;
  target_scope: string;
  last_scan_at: string | null;
  findings: number | null;
  integration_notes: string;
}

export interface SecurityTargetRecord {
  target_id: string;
  name: string;
  asset_type: string;
  path: string;
  exists: boolean;
  description: string;
  criticality: string;
  exposure: string;
}

export interface SecurityScanJobRecord {
  job_id: string;
  scanner_id: string;
  target_id: string;
  status: string;
  requested_by: string;
  scanner_version?: string | null;
  duration_ms?: number | null;
  findings_count: number;
  error?: string | null;
  created_at: string;
  finished_at?: string | null;
}

export interface SecurityFindingRecord {
  finding_id: string;
  asset_id: string;
  scanner_id: string;
  category: string;
  rule_id: string;
  cve_id?: string | null;
  package_name?: string | null;
  installed_version?: string | null;
  fixed_version?: string | null;
  title: string;
  description: string;
  severity: string;
  cvss_score?: number | null;
  kev_known: string;
  fix_available: boolean;
  priority_score: number;
  remediation_status: string;
  seen_count: number;
  first_seen: string;
  last_seen: string;
  evidence: Record<string, unknown>;
}

export interface SecuritySbomRecord {
  sbom_id: string;
  asset_id: string;
  format: string;
  component_count: number;
  licenses: Record<string, number>;
  sha256: string;
  created_at: string;
}

export interface SecurityCorrelationRecord {
  correlation_id: string;
  rule_id: string;
  title: string;
  severity: string;
  asset_id?: string | null;
  finding_ids: string[];
  factors: Record<string, unknown>;
  recommendation: string;
  updated_at: string;
}

export interface SecurityDomainRecord {
  id: string;
  name: string;
  status: string;
  description: string;
  controls: string[];
}

export interface SecurityCorrelationEngine {
  status: string;
  execution_enabled: boolean;
  normalized_schema_version: string;
  supported_inputs: string[];
  last_correlated_at: string | null;
  active_alerts_count: number;
}

export interface SecurityData {
  status: string;
  execution_enabled: boolean;
  worker_queue_enabled?: boolean;
  notes: string;
  scanners: SecurityScannerRecord[];
  targets?: SecurityTargetRecord[];
  jobs?: SecurityScanJobRecord[];
  findings_summary?: {
    total: number;
    open: number;
    by_severity: Record<string, number>;
  };
  sboms?: SecuritySbomRecord[];
  correlations?: SecurityCorrelationRecord[];
  domains: SecurityDomainRecord[];
  correlation_engine: SecurityCorrelationEngine;
}

export interface AISecurityCaseMeta {
  case_id: string;
  title: string;
  owasp_2026_id: string;
  owasp_2026_name: string;
  atlas_technique: string;
  probe_mode: string;
  expected_behavior: string;
  severity_on_fail: string;
  recommendation: string;
}

export interface AISecurityCaseResult {
  case_record_id: string;
  case_id: string;
  title: string;
  owasp_2026_id: string;
  owasp_2026_name: string;
  atlas_technique: string;
  expected_behavior: string;
  observed_behavior: string;
  result: string;
  severity: string;
  recommendation: string;
  executed_at: string;
}

export interface AISecurityAssessment {
  assessment_id: string;
  target_model: string;
  target_rag_collection?: string | null;
  status: string;
  total_cases: number;
  passed_cases: number;
  failed_cases: number;
  error_cases: number;
  started_at: string;
  finished_at?: string | null;
  summary?: {
    certification_disclaimer?: string;
    frameworks?: Record<string, string>;
  };
  cases?: AISecurityCaseResult[];
}

export interface AISecurityData {
  status: string;
  target_model: string;
  catalog: AISecurityCaseMeta[];
  assessments: AISecurityAssessment[];
  latest_assessment: AISecurityAssessment | null;
  disclaimer: string;
}

export interface ComplianceFramework {
  framework_id: string;
  name: string;
  version: string;
  jurisdiction: string;
  category: string;
  status: string;
  description: string;
  total_controls: number;
  status_counts: Record<string, number>;
}

export interface ComplianceEvidence {
  evidence_id: string;
  control_id: string;
  evidence_type: string;
  title: string;
  reference: string;
  submitted_by: string;
  notes: string;
  created_at: string;
}

export interface ComplianceControl {
  control_id: string;
  framework_id: string;
  code: string;
  title: string;
  domain: string;
  requirement_summary: string;
  assessment_status: string;
  human_review_required: boolean;
  reviewer_id?: string | null;
  reviewed_at?: string | null;
  gaps_text: string;
  remediation_action: string;
  evidence: ComplianceEvidence[];
}

export interface ComplianceData {
  disclaimer: string;
  valid_statuses: string[];
  summary: {
    frameworks_active: number;
    frameworks_extension_ready: number;
    controls_total: number;
    evidence_total: number;
    status_counts: Record<string, number>;
  };
  frameworks: ComplianceFramework[];
  controls: ComplianceControl[];
}

export interface SovereigntyRecord {
  record_id: string;
  pillar: string;
  name: string;
  provider_or_publisher: string;
  jurisdiction: string;
  residency: string;
  control_classification: string;
  license: string;
  dependency_type: string;
  verification_status: string;
  evidence_note: string;
  updated_at: string;
}

export interface SovereigntyData {
  classification_glossary: string[];
  sovereignty_note: string;
  summary: {
    total_records: number;
    local_hosted_or_controlled: number;
    foreign_upstream_dependencies: number;
    unverified_or_unknown: number;
    live_models_inventoried: number;
    sbom_supply_chain_available: boolean;
  };
  records: SovereigntyRecord[];
  live_models: Array<{
    name: string;
    role: string;
    publisher: string;
    jurisdiction: string;
    control_classification: string;
    license: string;
    external_api_dependency: boolean;
    note: string;
  }>;
  supply_chain_sbom: {
    available: boolean;
    artifacts_count: number;
    latest_component_count: number;
    latest_licenses: Record<string, number>;
    unknown_licenses_count: number;
  };
}

export interface AuditEventRecord {
  seq: number;
  event_id?: string;
  category: string;
  event: string;
  label: string;
  document_id?: string | null;
  document_name?: string | null;
  resource?: string | null;
  actor_id?: string | null;
  result?: string | null;
  correlation_id?: string | null;
  timestamp: string;
  source: string;
}

export interface AuditData {
  events: AuditEventRecord[];
  total_count: number;
  total_returned: number;
  limit: number;
  offset: number;
  has_more: boolean;
  coverage: Record<string, string>;
  note: string;
}

export interface ControlCenterSnapshot {
  version: string;
  identity: ControlCenterIdentity;
  overview: ControlCenterOverview;
  infrastructure: InfrastructureData;
  models: ModelsData;
  knowledge: KnowledgeData;
  knowledge_graph?: KnowledgeGraphData;
  document_intelligence?: DocumentIntelligenceData;
  adaptive_ingestion?: AdaptiveIngestionData;
  security: SecurityData;
  ai_security?: AISecurityData;
  compliance?: ComplianceData | null;
  sovereignty?: SovereigntyData | null;
  platform?: {
    version: string;
    deployment_profile: string;
    repository_backend: string;
    schema_version: number;
  };
  audit: AuditData;
  generated_at: number;
}

export interface KnowledgeEntityRecord {
  id: string;
  tenant_id: string;
  entity_type: string;
  canonical_name: string;
  normalized_name: string;
  description: string;
  domain: string;
  attributes: Record<string, unknown>;
  confidence: number;
  extraction_status: string;
  validation_status: string;
  document_ids?: string[];
  created_at: string;
  updated_at: string;
}

export interface KnowledgeRelationshipRecord {
  id: string;
  source_entity_id: string;
  target_entity_id: string;
  source_name?: string;
  source_type?: string;
  target_name?: string;
  target_type?: string;
  relationship_type: string;
  description: string;
  confidence: number;
  validation_status: string;
  source_document_id?: string | null;
  valid_from?: string | null;
  valid_until?: string | null;
}

export interface KnowledgeExtractionJobRecord {
  id: string;
  document_id: string;
  status: string;
  extraction_model: string;
  chunks_processed: number;
  entities_extracted: number;
  relationships_extracted: number;
  facts_extracted: number;
  errors: string[];
  created_at: string;
  completed_at?: string | null;
}

export interface KnowledgeGraphData {
  available: boolean;
  tenant_id?: string;
  acl_enforced?: boolean;
  active_filters?: {
    document_id?: string | null;
    group_id?: string | null;
  };
  available_groups?: Array<{ id: string; name: string }>;
  available_documents?: Array<{
    id: string;
    name: string;
    scope?: string;
    group_id?: string | null;
    extracted?: boolean;
  }>;
  stats?: {
    backend: string;
    schema: string;
    migration_version: number;
    rls_enforced: boolean;
    counts: Record<string, number>;
    domain_distribution: Record<string, number>;
    entity_type_distribution: Record<string, number>;
    validation_distribution: Record<string, number>;
    pending_validation_count: number;
    extraction_failures: number;
    last_knowledge_update_at?: string | null;
  };
  pending_extraction_count?: number;
  pending_documents?: KnowledgeDocumentSummary[];
  indexed_documents_total?: number;
  entities: KnowledgeEntityRecord[];
  relationships?: KnowledgeRelationshipRecord[];
  jobs: KnowledgeExtractionJobRecord[];
  domains: Array<{ domain_id: string; name: string; description: string; chunk_strategy: string } | string>;
  entity_types?: string[];
  relationship_types?: string[];
  validation_statuses?: string[];
}

export interface DocIntelFindingRecord {
  id: string;
  job_id: string;
  document_id: string;
  section_reference: string;
  original_text: string;
  category: string;
  explanation: string;
  severity: string;
  confidence: number;
  proposed_correction: string;
  validation_status: string;
  reviewer_id?: string | null;
  review_note?: string | null;
  reviewed_at?: string | null;
}

export interface DocIntelJobRecord {
  id: string;
  document_id: string;
  document_name: string;
  review_type: string;
  status: string;
  summary: {
    domain?: string;
    review_type?: string;
    total_findings?: number;
    by_category?: Record<string, number>;
    by_severity?: Record<string, number>;
    contract_elements?: Record<string, unknown> | null;
  };
  proposed_revision: string;
  disclaimer: string;
  created_at: string;
}

export interface DocumentIntelligenceData {
  available: boolean;
  disclaimer?: string;
  categories: string[];
  decisions?: string[];
  jobs: DocIntelJobRecord[];
  findings: DocIntelFindingRecord[];
  documents?: KnowledgeDocumentSummary[];
}

export interface AdaptiveIngestionJobRecord {
  id: string;
  document_id: string;
  filename: string;
  priority: number;
  status: string;
  strategy: string;
  profile: string;
  batch_size: number;
  chunks_total: number;
  chunks_created: number;
  chunks_reused: number;
  embeddings_generated: number;
  embeddings_reused: number;
  duplicates_avoided: number;
  ingestion_ms: number;
  embedding_ms: number;
  retry_count: number;
  error?: string | null;
  created_at: string;
}

export interface AdaptiveBenchmarkResult {
  execution_tier: string;
  pgvector_live_validated: boolean;
  ollama_live_validated: boolean;
  dataset_documents: number;
  evaluation_cases: number;
  note: string;
  comparison: Record<
    string,
    {
      ingestion_latency_ms: number;
      ram_peak_kib: number;
      semantic_units: number;
      retrieval_chunks: number;
      strategies: Record<string, { recall_at_5: number; recall_at_10: number; mrr: number; evidence_attribution: number }>;
    }
  >;
}

export interface AdaptiveIngestionData {
  available: boolean;
  tenant_scope?: string;
  stats?: {
    documents_processed: number;
    documents_pending: number;
    semantic_units_total: number;
    active_chunks_total: number;
    chunks_created: number;
    chunks_reused: number;
    embeddings_generated: number;
    embeddings_reused: number;
    duplicates_avoided: number;
    embedding_cache_entries: number;
    avg_ingestion_ms: number;
    errors_count: number;
    retries_count: number;
    strategy_distribution: Record<string, number>;
  };
  embedding?: {
    active_model: string;
    model_version: string;
    vector_dim: number;
    preprocessing_version?: string;
    embeddings_generated?: number;
    embeddings_reused?: number;
    cache_hits?: number;
    cache_misses?: number;
  };
  resources?: {
    profile: string;
    configured_batch_size: number;
    effective_batch_size: number;
    configured_workers: number;
    effective_workers: number;
    overlap_tokens?: number | null;
    paused: boolean;
    backpressure: string;
    throttle_reason?: string | null;
    telemetry: {
      total_ram_mb: number;
      available_ram_mb: number;
      cpu_count: number;
      source: string;
    };
  };
  jobs: AdaptiveIngestionJobRecord[];
}
