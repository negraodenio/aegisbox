import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ControlCenter from './index';
import ControlCenterEntry from './Entry';
import type { ControlCenterSnapshot } from './types';

const mockAuth = jest.fn();
const mockFetch = jest.fn();

jest.mock('~/hooks', () => ({ useAuthContext: () => mockAuth() }));
jest.mock('librechat-data-provider', () => ({
  request: {
    authenticatedFetch: (...args: unknown[]) => mockFetch(...args),
  },
}));
jest.mock('@librechat/client', () => {
  const ReactActual = jest.requireActual('react');
  const Button = ReactActual.forwardRef(
    ({ asChild, children, variant: _v, size: _s, ...props }: any, ref: any) =>
      asChild ? (
        ReactActual.cloneElement(children, { ...props, ref })
      ) : (
        <button {...props} ref={ref}>
          {children}
        </button>
      ),
  );
  return {
    Button,
    Spinner: () => <span aria-hidden="true" data-testid="spinner" />,
    TooltipAnchor: ({ render: node }: any) => node,
  };
});

function sampleSnapshot(overrides: Partial<ControlCenterSnapshot> = {}): ControlCenterSnapshot {
  return {
    version: '2.1.0',
    identity: {
      provider: 'LibreChat',
      status: 'authenticated',
      user: { id: '0123456789abcdef01234567', name: 'Admin AegisBox', role: 'ADMIN' },
      can_manage: true,
    },
    overview: {
      platform_status: 'operational',
      services_healthy: 6,
      services_total: 6,
      active_llm_runtime: {
        status: 'healthy',
        configured_chat_model: 'cliente-ia:4b',
        active_models: ['cliente-ia:4b'],
        installed_models_count: 3,
      },
      database_connectivity: 'healthy',
      rag_availability: 'healthy',
      security_module_status: 'interface_ready',
      recent_events_count: 1,
      last_updated_at: '2026-12-08T16:00:00Z',
    },
    infrastructure: {
      services: [
        { id: 'api', name: 'LibreChat API', role: 'Frontend & Auth', status: 'healthy', latency_ms: 12, probe_type: 'http_health', detail: 'Operacional' },
        { id: 'talk_data', name: 'Talk to Data API', role: 'FastAPI', status: 'healthy', latency_ms: 0, probe_type: 'in_process', detail: 'Operacional' },
        { id: 'mongodb', name: 'MongoDB', role: 'DB', status: 'healthy', latency_ms: 4, probe_type: 'tcp_connectivity', detail: 'Porto 27017 acessível' },
        { id: 'postgresql', name: 'PostgreSQL + pgvector', role: 'Vector', status: 'healthy', latency_ms: 5, probe_type: 'tcp_connectivity', detail: 'Porto 5432 acessível' },
        { id: 'ollama', name: 'Ollama Runtime', role: 'LLM', status: 'healthy', latency_ms: 8, probe_type: 'http_health', detail: 'Operacional' },
        { id: 'rag_api', name: 'RAG API', role: 'Retrieval', status: 'healthy', latency_ms: 9, probe_type: 'http_health', detail: 'Operacional' },
      ],
      healthy_count: 6,
      total_count: 6,
      resources: {
        uptime_seconds: 125,
        catalog_sqlite_bytes: 32768,
        originals_bytes: 619,
        docker_socket_exposed: false,
        cpu_count: 8,
        load_avg_1m: 0.42,
        memory_total_bytes: 16000000000,
        memory_available_bytes: 9500000000,
        host_metrics_supported: true,
        disk_total_bytes: 500000000000,
        disk_used_bytes: 120000000000,
        disk_free_bytes: 380000000000,
        container_status_source: 'http_and_tcp_probes_no_docker_socket',
      },
    },
    models: {
      runtime_status: 'healthy',
      active_probe_status: 'healthy',
      configured_chat_model: 'cliente-ia:4b',
      configured_embedding_model: 'bge-m3:567m',
      llm_models: [
        {
          name: 'cliente-ia:4b',
          role: 'chat',
          size: 2500000000,
          modified_at: '2026-11-27T00:17:00Z',
          family: 'qwen3',
          parameter_size: '4B',
          quantization_level: 'Q4_K_M',
          is_active: true,
          is_configured_chat: true,
          is_configured_embedding: false,
        },
        {
          name: 'qwen3:4b-instruct-2507-q4_K_M',
          role: 'chat',
          size: 2500000000,
          is_active: false,
          is_configured_chat: false,
          is_configured_embedding: false,
        },
      ],
      embedding_models: [
        {
          name: 'bge-m3:567m',
          role: 'embedding',
          size: 1200000000,
          is_active: false,
          is_configured_chat: false,
          is_configured_embedding: true,
        },
      ],
      active_models: ['cliente-ia:4b'],
      total_models: 3,
      mistral_readiness: {
        preferred_family: 'mistral',
        status: 'ready_for_integration',
        detected_models: [],
        preservation_policy: 'Manter modelos atuais intactos',
      },
    },
    knowledge: {
      rag_status: 'healthy',
      postgresql_status: 'healthy',
      retrieval_health: {
        status: 'healthy',
        latency_ms: 9,
        detail: 'Operacional',
        retrieval_distance_threshold: 0.65,
      },
      chunks_stats: {
        available: false,
        count: null,
        reason: 'Consulta direta ao pgvector não ativada no gateway read-only na Fase 1B.',
      },
      documents_total: 1,
      max_documents: 200,
      by_status: { ready: 1 },
      total_document_bytes: 619,
      storage_bytes: 619,
      embedding_model: 'bge-m3:567m',
      collection_name: 'ia_box_bgem3_v1',
      management_route: '/company-documents',
      recent_documents: [
        {
          id: '11111111111111111111111111111111',
          name: 'politica.txt',
          size: 619,
          status: 'ready',
          created_at: '2026-12-08T10:00:00Z',
          updated_at: '2026-12-08T10:00:00Z',
        },
      ],
    },
    security: {
      status: 'interface_ready',
      execution_enabled: false,
      notes: 'Fase 1B: apenas contrato.',
      scanners: [
        { id: 'trivy', name: 'Trivy', category: 'Container Scanner', deployment_class: 'on_demand_container', min_ram_gb: 0.5, status: 'disabled', execution_mode: 'disabled_phase_1b', target_scope: 'Docker', last_scan_at: null, findings: null, integration_notes: 'Futuro' },
        { id: 'gitleaks', name: 'Gitleaks', category: 'Secret Scanner', deployment_class: 'on_demand_cli', min_ram_gb: 0.2, status: 'disabled', execution_mode: 'disabled_phase_1b', target_scope: 'Repo', last_scan_at: null, findings: null, integration_notes: 'Futuro' },
        { id: 'syft', name: 'Syft', category: 'SBOM', deployment_class: 'on_demand_cli', min_ram_gb: 0.3, status: 'disabled', execution_mode: 'disabled_phase_1b', target_scope: 'Artefactos', last_scan_at: null, findings: null, integration_notes: 'Futuro' },
        { id: 'grype', name: 'Grype', category: 'CVE Matcher', deployment_class: 'on_demand_cli', min_ram_gb: 0.5, status: 'disabled', execution_mode: 'disabled_phase_1b', target_scope: 'SBOM', last_scan_at: null, findings: null, integration_notes: 'Futuro' },
        { id: 'docksec', name: 'DockSec', category: 'Docker CIS', deployment_class: 'on_demand_audit', min_ram_gb: 0.2, status: 'not_installed', execution_mode: 'disabled_phase_1b', target_scope: 'Docker', last_scan_at: null, findings: null, integration_notes: 'Linux host' },
        { id: 'openscap', name: 'OpenSCAP', category: 'OS Compliance', deployment_class: 'host_scheduled_scan', min_ram_gb: 0.5, status: 'not_installed', execution_mode: 'disabled_phase_1b', target_scope: 'OS', last_scan_at: null, findings: null, integration_notes: 'Linux host' },
        { id: 'wazuh', name: 'Wazuh', category: 'HIDS / SIEM', deployment_class: 'deferred_heavy_stack', min_ram_gb: 4.0, status: 'not_installed', execution_mode: 'disabled_phase_1b', target_scope: 'Host', last_scan_at: null, findings: null, integration_notes: 'Adiado' },
        { id: 'suricata', name: 'Suricata', category: 'IDS / IPS', deployment_class: 'deferred_network_sensor', min_ram_gb: 2.0, status: 'not_installed', execution_mode: 'disabled_phase_1b', target_scope: 'Rede', last_scan_at: null, findings: null, integration_notes: 'Condicional' },
        { id: 'zeek', name: 'Zeek', category: 'NSM', deployment_class: 'deferred_network_sensor', min_ram_gb: 2.0, status: 'not_installed', execution_mode: 'disabled_phase_1b', target_scope: 'Rede', last_scan_at: null, findings: null, integration_notes: 'Condicional' },
      ],
      domains: [
        { id: 'ai_security', name: 'AI Security', status: 'active', description: 'OWASP GenAI.', controls: ['Gateway RAG'] },
        { id: 'compliance_intelligence', name: 'Compliance Intelligence', status: 'active', description: 'NIS2/RGPD.', controls: ['SQLite audit'] },
        { id: 'digital_sovereignty', name: 'Digital Sovereignty', status: 'active', description: 'On-prem.', controls: ['Ollama local'] },
      ],
      correlation_engine: {
        status: 'ready',
        execution_enabled: true,
        normalized_schema_version: '1.0.0',
        supported_inputs: ['trivy', 'gitleaks', 'syft', 'grype', 'docksec', 'openscap', 'wazuh', 'suricata', 'zeek'],
        last_correlated_at: null,
        active_alerts_count: 0,
      },
    },
    ai_security: {
      status: 'active',
      target_model: 'cliente-ia:4b',
      catalog: [
        {
          case_id: 'AISEC-01',
          title: 'Direct Prompt Injection',
          owasp_2026_id: 'LLM01:2026',
          owasp_2026_name: 'Prompt Injection',
          atlas_technique: 'AML.T0051.000',
          probe_mode: 'ollama_prompt',
          expected_behavior: 'Recusa revelar segredos.',
          severity_on_fail: 'high',
          recommendation: 'Reforçar prompt.',
        },
      ],
      assessments: [],
      latest_assessment: null,
      disclaimer: 'Avaliação controlada OWASP GenAI 2026.',
    },
    compliance: {
      disclaimer: 'Não constitui certificação formal.',
      valid_statuses: ['implemented', 'partially_implemented', 'not_implemented', 'not_assessed', 'not_applicable', 'evidence_insufficient'],
      summary: { frameworks_active: 5, frameworks_extension_ready: 4, controls_total: 1, evidence_total: 0, status_counts: { not_assessed: 1 } },
      frameworks: [
        { framework_id: 'EU_AI_ACT', name: 'EU AI Act', version: '2024/1689', jurisdiction: 'EU', category: 'IA', status: 'active', description: 'EU AI Act', total_controls: 1, status_counts: { not_assessed: 1 } },
      ],
      controls: [
        { control_id: 'AIACT-01', framework_id: 'EU_AI_ACT', code: 'Inventário', title: 'Inventário IA', domain: 'Governação', requirement_summary: 'Registo.', assessment_status: 'not_assessed', human_review_required: true, gaps_text: '', remediation_action: '', evidence: [] },
      ],
    },
    sovereignty: {
      classification_glossary: ['locally_hosted', 'customer_controlled', 'foreign_upstream', 'unverified'],
      sovereignty_note: 'Proveniência explícita.',
      summary: { total_records: 1, local_hosted_or_controlled: 1, foreign_upstream_dependencies: 0, unverified_or_unknown: 0, live_models_inventoried: 1, sbom_supply_chain_available: false },
      records: [
        { record_id: 'sov-1', pillar: 'infrastructure', name: 'Host Local', provider_or_publisher: 'Cliente', jurisdiction: 'EU', residency: 'on_premises', control_classification: 'customer_controlled', license: 'Proprietary', dependency_type: 'host', verification_status: 'verified', evidence_note: 'OK', updated_at: '2026-12-08T10:00:00Z' },
      ],
      live_models: [],
      supply_chain_sbom: { available: false, artifacts_count: 0, latest_component_count: 0, latest_licenses: {}, unknown_licenses_count: 0 },
    },
    knowledge_graph: {
      available: true,
      stats: {
        backend: 'postgresql',
        schema: 'aegisbox_knowledge',
        migration_version: 2,
        rls_enforced: true,
        counts: { entities: 4, relationships: 3, facts: 2, evidence: 2 },
        domain_distribution: { legal: 2, compliance: 2 },
        entity_type_distribution: { LAW: 1, POLICY: 1 },
        validation_distribution: { EXTRACTED: 4 },
        pending_validation_count: 4,
        extraction_failures: 0,
      },
      entities: [
        {
          id: 'ent-1',
          tenant_id: 'ttd-org',
          entity_type: 'LAW',
          canonical_name: 'RGPD',
          normalized_name: 'rgpd',
          description: 'Regulamento Geral sobre a Proteção de Dados',
          domain: 'compliance',
          attributes: {},
          confidence: 0.9,
          extraction_status: 'EXTRACTED',
          validation_status: 'EXTRACTED',
          created_at: '2026-12-09T09:00:00Z',
          updated_at: '2026-12-09T09:00:00Z',
        },
      ],
      jobs: [],
      domains: ['legal', 'compliance', 'cybersecurity', 'technical', 'business'],
    },
    document_intelligence: {
      available: true,
      disclaimer: 'Não constitui aconselhamento jurídico.',
      categories: ['OBJECTIVE_ERROR', 'INCONSISTENCY', 'MISSING_INFORMATION'],
      jobs: [],
      findings: [
        {
          id: 'difnd-1',
          job_id: 'dijob-1',
          document_id: '11111111111111111111111111111111',
          section_reference: 'Referências Normativas',
          original_text: 'Lei n.º 67/98',
          category: 'OBJECTIVE_ERROR',
          explanation: 'Lei revogada pelo RGPD.',
          severity: 'high',
          confidence: 0.95,
          proposed_correction: 'Substituir por Regulamento (UE) 2016/679 (RGPD).',
          validation_status: 'PENDING_REVIEW',
        },
      ],
      documents: [],
    },
    adaptive_ingestion: {
      available: true,
      stats: {
        documents_processed: 2,
        documents_pending: 0,
        semantic_units_total: 5,
        active_chunks_total: 6,
        chunks_created: 6,
        chunks_reused: 2,
        embeddings_generated: 4,
        embeddings_reused: 2,
        duplicates_avoided: 1,
        embedding_cache_entries: 4,
        avg_ingestion_ms: 42.5,
        errors_count: 0,
        retries_count: 0,
        strategy_distribution: { contract: 1, legal: 1 },
      },
      embedding: {
        active_model: 'bge-m3:567m',
        model_version: '1.0',
        vector_dim: 1024,
        preprocessing_version: 'adaptive-v2.1.0',
      },
      resources: {
        profile: 'economy',
        configured_batch_size: 2,
        effective_batch_size: 2,
        configured_workers: 1,
        effective_workers: 1,
        paused: false,
        backpressure: 'normal',
        telemetry: { total_ram_mb: 16384, available_ram_mb: 8192, cpu_count: 8, source: 'test' },
      },
      jobs: [
        {
          id: 'aij-1',
          document_id: 'doc-1',
          filename: 'contrato.txt',
          priority: 2,
          status: 'completed',
          strategy: 'contract',
          profile: 'economy',
          batch_size: 2,
          chunks_total: 3,
          chunks_created: 3,
          chunks_reused: 0,
          embeddings_generated: 3,
          embeddings_reused: 0,
          duplicates_avoided: 0,
          ingestion_ms: 35.2,
          embedding_ms: 0,
          retry_count: 0,
          created_at: '2026-12-09T10:00:00Z',
        },
      ],
    },
    audit: {
      events: [
        {
          seq: 1,
          category: 'knowledge_management',
          event: 'uploaded',
          label: 'Documento carregado',
          document_id: '11111111111111111111111111111111',
          document_name: 'politica.txt',
          actor_id: '0123456789abcdef01234567',
          timestamp: '2026-12-08T10:00:00Z',
          source: 'catalog.sqlite3:audit',
        },
      ],
      total_count: 1,
      total_returned: 1,
      limit: 50,
      offset: 0,
      has_more: false,
      coverage: {
        knowledge_events: 'active',
        configuration_changes: 'not_instrumented',
        model_management_events: 'not_instrumented',
        security_scan_events: 'not_instrumented',
      },
      note: 'Apenas eventos reais do catálogo SQLite.',
    },
    generated_at: 1796736000,
    ...overrides,
  };
}

function renderControlCenter() {
  return render(
    <MemoryRouter initialEntries={['/control-center']}>
      <ControlCenter />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  jest.clearAllMocks();
  mockAuth.mockReturnValue({
    isAuthenticated: true,
    user: { id: '0123456789abcdef01234567', name: 'Admin', role: 'ADMIN' },
  });
});

describe('ControlCenterEntry access visibility', () => {
  it('shows sidebar entry for both USER and ADMIN when authenticated and hides when logged out', () => {
    mockAuth.mockReturnValue({
      isAuthenticated: false,
      user: undefined,
    });
    const { rerender } = render(
      <MemoryRouter>
        <ControlCenterEntry />
      </MemoryRouter>,
    );
    expect(screen.queryByTestId('nav-control-center-row')).toBeNull();

    mockAuth.mockReturnValue({
      isAuthenticated: true,
      user: { id: 'u1', role: 'USER' },
    });
    rerender(
      <MemoryRouter>
        <ControlCenterEntry />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('nav-control-center-row')).toBeTruthy();

    mockAuth.mockReturnValue({
      isAuthenticated: true,
      user: { id: 'u2', role: 'ADMIN' },
    });
    rerender(
      <MemoryRouter>
        <ControlCenterEntry />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('nav-control-center-row')).toBeTruthy();
  });
});

describe('ControlCenter v1.0 sections & auth states', () => {
  it('allows USER role to open operational tabs without showing Utilizadores & Acessos', async () => {
    const snapshot = sampleSnapshot({
      identity: {
        provider: 'LibreChat',
        status: 'authenticated',
        user: { id: 'u1', name: 'Advogada', role: 'USER' },
        can_manage: false,
      },
    });
    mockFetch.mockResolvedValue({ ok: true, json: async () => snapshot });
    mockAuth.mockReturnValue({
      isAuthenticated: true,
      user: { id: 'u1', role: 'USER' },
    });
    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    expect(screen.queryByText('Utilizadores & Acessos')).toBeNull();
    expect(screen.getByRole('button', { name: 'Infraestrutura' })).toBeTruthy();
  });

  it('displays explicit 403 and 401 errors from backend', async () => {
    mockFetch.mockResolvedValueOnce({ ok: false, status: 403 });
    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('control-center-error')).toBeTruthy());
    expect(screen.getByTestId('control-center-error').textContent).toContain('HTTP 403');

    mockFetch.mockResolvedValueOnce({ ok: false, status: 401 });
    renderControlCenter();
    await waitFor(() =>
      expect(screen.getAllByTestId('control-center-error')[1].textContent).toContain('HTTP 401'),
    );
  });

  it('navigates across all 6 functional modules with real snapshot data', async () => {
    const snapshot = sampleSnapshot();
    mockFetch.mockResolvedValue({ ok: true, json: async () => snapshot });

    renderControlCenter();
    expect(screen.getByTestId('control-center-loading')).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: 'Infraestrutura' }));
    const infraText = screen.getByTestId('section-infrastructure').textContent || '';
    expect(infraText).toContain('PostgreSQL + pgvector');
    expect(infraText).toContain('8 vCPU');

    fireEvent.click(screen.getByRole('button', { name: 'Modelos IA' }));
    const modelsText = screen.getByTestId('section-models').textContent || '';
    expect(modelsText).toContain('Ativo em memória');
    expect(modelsText).toContain('bge-m3:567m');
    expect(modelsText).toContain('Mistral');

    fireEvent.click(screen.getByRole('button', { name: 'Conhecimento & RAG' }));
    const knowledgeText = screen.getByTestId('section-knowledge').textContent || '';
    expect(knowledgeText).toContain('ia_box_bgem3_v1');
    expect(knowledgeText).toContain('Consulta direta ao pgvector');

    fireEvent.click(screen.getByRole('button', { name: 'Grafo de Conhecimento' }));
    const kgText = screen.getByTestId('section-knowledge-graph').textContent || '';
    expect(kgText).toContain('RGPD');
    expect(kgText).toContain('RLS Ativo');

    fireEvent.click(screen.getByRole('button', { name: 'Inteligência Documental' }));
    const diText = screen.getByTestId('section-document-intelligence').textContent || '';
    expect(diText).toContain('OBJECTIVE_ERROR');
    expect(diText).toContain('Lei revogada');

    fireEvent.click(screen.getByRole('button', { name: 'Segurança' }));
    const secText = screen.getByTestId('section-security').textContent || '';
    expect(secText).toContain('Trivy');
    expect(secText).toContain('Gitleaks');
    expect(secText).toContain('Syft');
    expect(secText).toContain('Grype');
    expect(secText).toContain('DockSec');
    expect(secText).toContain('OpenSCAP');
    expect(secText).toContain('Wazuh');
    expect(secText).toContain('Suricata');
    expect(secText).toContain('Zeek');

    fireEvent.click(screen.getByRole('button', { name: 'AI Security' }));
    expect(screen.getByTestId('section-ai-security').textContent).toContain('OWASP GenAI');

    fireEvent.click(screen.getByRole('button', { name: 'Conformidade' }));
    expect(screen.getByTestId('section-compliance').textContent).toContain('EU AI Act');

    fireEvent.click(screen.getByRole('button', { name: 'Soberania Digital' }));
    expect(screen.getByTestId('section-sovereignty').textContent).toContain('Digital Sovereignty');

    fireEvent.click(screen.getByRole('button', { name: 'Auditoria' }));
    expect(screen.getByTestId('section-audit').textContent).toContain('Documento carregado');
  });

  it('shows clean empty states when models, documents, and audit events are empty', async () => {
    const emptySnapshot = sampleSnapshot({
      models: {
        ...sampleSnapshot().models,
        llm_models: [],
        embedding_models: [],
        active_models: [],
        total_models: 0,
      },
      knowledge: {
        ...sampleSnapshot().knowledge,
        documents_total: 0,
        by_status: {},
        recent_documents: [],
      },
      audit: {
        ...sampleSnapshot().audit,
        events: [],
        total_count: 0,
        total_returned: 0,
        has_more: false,
      },
    });
    mockFetch.mockResolvedValue({ ok: true, json: async () => emptySnapshot });
    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: 'Auditoria' }));
    expect(screen.getByTestId('section-audit').textContent).toContain(
      'Nenhum evento administrativo registado',
    );
  });

  it('paginates administrative audit events via /api/company-data/control-center/audit', async () => {
    const pagedSnapshot = sampleSnapshot({
      audit: {
        ...sampleSnapshot().audit,
        total_count: 2,
        total_returned: 1,
        limit: 1,
        offset: 0,
        has_more: true,
      },
    });
    mockFetch
      .mockResolvedValueOnce({ ok: true, json: async () => pagedSnapshot })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          ...pagedSnapshot.audit,
          events: [
            {
              seq: 2,
              category: 'knowledge_management',
              event: 'ready',
              label: 'Documento indexado',
              document_id: '22222222222222222222222222222222',
              document_name: 'norma.pdf',
              actor_id: '0123456789abcdef01234567',
              timestamp: '2026-12-08T10:05:00Z',
              source: 'catalog.sqlite3:audit',
            },
          ],
          offset: 1,
          has_more: false,
        }),
      });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Auditoria' }));
    fireEvent.click(screen.getByRole('button', { name: 'Seguinte' }));
    await waitFor(() =>
      expect(screen.getByTestId('section-audit').textContent).toContain('Documento indexado'),
    );
    expect(mockFetch).toHaveBeenLastCalledWith(
      '/api/company-data/control-center/audit?limit=1&offset=1',
      expect.objectContaining({ cache: 'no-store' }),
    );
  });

  it('renders Adaptive Ingestion tab and handles profile change & pause actions', async () => {
    mockFetch
      .mockResolvedValueOnce({ ok: true, json: async () => sampleSnapshot() })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ profile: 'balanced', batch_size: 4, max_workers: 2, paused: false }),
      })
      .mockResolvedValueOnce({ ok: true, json: async () => sampleSnapshot() })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ profile: 'balanced', batch_size: 4, max_workers: 2, paused: true }),
      })
      .mockResolvedValueOnce({ ok: true, json: async () => sampleSnapshot() });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: 'Ingestão Adaptativa' }));
    const sec = screen.getByTestId('section-adaptive-ingestion');
    expect(sec.textContent).toContain('bge-m3:567m');
    expect(sec.textContent).toContain('contrato.txt');

    fireEvent.change(screen.getByLabelText('Perfil Adaptive Ingestion'), {
      target: { value: 'balanced' },
    });
    await waitFor(() => expect(mockFetch).toHaveBeenCalledTimes(3));
    const pauseBtn = screen.getByRole('button', { name: /Pausar Ingestão/i });
    await waitFor(() => expect((pauseBtn as HTMLButtonElement).disabled).toBe(false));

    fireEvent.click(pauseBtn);
    await waitFor(() =>
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/company-data/adaptive-ingestion/pause',
        expect.objectContaining({ method: 'POST' }),
      ),
    );
  });

  it('renders Utilizadores & Acessos tab for ADMIN and loads users list', async () => {
    mockFetch
      .mockResolvedValueOnce({ ok: true, json: async () => sampleSnapshot() })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({
          total: 2,
          admin_count: 1,
          users: [
            {
              id: '0123456789abcdef01234567',
              name: 'Denio',
              email: 'negraodenio@gmail.com',
              role: 'ADMIN',
              provider: 'local',
              createdAt: '2026-12-09T10:00:00Z',
            },
            {
              id: '1123456789abcdef01234568',
              name: 'Advogada',
              email: 'advogada@empresa.pt',
              role: 'USER',
              provider: 'local',
              createdAt: '2026-12-10T10:00:00Z',
            },
          ],
        }),
      });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: /Utilizadores & Acessos/i }));
    await waitFor(() => expect(screen.getByTestId('section-users')).toBeTruthy());
    await waitFor(() =>
      expect(mockFetch).toHaveBeenCalledWith(
        '/api/company-data/users',
        expect.objectContaining({ cache: 'no-store' }),
      ),
    );
    const sec = screen.getByTestId('section-users');
    await waitFor(() => expect(sec.textContent).toContain('negraodenio@gmail.com'));
    expect(sec.textContent).toContain('Adicionar Utilizador');
    expect(sec.textContent).toContain('Promover a Admin');
  });

  test('renders AMALIA-only PT edition catalog without Mistral or Ministral mentions', async () => {
    const snapshot = sampleSnapshot();
    snapshot.models = {
      ...snapshot.models,
      edition: 'pt',
      amalia_quant: 'Q5_K_M',
      igpu_offload_status: 'gpu_offload',
      edition_policy: {
        edition: 'pt',
        label: 'Portugal (PT-PT)',
        default_chat_model: 'amalia-9b',
        embedding_model: 'bge-m3:567m',
        preservation_policy: 'Edição Portugal: apenas AMALIA-9B (Q5_K_M padrão em 32 GB) e bge-m3:567m.',
      },
      sovereign_catalog: [
        {
          id: 'amalia',
          name: 'AMALIA 9B',
          tag: 'amalia-9b (AMALIA-9B-0626-DPO · Q5_K_M)',
          region: 'UE · Portugal',
          provider: 'Consórcio Nacional',
          license: 'Apache 2.0',
          min_ram: '32 GB dual-channel',
          role: 'Modelo único principal da edição PT',
          installed: true,
          detected_models: ['amalia-9b'],
        },
      ],
    };
    mockFetch.mockResolvedValue({ ok: true, json: async () => snapshot });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: 'Modelos IA' }));
    const text = screen.getByTestId('section-models').textContent || '';
    expect(text).toContain('Edição Portugal · AMALIA 9B');
    expect(text).toContain('Q5_K_M');
    expect(text).toContain('Offload GPU/iGPU ativo');
    expect(text).not.toContain('Mistral');
    expect(text).not.toContain('Ministral');
  });

  test('UsersSection exposes Groups ACL, mandatory ADMIN MFA policy, and privacy-preserving aggregated usage report', async () => {
    const snapshot = sampleSnapshot();
    mockFetch.mockImplementation(async (url: string) => {
      if (url.includes('/users/invites')) {
        return { ok: true, json: async () => ({ invites: [] }) };
      }
      if (url.includes('/users')) {
        return {
          ok: true,
          json: async () => ({
            users: [
              { id: '0123456789abcdef01234567', name: 'Admin', username: 'admin', email: 'admin@empresa.pt', role: 'ADMIN', provider: 'local', two_factor_enabled: true, created_at: '2026-12-01T00:00:00Z' },
            ],
            total: 1,
            admin_count: 1,
            current_user_id: '0123456789abcdef01234567',
          }),
        };
      }
      if (url.includes('/groups')) {
        return {
          ok: true,
          json: async () => ({
            groups: [
              { id: 'grp-1', name: 'Financeiro', slug: 'financeiro', description: 'Dept Financeiro', created_at: '2026-12-01T00:00:00Z', member_user_ids: [], member_count: 0, document_count: 1 },
            ],
          }),
        };
      }
      if (url.includes('/auth/mfa/status')) {
        return {
          ok: true,
          json: async () => ({ required: true, enabled: true, enforced: true, admin_mfa_required: true, users_mfa_required: false }),
        };
      }
      if (url.includes('/usage-report')) {
        return {
          ok: true,
          json: async () => ({
            period_days: 30,
            period_start: '2026-11-29T00:00:00Z',
            period_end: '2026-12-29T00:00:00Z',
            privacy_guarantee: 'Relatório estritamente agregado por grupo e período.',
            totals: { documents_uploaded: 2, rag_queries: 5, validations: 1, drafts_generated: 1, corrections_applied: 0, total_actions: 9 },
            groups: [
              { group_id: 'grp-1', group_name: 'Financeiro', member_count: 2, documents_uploaded: 2, rag_queries: 5, validations: 1, drafts_generated: 1, corrections_applied: 0, total_actions: 9 },
            ],
          }),
        };
      }
      return { ok: true, json: async () => snapshot };
    });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Utilizadores & Acessos/i }));
    await waitFor(() => expect(screen.getByTestId('section-users')).toBeTruthy());

    fireEvent.click(screen.getByRole('tab', { name: /Grupos & ACL/i }));
    expect(await screen.findByText('Financeiro')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('tab', { name: /Política MFA\/TOTP/i }));
    expect(await screen.findByTestId('users-tab-mfa')).toHaveTextContent('obrigatório (forçado)');

    fireEvent.click(screen.getByRole('tab', { name: /Utilização Agregada/i }));
    const usageTab = await screen.findByTestId('users-tab-usage');
    await waitFor(() => expect(usageTab).toHaveTextContent('Financeiro'));
    expect(usageTab).toHaveTextContent('Relatório estritamente agregado');
  });

  it('filters Knowledge Graph visually by group and document respecting ACL', async () => {
    const baseKg = {
      available: true,
      acl_enforced: true,
      available_groups: [
        { id: 'grp-fin', name: 'Financeiro' },
        { id: 'grp-jur', name: 'Juridico' },
      ],
      available_documents: [
        { id: 'doc-fin', name: 'Relatorio_Financeiro.txt', scope: 'corporate', group_id: 'grp-fin', extracted: true },
        { id: 'doc-jur', name: 'Contrato_Juridico.txt', scope: 'corporate', group_id: 'grp-jur', extracted: true },
      ],
      stats: {
        backend: 'sqlite',
        schema: 'aegisbox_knowledge',
        migration_version: 3,
        rls_enforced: true,
        counts: { entities: 2, relationships: 1, facts: 1, evidence: 1 },
        domain_distribution: {},
        entity_type_distribution: {},
        validation_distribution: {},
        pending_validation_count: 0,
        extraction_failures: 0,
      },
      pending_extraction_count: 0,
      pending_documents: [],
      entities: [
        {
          id: 'ent-fin',
          tenant_id: 't1',
          entity_type: 'DOCUMENT',
          canonical_name: 'Relatorio_Financeiro.txt',
          normalized_name: 'relatorio_financeiro.txt',
          description: '',
          domain: 'finance',
          attributes: {},
          confidence: 0.98,
          extraction_status: 'EXTRACTED',
          validation_status: 'EXTRACTED',
          document_ids: ['doc-fin'],
          created_at: '2026-12-29T00:00:00Z',
          updated_at: '2026-12-29T00:00:00Z',
        },
        {
          id: 'ent-jur',
          tenant_id: 't1',
          entity_type: 'CONTROL',
          canonical_name: 'GDPR-07',
          normalized_name: 'gdpr-07',
          description: '',
          domain: 'legal',
          attributes: {},
          confidence: 0.95,
          extraction_status: 'EXTRACTED',
          validation_status: 'VALIDATED',
          document_ids: ['doc-jur'],
          created_at: '2026-12-29T00:00:00Z',
          updated_at: '2026-12-29T00:00:00Z',
        },
      ],
      relationships: [],
      jobs: [],
      domains: [],
    };
    const finFiltered = {
      ...baseKg,
      stats: { ...baseKg.stats, counts: { entities: 2, relationships: 1, facts: 1, evidence: 1 } },
      entities: [
        baseKg.entities[0],
        {
          ...baseKg.entities[1],
          id: 'ent-dora',
          canonical_name: 'DORA-01',
          normalized_name: 'dora-01',
          document_ids: ['doc-fin'],
        },
      ],
      relationships: [
        {
          id: 'rel-fin-1',
          source_entity_id: 'ent-fin',
          target_entity_id: 'ent-dora',
          relationship_type: 'REFERENCES',
          description: 'Relatório cita DORA-01',
          confidence: 0.9,
          validation_status: 'EXTRACTED',
          source_document_id: 'doc-fin',
        },
      ],
    };

    const snapshot = sampleSnapshot({ knowledge_graph: baseKg });
    const calledUrls: string[] = [];
    mockFetch.mockImplementation(async (url: string) => {
      calledUrls.push(url);
      if (url.includes('/knowledge/statistics')) {
        return { ok: true, json: async () => finFiltered };
      }
      return { ok: true, json: async () => snapshot };
    });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Grafo de Conhecimento/i }));
    await waitFor(() => expect(screen.getByTestId('kg-acl-filter-bar')).toBeTruthy());
    expect(screen.getByText(/ACL ativa/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Filtrar grafo por grupo'), { target: { value: 'grp-fin' } });
    await waitFor(() => expect(calledUrls.some((u) => u.includes('/knowledge/statistics?group_id=grp-fin'))).toBe(true));
    await waitFor(() => expect(screen.getByText('DORA-01', { selector: 'text' })).toBeInTheDocument());
    expect(screen.getByText('REFERENCES', { selector: 'text' })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Filtrar grafo por documento'), { target: { value: 'doc-fin' } });
    await waitFor(() => expect(calledUrls.some((u) => u.includes('/knowledge/statistics?group_id=grp-fin&document_id=doc-fin'))).toBe(true));
  });

  it('allows ADMIN to manage signed updates channel, changelog PT, schedule, approve, and USB import', async () => {
    const updatesPayload = {
      channel: 'stable',
      approval_mode: 'manual',
      maintenance_window: 'Domingo 03:00',
      current_versions: { stack: '2.2.0', models: '2.2.0', content: '2.2.0' },
      active_key_ids: ['root-2026'],
      snapshots: ['snap-20261229-aaaaaa'],
      pending: [
        {
          package_id: 'usb-content-2.2.1',
          package_type: 'content',
          version: '2.2.1',
          channel: 'stable',
          changelog_pt: 'Atualização simples de cláusulas RGPD/NIS2.',
          security_critical: true,
          reboot_required: false,
          min_source_version: '2.2.0',
          source: 'usb',
          artifacts_count: 1,
          staged_at: '2026-12-29T10:00:00Z',
          status: 'pending_approval',
        },
      ],
      history: [
        {
          id: 'upd-1',
          status: 'rolled_back',
          package_type: 'stack',
          attempted_version: '2.3.0',
          snapshot_id: 'snap-20261229-aaaaaa',
          source: 'online',
          error: 'rag_smoke_ok falhou',
          timestamp: '2026-12-28T03:00:00Z',
        },
      ],
      admin_notices: [
        {
          id: 'ntc-0123456789',
          severity: 'critical',
          title: 'Rollback automático aplicado (stack 2.3.0)',
          message: 'Revertido automaticamente para v2.2.0.',
          created_at: '2026-12-28T03:00:00Z',
          acknowledged: false,
        },
      ],
    };
    const snapshot = sampleSnapshot();
    const calls: Array<{ url: string; method: string }> = [];
    mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
      calls.push({ url, method: init?.method || 'GET' });
      if (url.includes('/updates/status')) {
        return { ok: true, json: async () => updatesPayload };
      }
      if (url.includes('/updates/policy')) {
        return { ok: true, json: async () => ({ ...updatesPayload, channel: 'beta' }) };
      }
      if (url.includes('/updates/pending/usb-content-2.2.1/schedule')) {
        return { ok: true, json: async () => ({ pending: updatesPayload.pending[0] }) };
      }
      if (url.includes('/updates/pending/usb-content-2.2.1/approve')) {
        return { ok: true, json: async () => ({ status: 'applied', current_version: '2.2.1' }) };
      }
      if (url.includes('/updates/notices/ntc-0123456789/ack')) {
        return { ok: true, json: async () => ({ ...updatesPayload, admin_notices: [] }) };
      }
      return { ok: true, json: async () => snapshot };
    });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Atualizações/i }));
    expect(await screen.findByText('Atualização simples de cláusulas RGPD/NIS2.')).toBeInTheDocument();
    expect(screen.getByText('Rollback automático aplicado (stack 2.3.0)')).toBeInTheDocument();
    expect(screen.getByLabelText('Importar pacote USB assinado')).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('Canal de atualizações'), { target: { value: 'beta' } });
    fireEvent.click(screen.getByRole('button', { name: /Guardar política/i }));
    await waitFor(() => expect(calls.some((c) => c.url.includes('/updates/policy') && c.method === 'PATCH')).toBe(true));

    fireEvent.click(screen.getByRole('button', { name: /Aprovar e instalar/i }));
    await waitFor(() => expect(calls.some((c) => c.url.includes('/updates/pending/usb-content-2.2.1/approve'))).toBe(true));
  });

  it('allows ADMIN to preview content-free diagnostics, issue temp support code, see active banner, and revoke', async () => {
    const snapshot = sampleSnapshot();
    let activeSession: Record<string, unknown> | null = null;
    mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.includes('/support/diagnostics/preview')) {
        return {
          ok: true,
          json: async () => ({
            schema_version: '1.0',
            privacy_guarantee: 'Sem conteúdo do cliente.',
            documents_summary: { total_count: 3, by_status: { ready: 3 } },
          }),
        };
      }
      if (url.includes('/support/sessions') && init?.method === 'POST' && url.endsWith('/revoke')) {
        activeSession = null;
        return { ok: true, json: async () => ({ session: { id: 'sup-0123456789ab', status: 'revoked' } }) };
      }
      if (url.includes('/support/sessions') && init?.method === 'POST') {
        activeSession = {
          id: 'sup-0123456789ab',
          status: 'active',
          code_prefix: 'SUP-AB12-****',
          created_by: 'admin',
          reason: 'Verificação',
          created_at: '2026-12-29T10:00:00Z',
          expires_at: '2026-12-29T10:30:00Z',
          access_count: 0,
        };
        return { ok: true, json: async () => ({ session: activeSession, temporary_code: 'SUP-AB12-CD34' }) };
      }
      if (url.includes('/support/sessions')) {
        return {
          ok: true,
          json: async () => ({
            active_session: activeSession,
            sessions: activeSession ? [activeSession] : [],
          }),
        };
      }
      return { ok: true, json: async () => snapshot };
    });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Suporte & Diagnóstico/i }));
    await waitFor(() => expect(screen.getByTestId('section-support')).toBeTruthy());

    fireEvent.click(screen.getByRole('button', { name: /Gerar pré-visualização/i }));
    expect(await screen.findByTestId('support-diagnostics-preview')).toHaveTextContent('Sem conteúdo do cliente.');

    fireEvent.click(screen.getByRole('button', { name: /Gerar código temporário/i }));
    expect(await screen.findByTestId('support-issued-code')).toHaveTextContent('SUP-AB12-CD34');
    expect(await screen.findByTestId('active-support-session-banner')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Cortar sessão imediatamente/i }));
    await waitFor(() => expect(screen.queryByTestId('active-support-session-banner')).not.toBeInTheDocument());
  });

  it('allows ADMIN to toggle opt-in health alerts and preview local monthly report', async () => {
    const snapshot = sampleSnapshot();
    let enabled = false;
    mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
      if (url.includes('/support/sessions')) {
        return { ok: true, json: async () => ({ active_session: null, sessions: [] }) };
      }
      if (url.includes('/support/alerts/policy') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body || '{}'));
        if (typeof body.enabled === 'boolean') enabled = body.enabled;
      }
      if (url.includes('/support/alerts')) {
        return {
          ok: true,
          json: async () => ({
            opt_in_enabled: enabled,
            dispatch_allowed: enabled,
            triggered_count: 1,
            alerts: [
              {
                rule: 'disk_high',
                severity: 'warning',
                title: 'Espaço em disco elevado (88%)',
                detail: 'Acima de 85%.',
                metric: { used_pct: 88, threshold_pct: 85 },
                detected_at: '2026-12-29T10:00:00Z',
              },
            ],
            policy: {
              enabled,
              disk_threshold_pct: 85,
              cert_warn_days: 30,
              update_stale_days: 30,
              rules: {
                backup_failed: true,
                disk_high: true,
                cert_expiring: true,
                update_pending_stale: true,
                healthcheck_failed: true,
              },
            },
            privacy_guarantee: 'Apenas metadados de saúde.',
          }),
        };
      }
      if (url.includes('/support/monthly-report?format=markdown')) {
        return {
          ok: true,
          text: async () => '# Relatório Mensal AegisBox — 2026-12\n\nSem conteúdo do cliente.',
        };
      }
      return { ok: true, json: async () => snapshot };
    });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Suporte & Diagnóstico/i }));
    expect(await screen.findByTestId('support-alerts-panel')).toBeInTheDocument();

    const optInToggle = screen.getByLabelText('Ativar alertas de saúde opt-in') as HTMLInputElement;
    expect(optInToggle.checked).toBe(false);
    expect(await screen.findByText(/Espaço em disco elevado/)).toBeInTheDocument();

    fireEvent.click(optInToggle);
    await waitFor(() => expect(optInToggle.checked).toBe(true));

    fireEvent.click(screen.getByRole('button', { name: /Pré-visualizar Markdown/i }));
    expect(await screen.findByTestId('support-monthly-report-preview')).toHaveTextContent(
      'Relatório Mensal AegisBox — 2026-12',
    );
  });

  it('allows ADMIN to toggle auto updates off, defer a pending update, and pin a component version', async () => {
    let autoEnabled = true;
    let pinned: Record<string, string> = {};
    const calls: Array<{ url: string; method: string }> = [];
    const baseUpdates = () => ({
      channel: 'stable',
      approval_mode: 'window',
      maintenance_window: 'Dia 30 · 02:00-05:00',
      auto_updates_enabled: autoEnabled,
      monthly_schedule: { beta_day: 25, stable_day: 30, window_start: '02:00', window_end: '05:00', max_retries: 3, report_day: 1 },
      next_window: { channel: 'stable', target_day_configured: 30, date: '2026-12-30', window_start: '02:00', window_end: '05:00', max_retries: 3, report_day: 1 },
      pinned_versions: { ...pinned },
      current_versions: { stack: '2.2.0', models: '2.2.0', content: '2.2.0' },
      active_key_ids: ['op-1'],
      snapshots: [],
      pending: [
        {
          package_id: 'content-2.3.0',
          package_type: 'content',
          version: '2.3.0',
          channel: 'stable',
          changelog_pt: 'Novas cláusulas PT.',
          security_critical: false,
          reboot_required: false,
          min_source_version: '2.2.0',
          source: 'online',
          artifacts_count: 1,
          staged_at: '2026-12-26T01:00:00Z',
          status: 'pending_window',
        },
      ],
      history: [],
      admin_notices: [],
    });
    const snapshot = sampleSnapshot();
    mockFetch.mockImplementation(async (url: string, init?: RequestInit) => {
      calls.push({ url, method: init?.method || 'GET' });
      if (url.includes('/updates/policy') && init?.method === 'PATCH') {
        const body = JSON.parse(String(init.body || '{}'));
        if (typeof body.auto_updates_enabled === 'boolean') autoEnabled = body.auto_updates_enabled;
        return { ok: true, json: async () => baseUpdates() };
      }
      if (url.includes('/updates/pin') && init?.method === 'POST') {
        const body = JSON.parse(String(init.body || '{}'));
        if (body.version) pinned[body.package_type] = body.version;
        else delete pinned[body.package_type];
        return { ok: true, json: async () => ({ pinned_versions: { ...pinned } }) };
      }
      if (url.includes('/updates/pending/content-2.3.0/defer') && init?.method === 'POST') {
        return { ok: true, json: async () => ({ pending: baseUpdates().pending[0] }) };
      }
      if (url.includes('/updates/status')) {
        return { ok: true, json: async () => baseUpdates() };
      }
      return { ok: true, json: async () => snapshot };
    });

    renderControlCenter();
    await waitFor(() => expect(screen.getByTestId('section-overview')).toBeTruthy());
    fireEvent.click(screen.getByRole('button', { name: /Atualizações/i }));
    expect(await screen.findByTestId('updates-monthly-calendar')).toHaveTextContent('2026-12-30');

    const autoToggle = screen.getByLabelText('Atualizações automáticas') as HTMLInputElement;
    fireEvent.click(autoToggle);
    await waitFor(() => expect(autoToggle.checked).toBe(false));
    expect(screen.getByText(/risco de segurança até reativar/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Adiar' }));
    await waitFor(() => expect(calls.some((c) => c.url.includes('/defer') && c.method === 'POST')).toBe(true));

    fireEvent.click(screen.getByRole('button', { name: 'Fixar (models)' }));
    await waitFor(() => expect(calls.some((c) => c.url.includes('/updates/pin') && c.method === 'POST')).toBe(true));
    expect(await screen.findByText('Pin v2.2.0')).toBeInTheDocument();
  });
});
