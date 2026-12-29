import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { companyApi } from './api';
import * as apiModule from './api';
import {
  CompareModal,
  DepositToMemoryModal,
  DocumentEditorModal,
  DocumentStudioModal,
  ValidationModal,
  VaultTransparencyModal,
  XrayModal,
} from './Workspace';
import OverviewSection from '../ControlCenter/sections/OverviewSection';

jest.mock('librechat-data-provider', () => ({
  EModelEndpoint: { custom: 'custom' },
  request: { authenticatedFetch: jest.fn() },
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
    Spinner: () => <span aria-hidden="true" />,
    OGDialog: ({ children }: any) => <div role="dialog">{children}</div>,
    OGDialogContent: ({ children }: any) => <div>{children}</div>,
    OGDialogHeader: ({ children }: any) => <div>{children}</div>,
    OGDialogTitle: ({ children }: any) => <h2>{children}</h2>,
  };
});

describe('Productivity disruptions v2.1.3', () => {
  const sampleDoc = {
    id: 'a'.repeat(32),
    name: 'Contrato_SLA_2026.pdf',
    size: 2048,
    status: 'ready',
    created_at: '2026-12-15T10:00:00Z',
    updated_at: '2026-12-15T10:00:00Z',
  };
  const sampleDocB = {
    ...sampleDoc,
    id: 'b'.repeat(32),
    name: 'Contraproposta_Cliente.pdf',
  };

  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('XrayModal fetches and renders dates, values, parties, and transitions to validation', async () => {
    jest.spyOn(companyApi, 'xray').mockResolvedValue({
      document_id: sampleDoc.id,
      document_name: sampleDoc.name,
      page_count: 4,
      word_count: 1120,
      parties: ['Alfa Lda', 'Beta SA'],
      dates: ['2027-12-31'],
      deadlines: ['60 dias'],
      values: ['24.000 EUR'],
      references: ['RGPD'],
      obligations: ['Manter backups diários.'],
      renewal: [],
      termination: [],
      compliance_summary: {
        score: 84,
        verdict: 'REQUER_REVISAO',
        verdict_label: 'Requer Revisão',
        applicable_count: 1,
        applicable_frameworks: [
          { framework_id: 'RGPD', name: 'RGPD & Lei n.º 58/2019', authority: 'CNPD', status: 'ATENCAO' },
        ],
      },
      disclaimer: 'Apoio estrutural.',
    });
    const onClose = jest.fn();
    const onOpenValidate = jest.fn();

    render(<XrayModal doc={sampleDoc} onClose={onClose} onOpenValidate={onOpenValidate} />);
    await waitFor(() => expect(screen.getByTestId('xray-result')).toBeInTheDocument());
    expect(screen.getByText('2027-12-31')).toBeInTheDocument();
    expect(screen.getByText('60 dias')).toBeInTheDocument();
    expect(screen.getByText('24.000 EUR')).toBeInTheDocument();
    expect(screen.getByText('Alfa Lda')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Validar Compliance completo/i }));
    expect(onClose).toHaveBeenCalled();
    expect(onOpenValidate).toHaveBeenCalledWith(sampleDoc);
  });

  test('CompareModal exports comparison report to Word (.DOCX)', async () => {
    jest.spyOn(companyApi, 'compare').mockResolvedValue({
      left: { id: sampleDoc.id, name: sampleDoc.name, compliance: { score: 85, verdict: 'CONFORME', verdict_label: 'Conforme', needs_compliance: true, needs_compliance_summary: '', applicable_count: 1, frameworks: [] } },
      right: { id: sampleDocB.id, name: sampleDocB.name, compliance: { score: 62, verdict: 'REQUER_REVISAO', verdict_label: 'Requer Revisão', needs_compliance: true, needs_compliance_summary: '', applicable_count: 1, frameworks: [] } },
      differences: [
        { dimension: 'monetary_values', only_in_left: ['10.000 EUR'], only_in_right: ['15.000 EUR'] },
      ],
      shared_references: ['RGPD'],
      identical_text: false,
      disclaimer: 'Apoio comparativo.',
    });
    const exportSpy = jest.spyOn(companyApi, 'exportDocx').mockResolvedValue(new Blob(['PK']));
    const saveSpy = jest.spyOn(apiModule, 'saveBlob').mockImplementation(() => undefined);

    render(<CompareModal docs={[sampleDoc, sampleDocB]} onClose={jest.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: /^Comparar$/i }));
    await waitFor(() => expect(screen.getByTestId('compare-result')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /Exportar Comparação \(\.DOCX\)/i }));
    await waitFor(() => expect(exportSpy).toHaveBeenCalledTimes(1));
    expect(exportSpy.mock.calls[0][1]).toContain('10.000 EUR');
    expect(saveSpy).toHaveBeenCalled();
  });

  test('OverviewSection renders productivity ROI card when metrics are present', () => {
    render(
      <OverviewSection
        onSelectTab={jest.fn()}
        snapshot={
          {
            version: '2.1.3',
            identity: { provider: 'LibreChat', status: 'authenticated', user: { id: 'u1', role: 'ADMIN' }, can_manage: true },
            overview: {
              platform_status: 'operational',
              services_healthy: 6,
              services_total: 6,
              active_llm_runtime: { status: 'operational', configured_chat_model: 'amalia-9b', active_models: ['amalia-9b'], installed_models_count: 2 },
              database_connectivity: 'operational',
              rag_availability: 'operational',
              security_module_status: 'operational',
              recent_events_count: 10,
              last_updated_at: '2026-12-15T11:00:00Z',
              productivity_roi: {
                hours_saved: 6.5,
                total_minutes_saved: 390,
                total_actions: 11,
                validations: 4,
                drafts_generated: 2,
                comparisons: 2,
                ai_queries: 3,
                documents_indexed: 12,
                methodology_note: 'Estimativa conservadora baseada nos eventos auditados.',
              },
            },
            infrastructure: { services: [], healthy_count: 6, total_count: 6, resources: { uptime_seconds: 100, catalog_sqlite_bytes: 0, originals_bytes: 0, docker_socket_exposed: false } },
            models: { runtime_status: 'operational', configured_chat_model: 'amalia-9b', configured_embedding_model: 'bge-m3:567m', active_models: [], llm_models: [], embedding_models: [], total_models: 2, ollama_reachability: 'operational', mistral_readiness: { configured: true, available: true, count: 1, preferred_family: 'mistral' } },
            knowledge: { rag_status: 'operational', ingestion_status: 'idle', documents_total: 12, status_counts: {}, total_bytes: 1024, collections_count: 1, embeddings_model: 'bge-m3:567m', last_indexed_at: null, recent_activity: [] },
            security: { status: 'operational', scanners: [], open_findings: 0, findings_summary: { open: 0, by_severity: {} }, targets_count: 0, recent_jobs: [] },
            audit: { events: [], total_count: 0, total_returned: 0, limit: 50, offset: 0, has_more: false, coverage: {}, note: '' },
            generated_at: 1700000000,
          } as any
        }
      />,
    );

    const card = screen.getByTestId('overview-roi-card');
    expect(card).toHaveTextContent('~6.5 h poupadas');
    expect(card).toHaveTextContent('4 validações');
    expect(card).toHaveTextContent('2 minutas .DOCX');
  });

  test('DocumentStudioModal preserves edited text when saving to library', async () => {
    jest.spyOn(companyApi, 'templates').mockResolvedValue({
      templates: [
        {
          id: 'contrato_prestacao_servicos_pt',
          title: 'Contrato de Serviços',
          category: 'Contratos',
          description: 'Minuta',
          default_frameworks: ['RGPD'],
          recommended_for: 'PME',
        },
      ],
      frameworks: [{ id: 'RGPD', name: 'RGPD', authority: 'CNPD' }],
      disclaimer: 'Apoio.',
    });
    const genSpy = jest
      .spyOn(companyApi, 'generateDraft')
      .mockResolvedValueOnce({
        template_id: 'contrato_prestacao_servicos_pt',
        title: 'Contrato Alfa',
        suggested_filename: 'contrato_alfa.md',
        suggested_docx_filename: 'contrato_alfa.docx',
        frameworks: ['RGPD'],
        ai_refined: false,
        content: '# Original\n\nTexto inicial.',
        disclaimer: 'Apoio.',
      })
      .mockResolvedValueOnce({
        template_id: 'contrato_prestacao_servicos_pt',
        title: 'Contrato Alfa',
        suggested_filename: 'contrato_alfa.md',
        suggested_docx_filename: 'contrato_alfa.docx',
        frameworks: ['RGPD'],
        ai_refined: false,
        content: '# Editado Manualmente\n\nTexto do advogado.',
        disclaimer: 'Apoio.',
        saved_document: { ...sampleDoc, name: 'contrato_alfa.md' },
      });

    const onSaved = jest.fn();
    render(<DocumentStudioModal canManage={false} onClose={jest.fn()} onSaved={onSaved} />);
    await waitFor(() => expect(screen.getByRole('button', { name: /Gerar rascunho/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /Gerar rascunho/i }));
    await waitFor(() => expect(screen.getByTestId('draft-preview')).toBeInTheDocument());

    fireEvent.click(screen.getByRole('button', { name: /Editar texto/i }));
    fireEvent.change(screen.getByLabelText(/Editar texto do rascunho/i), {
      target: { value: '# Editado Manualmente\n\nTexto do advogado.' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Guardar em Meus Documentos/i }));

    await waitFor(() => expect(genSpy).toHaveBeenCalledTimes(2));
    expect(genSpy.mock.calls[1][0].edited_content).toBe('# Editado Manualmente\n\nTexto do advogado.');
    expect(genSpy.mock.calls[1][0].use_ai).toBe(false);
    expect(genSpy.mock.calls[1][0].save_scope).toBe('personal');
    expect(onSaved).toHaveBeenCalled();
  });

  test('DocumentEditorModal edits content, saves new version and restores prior version', async () => {
    const editableDoc = { ...sampleDoc, name: 'minuta.md', version_number: 1 };
    const getSpy = jest.spyOn(companyApi, 'getContent').mockResolvedValue({
      document_id: editableDoc.id,
      name: 'minuta.md',
      extension: '.md',
      scope: 'personal',
      editable: true,
      version_number: 1,
      content: 'Prazo inicial: 30 dias.',
      versions: [],
    });
    const updSpy = jest.spyOn(companyApi, 'updateContent').mockResolvedValue({
      document: { ...editableDoc, version_number: 2 },
      version_number: 2,
      versions: [
        { id: 'v2', document_id: editableDoc.id, version_number: 2, size: 128, sha256: 'bb', extension: '.md', change_note: 'Prazo 45d', created_at: '2026-12-29T00:00:00Z' },
        { id: 'v1', document_id: editableDoc.id, version_number: 1, size: 120, sha256: 'aa', extension: '.md', change_note: 'Versão inicial', created_at: '2026-12-28T00:00:00Z' },
      ],
    });
    const rstSpy = jest.spyOn(companyApi, 'restoreVersion').mockResolvedValue({
      document: { ...editableDoc, version_number: 3 },
      version_number: 3,
      versions: [
        { id: 'v3', document_id: editableDoc.id, version_number: 3, size: 120, sha256: 'aa', extension: '.md', change_note: 'Restaurada da v1', created_at: '2026-12-29T00:01:00Z' },
        { id: 'v2', document_id: editableDoc.id, version_number: 2, size: 128, sha256: 'bb', extension: '.md', change_note: 'Prazo 45d', created_at: '2026-12-29T00:00:00Z' },
        { id: 'v1', document_id: editableDoc.id, version_number: 1, size: 120, sha256: 'aa', extension: '.md', change_note: 'Versão inicial', created_at: '2026-12-28T00:00:00Z' },
      ],
    });

    render(<DocumentEditorModal doc={editableDoc} onClose={jest.fn()} onSaved={jest.fn()} />);
    await waitFor(() => expect(screen.getByLabelText(/Conteúdo do documento/i)).toHaveValue('Prazo inicial: 30 dias.'));
    fireEvent.change(screen.getByLabelText(/Conteúdo do documento/i), { target: { value: 'Prazo revisto: 45 dias.' } });
    fireEvent.change(screen.getByLabelText(/Nota da alteração/i), { target: { value: 'Prazo 45d' } });
    fireEvent.click(screen.getByRole('button', { name: /Guardar nova versão/i }));
    await waitFor(() => expect(updSpy).toHaveBeenCalledWith(editableDoc.id, 'Prazo revisto: 45 dias.', 'Prazo 45d'));
    await waitFor(() => expect(screen.getByRole('button', { name: /Restaurar v1/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /Restaurar v1/i }));
    await waitFor(() => expect(rstSpy).toHaveBeenCalledWith(editableDoc.id, 1));
    expect(getSpy).toHaveBeenCalled();
  });

  test('DocumentStudioModal displays AI refinement rejection banner and proposal diff without overwriting deterministic draft', async () => {
    jest.spyOn(companyApi, 'templates').mockResolvedValue({
      templates: [
        {
          id: 'contrato_prestacao_servicos_pt',
          title: 'Contrato de Serviços',
          category: 'Contratos',
          description: 'Minuta',
          default_frameworks: ['RGPD'],
          recommended_for: 'PME',
        },
      ],
      frameworks: [{ id: 'RGPD', name: 'RGPD', authority: 'CNPD' }],
      disclaimer: 'Apoio.',
    });
    jest.spyOn(companyApi, 'generateDraft').mockResolvedValueOnce({
      template_id: 'contrato_prestacao_servicos_pt',
      title: 'Contrato Protegido',
      suggested_filename: 'contrato_protegido.md',
      suggested_docx_filename: 'contrato_protegido.docx',
      frameworks: ['RGPD'],
      ai_refined: false,
      ai_refinement_status: 'rejected',
      ai_refinement_reasons: ['Prazo(s) do rascunho determinístico alterado(s) ou omitido(s): 60 dias.'],
      ai_refinement_num_ctx: 16384,
      ai_sections_refined: 4,
      content: '# Contrato Protegido\n\nPré-aviso de 60 dias.',
      ai_proposed_content: '# Contrato Protegido\n\nPré-aviso de 15 dias.',
      ai_proposed_diff: [
        { index: 1, type: 'modified', left_text: 'Pré-aviso de 60 dias.', right_text: 'Pré-aviso de 15 dias.' },
      ],
      disclaimer: 'Apoio.',
    });

    render(<DocumentStudioModal canManage={false} onClose={jest.fn()} onSaved={jest.fn()} />);
    await waitFor(() => expect(screen.getByRole('button', { name: /Gerar rascunho/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /Gerar rascunho/i }));
    const banner = await screen.findByTestId('ai-refinement-banner');
    expect(banner).toHaveTextContent('Refinamento IA rejeitado');
    expect(banner).toHaveTextContent('60 dias');
    expect(screen.getByTestId('draft-preview')).toHaveTextContent('Pré-aviso de 60 dias.');
    fireEvent.click(screen.getByRole('button', { name: /Ver proposta IA e diff/i }));
    expect(banner).toHaveTextContent('Pré-aviso de 15 dias.');
  });

  test('DocumentStudioModal blocks Final export while placeholders remain, shows clause versions and removable reference annex', async () => {
    jest.spyOn(companyApi, 'templates').mockResolvedValue({
      templates: [
        {
          id: 'contrato_prestacao_servicos_pt',
          title: 'Contrato de Serviços',
          category: 'Contratos',
          description: 'Minuta',
          default_frameworks: ['RGPD'],
          recommended_for: 'PME',
        },
      ],
      frameworks: [
        {
          id: 'RGPD',
          name: 'RGPD',
          authority: 'CNPD',
          clause_version: '2.1.0',
          clause_updated_at: '2026-12-29',
          clause_revision_note: 'Art. 28.º RGPD.',
        },
      ],
      disclaimer: 'Apoio.',
    });
    jest.spyOn(companyApi, 'generateDraft').mockResolvedValueOnce({
      template_id: 'contrato_prestacao_servicos_pt',
      title: 'Contrato Sem Defaults',
      suggested_filename: 'contrato_sem_defaults.md',
      suggested_docx_filename: 'contrato_sem_defaults.docx',
      frameworks: ['RGPD'],
      clause_versions: [
        {
          framework_id: 'RGPD',
          name: 'RGPD',
          version: '2.1.0',
          updated_at: '2026-12-29',
          revision_note: 'Art. 28.º RGPD.',
        },
      ],
      unfilled_placeholders: ['[PREENCHER: COMARCA DO FORO COMPETENTE]'],
      ready_for_final_export: false,
      ai_refined: false,
      reference_count: 1,
      reference_annex_title: 'Base de Referência Consultada (Anexo Separado)',
      reference_annex_markdown: '# Anexo Informativo\n\nExcerto ZETA.',
      content: '# Contrato Sem Defaults\n\nForo: [PREENCHER: COMARCA DO FORO COMPETENTE].',
      disclaimer: 'Apoio.',
    });
    const exportSpy = jest.spyOn(companyApi, 'exportDocx').mockResolvedValue(new Blob(['PK']));
    const saveSpy = jest.spyOn(apiModule, 'saveBlob').mockImplementation(() => undefined);

    render(<DocumentStudioModal canManage={false} onClose={jest.fn()} onSaved={jest.fn()} />);
    await waitFor(() => expect(screen.getByRole('button', { name: /Gerar rascunho/i })).toBeInTheDocument());
    fireEvent.click(screen.getByRole('button', { name: /Gerar rascunho/i }));

    expect(await screen.findByTestId('unfilled-placeholders-banner')).toHaveTextContent(
      '[PREENCHER: COMARCA DO FORO COMPETENTE]',
    );
    expect(screen.getByTestId('clause-versions-bar')).toHaveTextContent('RGPD v2.1.0 (2026-12-29)');
    expect(screen.getByTestId('reference-annex-card')).toHaveTextContent('Anexo Separado');

    const finalBtn = screen.getByRole('button', { name: /Final \(\.DOCX\)/i });
    expect(finalBtn).toBeDisabled();

    // Remove the separate annex cleanly
    fireEvent.click(screen.getByRole('button', { name: /Remover anexo/i }));
    expect(screen.queryByTestId('reference-annex-card')).not.toBeInTheDocument();

    // Fill placeholder in editor -> Final (.DOCX) becomes enabled and sends exportMode='final'
    fireEvent.click(screen.getByRole('button', { name: /Editar texto/i }));
    fireEvent.change(screen.getByLabelText(/Editar texto do rascunho/i), {
      target: { value: '# Contrato Sem Defaults\n\nForo: foro da comarca de Lisboa.' },
    });
    await waitFor(() => expect(screen.getByRole('button', { name: /Final \(\.DOCX\)/i })).not.toBeDisabled());
    fireEvent.click(screen.getByRole('button', { name: /Final \(\.DOCX\)/i }));
    await waitFor(() =>
      expect(exportSpy).toHaveBeenCalledWith(
        'Contrato Sem Defaults',
        '# Contrato Sem Defaults\n\nForo: foro da comarca de Lisboa.',
        undefined,
        'final',
      ),
    );
    expect(saveSpy).toHaveBeenCalled();
  });

  test('ValidationModal records human decision, applies accepted corrections to v2 and downloads redline DOCX', async () => {
    const mdDoc = { ...sampleDoc, name: 'contrato_rev.md', version_number: 1 };
    jest.spyOn(companyApi, 'validate').mockResolvedValueOnce({
      job: {
        id: 'dijob-1',
        document_id: mdDoc.id,
        document_name: mdDoc.name,
        review_type: 'contract',
        disclaimer: 'Apoio.',
      },
      findings: [
        {
          id: 'difnd-1',
          section_reference: 'Referências Normativas',
          original_text: 'Lei n.º 67/98',
          category: 'OBJECTIVE_ERROR',
          explanation: 'Referência revogada.',
          severity: 'high',
          confidence: 0.95,
          proposed_correction: 'RGPD e Lei n.º 58/2019',
          validation_status: 'PENDING_REVIEW',
        },
      ],
      compliance_assessment: {
        score: 60,
        verdict: 'REQUER_REVISAO',
        verdict_label: 'Requer Revisão',
        needs_compliance: true,
        needs_compliance_summary: 'RGPD aplicável.',
        applicable_count: 1,
        frameworks: [],
      },
      reference_links: [],
      proposed_revision: '',
    });
    const decideSpy = jest.spyOn(companyApi, 'decideFinding').mockResolvedValueOnce({
      finding: {
        id: 'difnd-1',
        section_reference: 'Referências Normativas',
        original_text: 'Lei n.º 67/98',
        category: 'OBJECTIVE_ERROR',
        explanation: 'Referência revogada.',
        severity: 'high',
        confidence: 0.95,
        proposed_correction: 'RGPD e Lei n.º 58/2019',
        validation_status: 'ACCEPTED',
        reviewer_id: 'user-a1',
        reviewed_at: '2026-12-29T02:25:00Z',
      },
    });
    const applySpy = jest.spyOn(companyApi, 'applyCorrections').mockResolvedValueOnce({
      document: { ...mdDoc, version_number: 2 },
      previous_version: 1,
      version_number: 2,
      versions: [],
      applied_count: 1,
      applied_findings: [
        {
          finding_id: 'difnd-1',
          section_reference: 'Referências Normativas',
          category: 'OBJECTIVE_ERROR',
          mode: 'inline_replace',
          accepted_by: 'user-a1',
          accepted_at: '2026-12-29T02:25:00Z',
          summary: 'Substituída referência revogada.',
        },
      ],
      diff_summary: { added: 0, removed: 0, modified: 1, unchanged: 0 },
      clause_diffs: [],
      redline_download_url: `/documents/${mdDoc.id}/versions/2/redline-docx?against=1`,
      audit: {
        applied_by: 'user-a1',
        applied_at: '2026-12-29T02:26:00Z',
        job_id: 'dijob-1',
        accepted_by: ['user-a1'],
      },
    });
    const redlineSpy = jest
      .spyOn(companyApi, 'downloadVersionRedlineDocx')
      .mockResolvedValueOnce(new Blob(['PK']));
    const saveSpy = jest.spyOn(apiModule, 'saveBlob').mockImplementation(() => undefined);
    const onUpdated = jest.fn();

    render(<ValidationModal doc={mdDoc} onClose={jest.fn()} onUpdated={onUpdated} />);
    await waitFor(() => expect(screen.getByTestId('validation-result')).toBeInTheDocument());
    fireEvent.click(screen.getByRole('tab', { name: /Achados & Correções/i }));

    const applyBtn = screen.getByRole('button', { name: /Aplicar correções aceites/i });
    expect(applyBtn).toBeDisabled();

    fireEvent.click(screen.getByRole('button', { name: /^Aceitar$/i }));
    await waitFor(() => expect(decideSpy).toHaveBeenCalledWith('difnd-1', 'ACCEPTED'));
    await waitFor(() => expect(applyBtn).not.toBeDisabled());

    fireEvent.click(applyBtn);
    await waitFor(() => expect(applySpy).toHaveBeenCalledWith(mdDoc.id, { job_id: 'dijob-1', finding_ids: ['difnd-1'] }));
    expect(await screen.findByTestId('corrections-applied-banner')).toHaveTextContent('Nova versão v2 criada');
    expect(onUpdated).toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: /Baixar Redline Word \(v1 → v2\)/i }));
    await waitFor(() => expect(redlineSpy).toHaveBeenCalledWith(mdDoc.id, 2, 1));
    expect(saveSpy).toHaveBeenCalled();
  });

  test('VaultTransparencyModal shows privacy guarantees and DepositToMemoryModal warns PII & requires confirmation', async () => {
    jest.spyOn(companyApi, 'vaultTransparency').mockResolvedValueOnce({
      user_role: 'USER',
      personal_documents_count: 2,
      deposited_corporate_count: 1,
      groups: [{ id: 'grp-1', name: 'Jurídico' }],
      what_company_cannot_see: ['Nem o Administrador consegue ler o seu Cofre Pessoal.'],
      what_company_sees: ['Documentos depositados explicitamente na Memória Corporativa.'],
      your_rights: ['Exportar o cofre em formato aberto (ZIP).'],
      backup_window_note: 'Limitação MVP com registo tombstone.',
    });
    render(<VaultTransparencyModal onClose={jest.fn()} />);
    const tr = await screen.findByTestId('vault-transparency-content');
    expect(tr).toHaveTextContent('Nem o Administrador consegue ler');
    expect(tr).toHaveTextContent('tombstone');

    const persDoc = { ...sampleDoc, name: 'minuta_privada.txt', scope: 'personal' as const, is_owner: true };
    jest.spyOn(companyApi, 'depositPreview').mockResolvedValueOnce({
      document_id: persDoc.id,
      name: persDoc.name,
      content_sha256: 'abc123',
      preview_excerpt: 'NIF 123456789 email ana@exemplo.pt',
      pii_scan: {
        has_pii: true,
        total_matches: 2,
        summary: 'Detetados 2 dados pessoais.',
        findings: [
          { type: 'NIF_PT', label: 'NIF português', severity: 'high', count: 1, masked_samples: ['12*****89'] },
        ],
        scanner_mode: 'local_deterministic',
      },
      available_groups: [{ id: 'grp-1', name: 'Jurídico' }],
      requires_explicit_confirmation: true,
    });
    const depSpy = jest.spyOn(companyApi, 'depositToMemory').mockResolvedValueOnce({
      corporate_document: { ...persDoc, id: 'c'.repeat(32), scope: 'corporate', deposited_by: 'u1' },
      source_sha256: 'abc123',
      deposited_by: 'u1',
      deposited_at: '2026-12-29T02:55:00Z',
      pii_scan: { has_pii: true, total_matches: 2, summary: '', findings: [], scanner_mode: 'local_deterministic' },
      removed_from_vault: false,
    });
    const onDeposited = jest.fn();

    render(<DepositToMemoryModal doc={persDoc} onClose={jest.fn()} onDeposited={onDeposited} />);
    expect(await screen.findByTestId('deposit-pii-warning')).toHaveTextContent('NIF português');

    const submitBtn = screen.getByRole('button', { name: /Confirmar depósito na memória/i });
    expect(submitBtn).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/Grupo de destino/i), { target: { value: 'grp-1' } });
    fireEvent.click(screen.getByLabelText(/Confirmação explícita de depósito/i));
    expect(submitBtn).not.toBeDisabled();

    fireEvent.click(submitBtn);
    await waitFor(() =>
      expect(depSpy).toHaveBeenCalledWith(persDoc.id, {
        confirmed: true,
        group_id: 'grp-1',
        remove_from_vault: false,
      }),
    );
    expect(await screen.findByTestId('deposit-success-banner')).toHaveTextContent('abc123');
    expect(onDeposited).toHaveBeenCalled();
  });
});
