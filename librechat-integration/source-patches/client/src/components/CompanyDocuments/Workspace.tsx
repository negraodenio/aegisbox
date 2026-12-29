import { useEffect, useState } from 'react';
import {
  AlertTriangle,
  BookOpen,
  CalendarClock,
  CheckCircle2,
  Coins,
  Download,
  Edit3,
  Eye,
  FileText,
  GitCompare,
  History,
  RefreshCw,
  RotateCcw,
  Save,
  Scale,
  ScanSearch,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Users2,
} from 'lucide-react';
import {
  Button,
  OGDialog,
  OGDialogContent,
  OGDialogHeader,
  OGDialogTitle,
  Spinner,
} from '@librechat/client';
import type {
  CompanyDocument,
  CompareResponse,
  ComplianceAssessment,
  DocumentContentResponse,
  DocumentTemplate,
  DocumentVersionInfo,
  DocumentXrayResponse,
  GenerateDraftResponse,
  StudioFramework,
  ValidationResponse,
} from './api';
import { companyApi, saveBlob } from './api';
import { humanizeClassification } from './presentation';

const STATUS_STYLE: Record<string, { label: string; cls: string }> = {
  REQUER_ACAO: {
    label: 'Requer ação',
    cls: 'border-red-200 bg-red-50 text-red-800 dark:border-red-900 dark:bg-red-950/60 dark:text-red-200',
  },
  ATENCAO: {
    label: 'Atenção',
    cls: 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-200',
  },
  CONFORME_BASICO: {
    label: 'Conformidade base',
    cls: 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200',
  },
  NAO_APLICAVEL: {
    label: 'Não aplicável',
    cls: 'border-border-light bg-surface-tertiary text-text-secondary',
  },
};

const SEVERITY_LABEL: Record<string, { label: string; cls: string }> = {
  high: { label: 'Crítico', cls: 'bg-red-100 text-red-800 dark:bg-red-950/60 dark:text-red-200' },
  medium: { label: 'Médio', cls: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200' },
  low: { label: 'Baixo', cls: 'bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-200' },
};

const CATEGORY_LABEL: Record<string, string> = {
  OBJECTIVE_ERROR: 'Erro Objetivo',
  POSSIBLE_ERROR: 'Erro Possível',
  INCONSISTENCY: 'Inconsistência',
  MISSING_INFORMATION: 'Informação em Falta',
  COMPLIANCE_GAP: 'Lacuna de Compliance',
  RISK: 'Risco Contratual / Técnico',
  IMPROVEMENT_SUGGESTION: 'Sugestão de Melhoria',
};

const DIMENSION_LABEL: Record<string, string> = {
  legal_references: 'Referências Legais & Normativas',
  monetary_values: 'Valores Monetários',
  dates: 'Datas e Prazos',
};

const errMsg = (e: unknown) => (e instanceof Error ? e.message : 'Ocorreu um erro. Tente novamente.');
const safeName = (name: string) => name.replace(/[^A-Za-z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || 'documento';

function ScoreRing({ score, verdict }: { score: number; verdict: string }) {
  const radius = 26;
  const circumference = 2 * Math.PI * radius;
  const pct = Math.max(0, Math.min(100, score));
  const offset = circumference - (pct / 100) * circumference;
  const stroke =
    verdict === 'CONFORME'
      ? '#10b981'
      : verdict === 'REQUER_REVISAO'
        ? '#f59e0b'
        : '#ef4444';

  return (
    <div className="relative flex h-16 w-16 shrink-0 items-center justify-center">
      <svg className="h-16 w-16 -rotate-90" viewBox="0 0 64 64" aria-hidden="true">
        <circle cx="32" cy="32" r={radius} fill="none" stroke="currentColor" strokeOpacity="0.12" strokeWidth="6" />
        <circle
          cx="32"
          cy="32"
          r={radius}
          fill="none"
          stroke={stroke}
          strokeWidth="6"
          strokeLinecap="round"
          strokeDasharray={circumference}
          strokeDashoffset={offset}
        />
      </svg>
      <span className="absolute text-sm font-bold tabular-nums">{pct}</span>
    </div>
  );
}

export function ComplianceBadge({ assessment }: { assessment: ComplianceAssessment }) {
  const tone =
    assessment.verdict === 'CONFORME'
      ? 'border-emerald-200 bg-emerald-50/70 text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-100'
      : assessment.verdict === 'REQUER_REVISAO'
        ? 'border-amber-200 bg-amber-50/70 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100'
        : 'border-red-200 bg-red-50/70 text-red-950 dark:border-red-900 dark:bg-red-950/40 dark:text-red-100';
  const VerdictIcon =
    assessment.verdict === 'CONFORME'
      ? CheckCircle2
      : assessment.verdict === 'REQUER_REVISAO'
        ? AlertTriangle
        : ShieldAlert;

  return (
    <div className={`flex flex-wrap items-center gap-4 rounded-2xl border p-4 ${tone}`} data-testid="validation-verdict">
      <ScoreRing score={assessment.score} verdict={assessment.verdict} />
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2 text-base font-semibold">
          <VerdictIcon className="size-4 shrink-0" aria-hidden="true" />
          <span>{assessment.verdict_label}</span>
          <span className="text-xs font-medium opacity-75">({assessment.score}/100)</span>
        </div>
        <p className="mt-1 text-xs leading-relaxed opacity-90">{assessment.needs_compliance_summary}</p>
      </div>
    </div>
  );
}

export function ValidationModal({ doc, onClose }: { doc: CompanyDocument; onClose: () => void }) {
  const [reviewType, setReviewType] = useState('auto');
  const [activeTab, setActiveTab] = useState<'frameworks' | 'findings' | 'references'>('frameworks');
  const [data, setData] = useState<ValidationResponse | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');

  const run = async (type: string) => {
    setBusy(true);
    setError('');
    try {
      setData(await companyApi.validate(doc.id, type));
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError'
          ? 'Não foi possível validar este documento. Confirme que está pronto para consulta.'
          : errMsg(e),
      );
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void run('auto');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doc.id]);

  const download = async (format: 'docx' | 'md' | 'pdf' | 'redline_docx') => {
    try {
      const blob = await companyApi.downloadValidationReport(doc.id, format);
      const ext = format === 'redline_docx' ? 'docx' : format;
      const prefix = format === 'redline_docx' ? 'redline_validacao' : 'validacao';
      saveBlob(blob, `${prefix}_${safeName(doc.name.replace(/\.[^.]+$/, ''))}.${ext}`);
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const applicableFrameworks =
    data?.compliance_assessment.frameworks.filter((f) => f.needs_compliance) ?? [];
  const notApplicableFrameworks =
    data?.compliance_assessment.frameworks.filter((f) => !f.needs_compliance) ?? [];

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[90vh] w-11/12 max-w-4xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="size-5 text-emerald-600" aria-hidden="true" />
            <span className="truncate">Validação &amp; Compliance — {doc.name}</span>
          </OGDialogTitle>
        </OGDialogHeader>

        <div className="border-border-light bg-surface-primary-alt flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-text-secondary font-medium">Perfil de análise:</span>
            <select
              aria-label="Tipo de revisão"
              value={reviewType}
              onChange={(e) => setReviewType(e.target.value)}
              className="border-border-light bg-surface-primary rounded-lg border px-2.5 py-1 text-xs"
            >
              <option value="auto">Deteção automática</option>
              <option value="contract">Contrato / Jurídico</option>
              <option value="compliance">Conformidade / Política</option>
              <option value="technical">Especificação técnica</option>
              <option value="regulatory">Regulamentar</option>
            </select>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void run(reviewType)}>
              <RefreshCw className="size-3.5" aria-hidden="true" />
              Reanalisar
            </Button>
          </div>
          {data && !busy && (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" onClick={() => void download('docx')}>
                <Download className="size-3.5" aria-hidden="true" />
                Parecer (.DOCX)
              </Button>
              <Button size="sm" variant="outline" onClick={() => void download('redline_docx')}>
                <GitCompare className="size-3.5" aria-hidden="true" />
                Redline Word
              </Button>
              <Button size="sm" variant="outline" onClick={() => void download('pdf')}>
                (.PDF)
              </Button>
              <Button size="sm" variant="outline" onClick={() => void download('md')}>
                (.MD)
              </Button>
            </div>
          )}
        </div>

        {busy && (
          <p role="status" className="flex items-center gap-2 py-6 text-sm">
            <Spinner className="size-4" /> A analisar documento e enquadramentos PT/UE…
          </p>
        )}
        {error && (
          <p role="alert" className="text-text-destructive text-sm">
            {error}
          </p>
        )}

        {data && !busy && (
          <div className="flex flex-col gap-4" data-testid="validation-result">
            <ComplianceBadge assessment={data.compliance_assessment} />

            {/* Clean Inner Tabs */}
            <div
              role="tablist"
              aria-label="Secções da validação"
              className="border-border-light flex flex-wrap gap-1 border-b pb-2"
            >
              {(
                [
                  { id: 'frameworks', label: `Enquadramentos PT/UE (${applicableFrameworks.length})` },
                  { id: 'findings', label: `Achados & Correções (${data.findings.length})` },
                  { id: 'references', label: `Base Legal PT/UE (${data.reference_links.length})` },
                ] as const
              ).map((tab) => (
                <Button
                  key={tab.id}
                  type="button"
                  role="tab"
                  size="sm"
                  aria-selected={activeTab === tab.id}
                  variant={activeTab === tab.id ? 'default' : 'ghost'}
                  onClick={() => setActiveTab(tab.id)}
                  className="h-8 px-3 text-xs"
                >
                  {tab.label}
                </Button>
              ))}
            </div>

            {activeTab === 'frameworks' && (
              <section className="flex flex-col gap-3">
                {applicableFrameworks.length === 0 ? (
                  <p className="text-text-secondary text-xs">
                    Nenhum enquadramento setorial específico acionado automaticamente neste texto.
                  </p>
                ) : (
                  <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                    {applicableFrameworks.map((fw) => {
                      const st = STATUS_STYLE[fw.status] ?? STATUS_STYLE.NAO_APLICAVEL;
                      return (
                        <div
                          key={fw.framework_id}
                          className="border-border-light bg-surface-primary flex flex-col gap-2 rounded-xl border p-3.5 text-xs shadow-sm"
                        >
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="text-sm font-semibold">{fw.name}</div>
                              <div className="text-text-secondary text-[11px]">{fw.authority}</div>
                            </div>
                            <span className={`shrink-0 rounded-full border px-2.5 py-0.5 text-[10px] font-semibold ${st.cls}`}>
                              {st.label}
                            </span>
                          </div>
                          {fw.triggers_found.length > 0 && (
                            <p className="text-text-secondary text-[11px]">
                              <strong>Sinais no texto:</strong> {fw.triggers_found.join(', ')}
                            </p>
                          )}
                          {fw.missing_controls.length > 0 ? (
                            <div className="border-border-light bg-surface-primary-alt rounded-lg border p-2">
                              <div className="mb-1 text-[11px] font-semibold">O que falta incluir:</div>
                              <ul className="list-disc space-y-0.5 pl-4 text-[11px]">
                                {fw.missing_controls.map((m) => (
                                  <li key={m}>{m}</li>
                                ))}
                              </ul>
                            </div>
                          ) : (
                            <p className="text-xs font-medium text-emerald-700 dark:text-emerald-300">
                              Controlos essenciais identificados no texto.
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
                {notApplicableFrameworks.length > 0 && (
                  <div className="border-border-light bg-surface-primary-alt flex flex-wrap items-center gap-1.5 rounded-xl border px-3 py-2 text-[11px]">
                    <span className="text-text-secondary font-medium">Sem impacto direto detetado:</span>
                    {notApplicableFrameworks.map((fw) => (
                      <span
                        key={fw.framework_id}
                        className="border-border-light bg-surface-primary text-text-secondary rounded-full border px-2 py-0.5"
                      >
                        {fw.name}
                      </span>
                    ))}
                  </div>
                )}
              </section>
            )}

            {activeTab === 'findings' && (
              <section className="flex flex-col gap-2.5">
                {data.findings.length === 0 ? (
                  <div className="border-border-light bg-surface-primary-alt rounded-xl border p-4 text-xs">
                    Nenhuma inconformidade objetiva detetada pelas regras atuais. Recomenda-se revisão humana final.
                  </div>
                ) : (
                  data.findings.map((f) => {
                    const sev = SEVERITY_LABEL[f.severity] ?? { label: f.severity, cls: 'bg-slate-100 text-slate-800' };
                    return (
                      <div
                        key={f.id}
                        className="border-border-light bg-surface-primary flex flex-col gap-2 rounded-xl border p-3.5 text-xs shadow-sm"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${sev.cls}`}>
                            {sev.label}
                          </span>
                          <strong className="text-sm">{f.section_reference}</strong>
                          <span className="text-text-secondary text-[11px]">
                            {CATEGORY_LABEL[f.category] ?? f.category}
                          </span>
                        </div>
                        {f.original_text && (
                          <div className="border-border-light bg-surface-primary-alt text-text-secondary rounded-lg border px-2.5 py-1.5 font-mono text-[11px]">
                            {f.original_text}
                          </div>
                        )}
                        <p className="leading-relaxed">{f.explanation}</p>
                        <div className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-100">
                          <strong>Correção proposta:</strong> {f.proposed_correction}
                        </div>
                      </div>
                    );
                  })
                )}
              </section>
            )}

            {activeTab === 'references' && (
              <section className="flex flex-col gap-2">
                {data.reference_links.length === 0 ? (
                  <p className="text-text-secondary text-xs">
                    Sem correspondências diretas indexadas na Base Legal PT/UE para este documento.
                  </p>
                ) : (
                  data.reference_links.map((r) => (
                    <div
                      key={r.id}
                      className="border-border-light bg-surface-primary rounded-xl border p-3 text-xs shadow-sm"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <Scale className="size-3.5 text-amber-600" aria-hidden="true" />
                        <strong className="text-sm">{r.name}</strong>
                        {r.classification && (
                          <span className="border-border-light bg-surface-primary-alt rounded-full border px-2 py-0.5 text-[10px] font-medium">
                            {humanizeClassification(r.classification)}
                          </span>
                        )}
                        {r.page != null && (
                          <span className="text-text-secondary text-[11px]">Pág. {r.page}</span>
                        )}
                      </div>
                      <p className="text-text-secondary mt-1.5 leading-relaxed">{r.excerpt}</p>
                    </div>
                  ))
                )}
              </section>
            )}

            <p className="text-text-secondary border-border-light border-t pt-2 text-[11px]">
              {data.job.disclaimer}
            </p>
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}

function FormattedDraftPaper({ content }: { content: string }) {
  const lines = content.split('\n');
  return (
    <div className="space-y-2 text-xs leading-relaxed">
      {lines.map((raw, idx) => {
        const line = raw.trimEnd();
        if (!line.trim()) return <div key={idx} className="h-1" />;
        if (line.startsWith('# ')) {
          return <h3 key={idx} className="text-base font-bold tracking-tight">{line.slice(2)}</h3>;
        }
        if (line.startsWith('## ')) {
          return <h4 key={idx} className="mt-3 border-b pb-1 text-sm font-semibold">{line.slice(3)}</h4>;
        }
        if (line.startsWith('### ')) {
          return <h5 key={idx} className="mt-2 text-xs font-semibold uppercase tracking-wide">{line.slice(4)}</h5>;
        }
        if (line.startsWith('> ')) {
          return (
            <blockquote key={idx} className="border-l-2 border-indigo-400 pl-3 italic opacity-85">
              {line.slice(2).replace(/^\*|\*$/g, '')}
            </blockquote>
          );
        }
        if (line.trimStart().startsWith('- ')) {
          return (
            <div key={idx} className="flex gap-2 pl-2">
              <span aria-hidden="true">•</span>
              <span>{line.trimStart().slice(2).replace(/\*\*/g, '')}</span>
            </div>
          );
        }
        return <p key={idx}>{line.replace(/\*\*/g, '')}</p>;
      })}
    </div>
  );
}

export function DocumentStudioModal({
  canManage,
  onClose,
  onSaved,
}: {
  canManage: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [templates, setTemplates] = useState<DocumentTemplate[]>([]);
  const [frameworks, setFrameworks] = useState<StudioFramework[]>([]);
  const [templateId, setTemplateId] = useState('');
  const [selectedFw, setSelectedFw] = useState<string[]>([]);
  const [title, setTitle] = useState('');
  const [company, setCompany] = useState('');
  const [counterparty, setCounterparty] = useState('');
  const [objective, setObjective] = useState('');
  const [duration, setDuration] = useState('');
  const [notes, setNotes] = useState('');
  const [useAi, setUseAi] = useState(false);
  const [editingText, setEditingText] = useState(false);
  const [editedContent, setEditedContent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [draft, setDraft] = useState<GenerateDraftResponse | null>(null);

  useEffect(() => {
    companyApi
      .templates()
      .then((c) => {
        setTemplates(c.templates);
        setFrameworks(c.frameworks);
        if (c.templates[0]) {
          setTemplateId(c.templates[0].id);
          setSelectedFw(c.templates[0].default_frameworks);
        }
      })
      .catch((e) => setError(errMsg(e)));
  }, []);

  const pickTemplate = (id: string) => {
    setTemplateId(id);
    const t = templates.find((x) => x.id === id);
    if (t) setSelectedFw(t.default_frameworks);
  };

  const generate = async (save?: 'personal' | 'corporate') => {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const res = await companyApi.generateDraft({
        template_id: templateId,
        title,
        company_name: company,
        counterparty,
        objective,
        duration_or_value: duration,
        extra_notes: notes,
        frameworks: selectedFw,
        use_ai: useAi,
        save_scope: save,
      });
      setDraft(res);
      setEditedContent(res.content);
      if (save) {
        setMessage(
          save === 'personal'
            ? 'Guardado em Meus Documentos. Será indexado automaticamente.'
            : 'Guardado na Base Corporativa. Será indexado automaticamente.',
        );
        onSaved();
      }
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError'
          ? 'Não foi possível gerar/guardar o documento. Verifique os dados e as permissões.'
          : errMsg(e),
      );
    } finally {
      setBusy(false);
    }
  };

  const activeContent = editedContent || draft?.content || '';

  const saveDraft = async (save: 'personal' | 'corporate') => {
    if (!draft) return;
    setBusy(true);
    setError('');
    setMessage('');
    try {
      const res = await companyApi.generateDraft({
        template_id: draft.template_id,
        title: title || draft.title,
        company_name: company,
        counterparty,
        objective,
        duration_or_value: duration,
        extra_notes: notes,
        frameworks: selectedFw,
        use_ai: false,
        edited_content: activeContent,
        save_scope: save,
      });
      setDraft(res);
      setEditedContent(res.content);
      setMessage(
        save === 'personal'
          ? 'Texto exato guardado em Meus Documentos. Será indexado automaticamente.'
          : 'Texto exato guardado na Base Corporativa. Será indexado automaticamente.',
      );
      onSaved();
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError'
          ? 'Não foi possível guardar o documento. Verifique os dados e as permissões.'
          : errMsg(e),
      );
    } finally {
      setBusy(false);
    }
  };

  const downloadDocx = async () => {
    if (!draft) return;
    try {
      const blob = await companyApi.exportDocx(draft.title, activeContent);
      saveBlob(blob, draft.suggested_docx_filename);
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const downloadPdf = async () => {
    if (!draft) return;
    try {
      const blob = await companyApi.exportPdf(draft.title, activeContent);
      saveBlob(blob, draft.suggested_filename.replace(/\.md$/i, '.pdf'));
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const downloadMd = () => {
    if (!draft) return;
    saveBlob(new Blob([activeContent], { type: 'text/markdown;charset=utf-8' }), draft.suggested_filename);
  };

  const field =
    'border-border-light bg-surface-primary focus:border-indigo-500 w-full rounded-lg border px-3 py-2 text-xs outline-none';

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[92vh] w-11/12 max-w-6xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <FileText className="size-5 text-indigo-600" aria-hidden="true" />
            Criar Documento com Compliance
          </OGDialogTitle>
        </OGDialogHeader>
        {error && (
          <p role="alert" className="text-text-destructive text-sm">
            {error}
          </p>
        )}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          {/* Left: Guided Form */}
          <div className="flex flex-col gap-3 text-xs lg:col-span-5">
            <label className="flex flex-col gap-1 font-medium">
              Modelo PT/UE
              <select
                aria-label="Modelo de documento"
                className={field}
                value={templateId}
                onChange={(e) => pickTemplate(e.target.value)}
              >
                {templates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.title}
                  </option>
                ))}
              </select>
            </label>
            {templates.find((t) => t.id === templateId)?.description && (
              <p className="border-border-light bg-surface-primary-alt text-text-secondary rounded-lg border px-3 py-2 text-[11px] leading-relaxed">
                {templates.find((t) => t.id === templateId)?.description}
              </p>
            )}
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <input
                aria-label="Empresa"
                className={field}
                placeholder="Nome da sua empresa"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
              />
              <input
                aria-label="Contraparte"
                className={field}
                placeholder="Contraparte / responsável"
                value={counterparty}
                onChange={(e) => setCounterparty(e.target.value)}
              />
            </div>
            <input
              aria-label="Título"
              className={field}
              placeholder="Título personalizado (opcional)"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <textarea
              aria-label="Objetivo"
              className={field}
              rows={2}
              placeholder="Objetivo / âmbito do documento"
              value={objective}
              onChange={(e) => setObjective(e.target.value)}
            />
            <input
              aria-label="Duração ou valor"
              className={field}
              placeholder="Duração, SLA ou valor contratual (opcional)"
              value={duration}
              onChange={(e) => setDuration(e.target.value)}
            />
            <textarea
              aria-label="Notas"
              className={field}
              rows={2}
              placeholder="Notas ou exigências específicas"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
            <fieldset className="border-border-light rounded-xl border p-2.5">
              <legend className="px-1 text-[11px] font-semibold">Cláusulas de compliance a incluir</legend>
              <div className="flex flex-wrap gap-1.5">
                {frameworks.map((fw) => {
                  const checked = selectedFw.includes(fw.id);
                  return (
                    <label
                      key={fw.id}
                      className={`flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                        checked
                          ? 'border-indigo-400 bg-indigo-50 text-indigo-800 dark:border-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-200'
                          : 'border-border-light bg-surface-primary text-text-secondary'
                      }`}
                    >
                      <input
                        type="checkbox"
                        className="sr-only"
                        checked={checked}
                        onChange={(e) =>
                          setSelectedFw((prev) =>
                            e.target.checked ? [...prev, fw.id] : prev.filter((x) => x !== fw.id),
                          )
                        }
                      />
                      <span>{fw.name}</span>
                    </label>
                  );
                })}
              </div>
            </fieldset>
            <label className="text-text-secondary flex items-center gap-2 text-[11px]">
              <input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} />
              <Sparkles className="size-3.5 text-indigo-500" aria-hidden="true" />
              Refinar redação com IA local (pode demorar mais alguns segundos)
            </label>
            <Button
              disabled={busy || !templateId}
              onClick={() => void generate()}
              className="bg-indigo-600 text-white hover:bg-indigo-700 dark:bg-indigo-600 dark:hover:bg-indigo-500"
            >
              {busy && <Spinner className="size-4" />} Gerar rascunho
            </Button>
          </div>

          {/* Right: Paper Preview & Actions */}
          <div className="flex min-h-[340px] flex-col gap-3 lg:col-span-7">
            {draft ? (
              <>
                <div className="border-border-light bg-surface-primary-alt flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2">
                  <div className="flex items-center gap-2">
                    <Button size="sm" onClick={() => void downloadDocx()}>
                      <Download className="size-3.5" aria-hidden="true" />
                      Baixar Word (.DOCX)
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => void downloadPdf()}>
                      PDF
                    </Button>
                    <Button size="sm" variant="outline" onClick={downloadMd}>
                      Markdown
                    </Button>
                  </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setEditingText((v) => !v)}
                      >
                        {editingText ? <Eye className="size-3.5" /> : <Edit3 className="size-3.5" />}
                        {editingText ? 'Pré-visualizar' : 'Editar texto'}
                      </Button>
                      <Button size="sm" variant="outline" disabled={busy} onClick={() => void saveDraft('personal')}>
                        Guardar em Meus Documentos
                      </Button>
                      {canManage && (
                        <Button size="sm" variant="outline" disabled={busy} onClick={() => void saveDraft('corporate')}>
                          Guardar na Base Corporativa
                        </Button>
                      )}
                  </div>
                </div>
                {message && <p role="status" className="text-xs font-medium text-emerald-700">{message}</p>}
                {editingText ? (
                  <textarea
                    aria-label="Editar texto do rascunho"
                    value={activeContent}
                    onChange={(e) => setEditedContent(e.target.value)}
                    className="border-border-light bg-surface-primary min-h-[50vh] w-full flex-1 rounded-xl border p-4 font-mono text-xs outline-none"
                  />
                ) : (
                  <div
                    data-testid="draft-preview"
                    className="border-border-light bg-surface-primary max-h-[54vh] flex-1 overflow-auto rounded-xl border p-5 shadow-inner"
                  >
                    <FormattedDraftPaper content={activeContent} />
                  </div>
                )}
                <p className="text-text-secondary text-[11px]">{draft.disclaimer}</p>
              </>
            ) : (
              <div className="border-border-light bg-surface-primary-alt flex h-full min-h-[280px] flex-col items-center justify-center rounded-2xl border border-dashed p-6 text-center">
                <BookOpen className="text-text-secondary mb-2 size-8 opacity-60" aria-hidden="true" />
                <p className="text-sm font-medium">Pré-visualização do documento</p>
                <p className="text-text-secondary mt-1 max-w-sm text-xs leading-relaxed">
                  Escolha o modelo à esquerda, preencha as informações principais e clique em{' '}
                  <strong>Gerar rascunho</strong> para obter um documento pronto a editar e exportar para Word (.DOCX).
                </p>
              </div>
            )}
          </div>
        </div>
      </OGDialogContent>
    </OGDialog>
  );
}

function buildComparisonMarkdown(out: CompareResponse): string {
  const esc = (txt: string) => txt.replace(/\|/g, '/').replace(/\s+/g, ' ').trim();
  const lines: string[] = [
    `# Relatório Comparativo de Documentos`,
    '',
    `- **Documento A:** ${out.left.name}`,
    `- **Documento B:** ${out.right.name}`,
    '',
    `> *${out.disclaimer}*`,
    '',
    '## 1. Diferenças Estruturais Identificadas',
    '',
  ];
  if (out.identical_text) {
    lines.push('Os dois documentos possuem exatamente o mesmo conteúdo textual.', '');
  } else if (out.differences.length === 0) {
    lines.push('Sem diferenças estruturais em referências legais, valores monetários ou datas.', '');
  } else {
    lines.push('| Dimensão | Apenas no Documento A | Apenas no Documento B |', '|---|---|---|');
    for (const d of out.differences) {
      const dim = DIMENSION_LABEL[d.dimension] ?? d.dimension;
      const leftVal = d.only_in_left.length ? d.only_in_left.map(esc).join('; ') : 'Nenhum';
      const rightVal = d.only_in_right.length ? d.only_in_right.map(esc).join('; ') : 'Nenhum';
      lines.push(`| ${dim} | ${leftVal} | ${rightVal} |`);
    }
    lines.push('');
  }
  if (out.shared_references.length > 0) {
    lines.push('## 2. Referências Normativas em Comum', '');
    out.shared_references.forEach((r) => lines.push(`- ${r}`));
    lines.push('');
  }
  lines.push(
    '## 3. Registo de Aprovação Humana',
    '',
    '| Responsável | Decisão | Data | Observações |',
    '|---|---|---|---|',
    '| | [ ] Aceitar Versão B  [ ] Manter A  [ ] Negociar | ____/____/202__ | |',
    '',
  );
  return lines.join('\n');
}

export function XrayModal({
  doc,
  onClose,
  onOpenValidate,
}: {
  doc: CompanyDocument;
  onClose: () => void;
  onOpenValidate: (doc: CompanyDocument) => void;
}) {
  const [data, setData] = useState<DocumentXrayResponse | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError('');
    void companyApi
      .xray(doc.id, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setData(res);
        }
      })
      .catch((e) => {
        if ((e as { name?: string })?.name === 'AbortError') {
          return;
        }
        setError('Não foi possível gerar o Raio-X deste documento.');
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setBusy(false);
        }
      });
    return () => controller.abort();
  }, [doc.id]);

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[90vh] w-11/12 max-w-4xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <ScanSearch className="size-5 text-amber-600" aria-hidden="true" />
            <span className="truncate">Raio-X Automático — {doc.name}</span>
          </OGDialogTitle>
        </OGDialogHeader>
        {busy && (
          <p role="status" className="flex items-center gap-2 py-6 text-sm">
            <Spinner className="size-4" /> A extrair prazos, valores, partes e normas…
          </p>
        )}
        {error && (
          <p role="alert" className="text-text-destructive text-sm">
            {error}
          </p>
        )}
        {data && !busy && (
          <div className="flex flex-col gap-4 text-xs" data-testid="xray-result">
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                <div className="text-text-secondary text-[11px] font-medium">Dimensão</div>
                <div className="mt-0.5 text-base font-bold tabular-nums">
                  {data.page_count} pág. · {data.word_count} pal.
                </div>
              </div>
              <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                <div className="text-text-secondary text-[11px] font-medium">Prazos / Datas</div>
                <div className="mt-0.5 text-base font-bold tabular-nums">
                  {data.deadlines.length + data.dates.length} detetados
                </div>
              </div>
              <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                <div className="text-text-secondary text-[11px] font-medium">Valores (€)</div>
                <div className="mt-0.5 text-base font-bold tabular-nums">
                  {data.values.length} referência(s)
                </div>
              </div>
              <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                <div className="text-text-secondary text-[11px] font-medium">Score Base PT/UE</div>
                <div className="mt-0.5 text-base font-bold text-emerald-700 tabular-nums dark:text-emerald-300">
                  {data.compliance_summary.score}/100 ({data.compliance_summary.applicable_count} normas)
                </div>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="border-border-light bg-surface-primary rounded-xl border border-t-[3px] border-t-amber-500 p-3.5 shadow-xs">
                <div className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
                  <CalendarClock className="size-4 text-amber-600" aria-hidden="true" />
                  Datas &amp; Prazos Críticos
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {[...data.dates, ...data.deadlines].length === 0 ? (
                    <span className="text-text-secondary italic">Sem datas ou prazos explícitos.</span>
                  ) : (
                    [...data.dates, ...data.deadlines].map((item) => (
                      <span
                        key={item}
                        className="rounded-md bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-900 dark:bg-amber-950/50 dark:text-amber-200"
                      >
                        {item}
                      </span>
                    ))
                  )}
                </div>
              </div>

              <div className="border-border-light bg-surface-primary rounded-xl border border-t-[3px] border-t-emerald-600 p-3.5 shadow-xs">
                <div className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
                  <Coins className="size-4 text-emerald-600" aria-hidden="true" />
                  Valores Monetários
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {data.values.length === 0 ? (
                    <span className="text-text-secondary italic">Sem montantes monetários detetados.</span>
                  ) : (
                    data.values.map((val) => (
                      <span
                        key={val}
                        className="rounded-md bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-200"
                      >
                        {val}
                      </span>
                    ))
                  )}
                </div>
              </div>

              <div className="border-border-light bg-surface-primary rounded-xl border border-t-[3px] border-t-indigo-600 p-3.5 shadow-xs">
                <div className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
                  <Users2 className="size-4 text-indigo-600" aria-hidden="true" />
                  Partes &amp; Entidades
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {data.parties.length === 0 ? (
                    <span className="text-text-secondary italic">Sem entidades nominadas explicitamente.</span>
                  ) : (
                    data.parties.map((p) => (
                      <span
                        key={p}
                        className="rounded-md bg-indigo-50 px-2 py-0.5 text-[11px] font-medium text-indigo-900 dark:bg-indigo-950/50 dark:text-indigo-200"
                      >
                        {p}
                      </span>
                    ))
                  )}
                </div>
              </div>

              <div className="border-border-light bg-surface-primary rounded-xl border border-t-[3px] border-t-teal-600 p-3.5 shadow-xs">
                <div className="mb-2 flex items-center gap-1.5 text-sm font-semibold">
                  <Scale className="size-4 text-teal-600" aria-hidden="true" />
                  Normas &amp; Referências Legais
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {data.references.length === 0 && data.compliance_summary.applicable_frameworks.length === 0 ? (
                    <span className="text-text-secondary italic">Sem diplomas legais citados.</span>
                  ) : (
                    <>
                      {data.compliance_summary.applicable_frameworks.map((fw) => (
                        <span
                          key={fw.framework_id}
                          className="rounded-md bg-teal-50 px-2 py-0.5 text-[11px] font-semibold text-teal-900 dark:bg-teal-950/50 dark:text-teal-200"
                        >
                          {fw.name}
                        </span>
                      ))}
                      {data.references.map((r) => (
                        <span
                          key={r}
                          className="border-border-light bg-surface-primary-alt rounded-md border px-2 py-0.5 text-[11px]"
                        >
                          {r}
                        </span>
                      ))}
                    </>
                  )}
                </div>
              </div>
            </div>

            {data.obligations.length > 0 && (
              <div className="border-border-light bg-surface-primary rounded-xl border p-3.5 shadow-xs">
                <div className="mb-1.5 text-sm font-semibold">Obrigações Principais Detetadas</div>
                <ul className="list-disc space-y-1 pl-4 leading-relaxed">
                  {data.obligations.map((ob) => (
                    <li key={ob}>{ob}</li>
                  ))}
                </ul>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <p className="text-text-secondary max-w-lg text-[11px]">{data.disclaimer}</p>
              <div className="flex items-center gap-2">
                <Button variant="outline" size="sm" onClick={onClose}>
                  Fechar
                </Button>
                <Button
                  size="sm"
                  onClick={() => {
                    onClose();
                    onOpenValidate(doc);
                  }}
                >
                  <ShieldCheck className="size-4" aria-hidden="true" />
                  Validar Compliance completo
                </Button>
              </div>
            </div>
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}

export function CompareModal({ docs, onClose }: { docs: CompanyDocument[]; onClose: () => void }) {
  const ready = docs.filter((d) => d.status === 'ready');
  const [left, setLeft] = useState(ready[0]?.id ?? '');
  const [right, setRight] = useState(ready[1]?.id ?? ready[0]?.id ?? '');
  const [busy, setBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [error, setError] = useState('');
  const [out, setOut] = useState<CompareResponse | null>(null);

  const run = async () => {
    setBusy(true);
    setError('');
    try {
      setOut(await companyApi.compare(left, right));
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError' ? 'Não foi possível comparar estes documentos.' : errMsg(e),
      );
    } finally {
      setBusy(false);
    }
  };

  const exportCompareDocx = async () => {
    if (!out) {
      return;
    }
    setExporting(true);
    setError('');
    try {
      const md = buildComparisonMarkdown(out);
      const blob = await companyApi.exportDocx(
        `Comparação — ${out.left.name} vs ${out.right.name}`,
        md,
      );
      saveBlob(blob, `comparacao_${safeName(out.left.name)}_vs_${safeName(out.right.name)}.docx`);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setExporting(false);
    }
  };

  const exportCompareRedline = async () => {
    if (!out) {
      return;
    }
    setExporting(true);
    setError('');
    try {
      const blob = await companyApi.compareRedlineDocx(left, right);
      saveBlob(blob, `redline_${safeName(out.left.name)}_vs_${safeName(out.right.name)}.docx`);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setExporting(false);
    }
  };

  const sel = 'border-border-light bg-surface-primary rounded-lg border px-2.5 py-1.5 text-xs flex-1 min-w-[180px]';
  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[90vh] w-11/12 max-w-3xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <GitCompare className="size-5 text-indigo-600" aria-hidden="true" />
            Comparar documentos
          </OGDialogTitle>
        </OGDialogHeader>
        {ready.length < 2 ? (
          <p className="text-sm">São necessários pelo menos 2 documentos prontos para comparar.</p>
        ) : (
          <div className="border-border-light bg-surface-primary-alt flex flex-wrap items-center gap-2 rounded-xl border p-3">
            <select aria-label="Documento A" className={sel} value={left} onChange={(e) => setLeft(e.target.value)}>
              {ready.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            <span className="text-text-secondary text-xs font-semibold">vs</span>
            <select aria-label="Documento B" className={sel} value={right} onChange={(e) => setRight(e.target.value)}>
              {ready.map((d) => (
                <option key={d.id} value={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
            <Button size="sm" disabled={busy || !left || !right || left === right} onClick={() => void run()}>
              {busy && <Spinner className="size-4" />} Comparar
            </Button>
          </div>
        )}
        {error && (
          <p role="alert" className="text-text-destructive text-sm">
            {error}
          </p>
        )}
        {out && (
          <div className="flex flex-col gap-3 text-xs" data-testid="compare-result">
            <div className="flex flex-wrap justify-end gap-2">
              <Button size="sm" variant="outline" disabled={exporting} onClick={() => void exportCompareRedline()}>
                {exporting ? <Spinner className="size-3.5" /> : <GitCompare className="size-3.5" aria-hidden="true" />}
                Redline Word (Alterações Registadas)
              </Button>
              <Button size="sm" disabled={exporting} onClick={() => void exportCompareDocx()}>
                {exporting ? <Spinner className="size-3.5" /> : <Download className="size-3.5" aria-hidden="true" />}
                Exportar Comparação (.DOCX)
              </Button>
            </div>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {[
                { label: 'Documento A', side: out.left },
                { label: 'Documento B', side: out.right },
              ].map(({ label, side }) => (
                <div key={side.id} className="border-border-light bg-surface-primary rounded-xl border p-3 shadow-sm">
                  <div className="text-text-secondary text-[10px] font-semibold uppercase">{label}</div>
                  <div className="mt-0.5 truncate text-sm font-semibold">{side.name}</div>
                  {side.compliance && (
                    <div className="mt-1.5 flex items-center gap-2">
                      <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200">
                        {side.compliance.score}/100
                      </span>
                      <span className="text-text-secondary">{side.compliance.verdict_label}</span>
                    </div>
                  )}
                </div>
              ))}
            </div>
            {out.identical_text ? (
              <p className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 font-medium text-emerald-900">
                Os dois documentos têm exatamente o mesmo conteúdo textual.
              </p>
            ) : out.differences.length === 0 ? (
              <p className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                Sem diferenças estruturais em referências legais, valores monetários ou datas.
              </p>
            ) : (
              <div className="flex flex-col gap-2">
                {out.differences.map((d) => (
                  <div key={d.dimension} className="border-border-light bg-surface-primary rounded-xl border p-3 shadow-sm">
                    <div className="text-sm font-semibold">{DIMENSION_LABEL[d.dimension] ?? d.dimension}</div>
                    <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <div>
                        <span className="text-text-secondary block text-[11px] font-medium">Apenas em A:</span>
                        <div className="mt-1 flex flex-wrap gap-1">
                          {d.only_in_left.length ? (
                            d.only_in_left.map((v) => (
                              <span key={v} className="rounded bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-900 dark:bg-amber-950/50 dark:text-amber-200">
                                {v}
                              </span>
                            ))
                          ) : (
                            <span className="text-text-secondary italic">Nenhum</span>
                          )}
                        </div>
                      </div>
                      <div>
                        <span className="text-text-secondary block text-[11px] font-medium">Apenas em B:</span>
                        <div className="mt-1 flex flex-wrap gap-1">
                          {d.only_in_right.length ? (
                            d.only_in_right.map((v) => (
                              <span key={v} className="rounded bg-indigo-50 px-1.5 py-0.5 text-[11px] text-indigo-900 dark:bg-indigo-950/50 dark:text-indigo-200">
                                {v}
                              </span>
                            ))
                          ) : (
                            <span className="text-text-secondary italic">Nenhum</span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            )}
            {out.shared_references.length > 0 && (
              <div className="border-border-light bg-surface-primary-alt flex flex-wrap items-center gap-1.5 rounded-xl border p-2.5 text-[11px]">
                <span className="font-semibold">Referências comuns:</span>
                {out.shared_references.map((r) => (
                  <span key={r} className="border-border-light bg-surface-primary rounded-full border px-2 py-0.5">
                    {r}
                  </span>
                ))}
              </div>
            )}
            {!out.identical_text && out.clause_diffs && out.clause_diffs.some((d) => d.type !== 'equal') && (
              <div className="border-border-light bg-surface-primary flex flex-col gap-2 rounded-xl border p-3 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-sm font-semibold">Diff Cláusula-a-Cláusula</span>
                  {out.diff_summary && (
                    <span className="text-text-secondary text-[11px]">
                      +{out.diff_summary.added} adicionada(s) · ~{out.diff_summary.modified} alterada(s) · -{out.diff_summary.removed} removida(s)
                    </span>
                  )}
                </div>
                <div className="flex max-h-64 flex-col gap-1.5 overflow-y-auto">
                  {out.clause_diffs
                    .filter((c) => c.type !== 'equal')
                    .map((c) => (
                      <div
                        key={c.index}
                        className={
                          c.type === 'added'
                            ? 'rounded-lg border border-emerald-200 bg-emerald-50/70 p-2 text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-100'
                            : c.type === 'removed'
                              ? 'rounded-lg border border-red-200 bg-red-50/70 p-2 text-red-950 dark:border-red-900 dark:bg-red-950/30 dark:text-red-100'
                              : 'rounded-lg border border-amber-200 bg-amber-50/70 p-2 text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100'
                        }
                      >
                        <div className="mb-1 text-[10px] font-semibold uppercase">
                          {c.type === 'added' ? 'Adicionada' : c.type === 'removed' ? 'Removida' : 'Modificada'}
                        </div>
                        {c.left_text && (
                          <div className="font-mono text-[11px] line-through opacity-80">{c.left_text}</div>
                        )}
                        {c.right_text && <div className="mt-0.5 font-mono text-[11px]">{c.right_text}</div>}
                      </div>
                    ))}
                </div>
              </div>
            )}
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}

export function DocumentEditorModal({
  doc,
  onClose,
  onSaved,
}: {
  doc: CompanyDocument;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [loaded, setLoaded] = useState<DocumentContentResponse | null>(null);
  const [content, setContent] = useState('');
  const [changeNote, setChangeNote] = useState('');
  const [versions, setVersions] = useState<DocumentVersionInfo[]>([]);
  const [preview, setPreview] = useState(false);
  const [busy, setBusy] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError('');
    void companyApi
      .getContent(doc.id, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setLoaded(res);
          setContent(res.content);
          setVersions(res.versions);
        }
      })
      .catch((e) => {
        if ((e as { name?: string })?.name === 'AbortError') return;
        setError('Não foi possível abrir o conteúdo deste documento.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [doc.id]);

  const saveNewVersion = async () => {
    setSaving(true);
    setError('');
    setMessage('');
    try {
      const res = await companyApi.updateContent(doc.id, content, changeNote);
      setVersions(res.versions);
      setLoaded((prev) => (prev ? { ...prev, version_number: res.version_number, content } : prev));
      setChangeNote('');
      setMessage(`Nova versão v${res.version_number} guardada e colocada em reindexação.`);
      onSaved();
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError'
          ? 'Não foi possível guardar a nova versão. Verifique permissões ou conteúdo duplicado.'
          : errMsg(e),
      );
    } finally {
      setSaving(false);
    }
  };

  const restore = async (versionNumber: number) => {
    setSaving(true);
    setError('');
    setMessage('');
    try {
      const res = await companyApi.restoreVersion(doc.id, versionNumber);
      setVersions(res.versions);
      const refreshed = await companyApi.getContent(doc.id);
      setLoaded(refreshed);
      setContent(refreshed.content);
      setMessage(`Versão v${versionNumber} restaurada como v${res.version_number}.`);
      onSaved();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setSaving(false);
    }
  };

  const exportEdited = async (fmt: 'docx' | 'pdf') => {
    try {
      const base = doc.name.replace(/\.[^.]+$/, '');
      const blob =
        fmt === 'pdf'
          ? await companyApi.exportPdf(base, content)
          : await companyApi.exportDocx(base, content);
      saveBlob(blob, `${safeName(base)}.${fmt}`);
    } catch (e) {
      setError(errMsg(e));
    }
  };

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[92vh] w-11/12 max-w-6xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex flex-wrap items-center gap-2 text-base">
            <Edit3 className="size-5 text-indigo-600" aria-hidden="true" />
            <span className="truncate">Editor &amp; Versões — {doc.name}</span>
            {loaded && (
              <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] font-semibold text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200">
                v{loaded.version_number}
              </span>
            )}
          </OGDialogTitle>
        </OGDialogHeader>
        {busy ? (
          <p role="status" className="flex items-center gap-2 py-6 text-sm">
            <Spinner className="size-4" /> A carregar documento e histórico…
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <div className="flex flex-col gap-2 lg:col-span-8">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Button size="sm" variant="outline" onClick={() => setPreview((v) => !v)}>
                    {preview ? <Edit3 className="size-3.5" /> : <Eye className="size-3.5" />}
                    {preview ? 'Editar texto' : 'Pré-visualizar'}
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => void exportEdited('docx')}>
                    <Download className="size-3.5" /> DOCX
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => void exportEdited('pdf')}>
                    PDF
                  </Button>
                </div>
                {loaded?.editable && (
                  <Button size="sm" disabled={saving || !content.trim()} onClick={() => void saveNewVersion()}>
                    {saving ? <Spinner className="size-3.5" /> : <Save className="size-3.5" />}
                    Guardar nova versão
                  </Button>
                )}
              </div>
              {loaded?.editable && (
                <input
                  type="text"
                  aria-label="Nota da alteração"
                  placeholder="Nota opcional desta versão (ex.: Atualiza prazo para 45 dias)…"
                  value={changeNote}
                  onChange={(e) => setChangeNote(e.target.value)}
                  className="border-border-light bg-surface-primary rounded-lg border px-3 py-1.5 text-xs outline-none"
                />
              )}
              {error && (
                <p role="alert" className="text-text-destructive text-xs">
                  {error}
                </p>
              )}
              {message && (
                <p role="status" className="text-xs font-medium text-emerald-700">
                  {message}
                </p>
              )}
              {preview ? (
                <div className="border-border-light bg-surface-primary max-h-[54vh] overflow-auto rounded-xl border p-5 shadow-inner">
                  <FormattedDraftPaper content={content} />
                </div>
              ) : (
                <textarea
                  aria-label="Conteúdo do documento"
                  readOnly={!loaded?.editable}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  className="border-border-light bg-surface-primary min-h-[50vh] w-full rounded-xl border p-4 font-mono text-xs outline-none"
                />
              )}
            </div>
            <aside className="border-border-light bg-surface-primary-alt flex flex-col gap-2 rounded-xl border p-3 text-xs lg:col-span-4">
              <div className="flex items-center gap-1.5 text-sm font-semibold">
                <History className="size-4 text-indigo-600" aria-hidden="true" />
                Histórico de Versões
              </div>
              {versions.length === 0 ? (
                <p className="text-text-secondary">
                  Ainda sem revisões anteriores — a primeira edição cria automaticamente cópia de segurança da v1.
                </p>
              ) : (
                <ul className="flex max-h-[50vh] flex-col gap-2 overflow-y-auto">
                  {versions.map((v) => {
                    const isCurrent = loaded?.version_number === v.version_number;
                    return (
                      <li
                        key={v.id}
                        className="border-border-light bg-surface-primary flex flex-col gap-1 rounded-lg border p-2.5"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold">
                            v{v.version_number}{' '}
                            {isCurrent && (
                              <span className="ml-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] text-emerald-700">
                                Atual
                              </span>
                            )}
                          </span>
                          <span className="text-text-secondary text-[10px]">
                            {Math.max(1, Math.round(v.size / 1024))} KB
                          </span>
                        </div>
                        {v.change_note && <p className="text-text-secondary text-[11px]">{v.change_note}</p>}
                        <div className="text-text-secondary text-[10px]">
                          {new Date(v.created_at).toLocaleString('pt-PT')}
                        </div>
                        {loaded?.editable && !isCurrent && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={saving}
                            onClick={() => void restore(v.version_number)}
                            className="mt-1 h-7 text-[11px]"
                          >
                            <RotateCcw className="size-3" /> Restaurar v{v.version_number}
                          </Button>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </aside>
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}

export function ClientTemplateModal({
  doc,
  canManage,
  onClose,
  onSaved,
}: {
  doc: CompanyDocument;
  canManage: boolean;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [placeholders, setPlaceholders] = useState<string[]>([]);
  const [values, setValues] = useState<Record<string, string>>({});
  const [outputName, setOutputName] = useState(
    `${doc.name.replace(/\.docx$/i, '')}_preenchido.docx`,
  );
  const [busy, setBusy] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setError('');
    void companyApi
      .getPlaceholders(doc.id, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setPlaceholders(res.placeholders);
          const init: Record<string, string> = {};
          res.placeholders.forEach((p) => {
            init[p] = '';
          });
          setValues(init);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError('Não foi possível ler os campos deste ficheiro .docx.');
      })
      .finally(() => {
        if (!controller.signal.aborted) setBusy(false);
      });
    return () => controller.abort();
  }, [doc.id]);

  const downloadFilled = async () => {
    setSubmitting(true);
    setError('');
    try {
      const blob = await companyApi.fillTemplateBlob(doc.id, values, outputName);
      saveBlob(blob, safeName(outputName));
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setSubmitting(false);
    }
  };

  const saveFilled = async (scope: 'personal' | 'corporate') => {
    setSubmitting(true);
    setError('');
    setMessage('');
    try {
      await companyApi.fillTemplateSave(doc.id, values, scope, outputName);
      setMessage(
        scope === 'personal'
          ? 'Documento preenchido guardado em Meus Documentos.'
          : 'Documento preenchido guardado na Base Corporativa.',
      );
      onSaved();
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[90vh] w-11/12 max-w-2xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <FileText className="size-5 text-indigo-600" aria-hidden="true" />
            <span className="truncate">Preencher Modelo Word — {doc.name}</span>
          </OGDialogTitle>
        </OGDialogHeader>
        {busy ? (
          <p role="status" className="flex items-center gap-2 py-6 text-sm">
            <Spinner className="size-4" /> A detetar campos {'{{placeholder}}'} no Word…
          </p>
        ) : placeholders.length === 0 ? (
          <p className="text-text-secondary text-sm">
            Não foram detetados campos no formato <code>{'{{nome_do_campo}}'}</code> neste ficheiro <code>.docx</code>.
          </p>
        ) : (
          <div className="flex flex-col gap-3 text-xs">
            <label className="flex flex-col gap-1">
              <span className="font-medium">Nome do ficheiro gerado</span>
              <input
                type="text"
                value={outputName}
                onChange={(e) => setOutputName(e.target.value)}
                className="border-border-light bg-surface-primary rounded-lg border px-3 py-2 text-xs outline-none"
              />
            </label>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
              {placeholders.map((key) => (
                <label key={key} className="flex flex-col gap-1">
                  <span className="font-mono text-[11px] font-medium">{`{{${key}}}`}</span>
                  <input
                    type="text"
                    aria-label={key}
                    value={values[key] ?? ''}
                    onChange={(e) => setValues((prev) => ({ ...prev, [key]: e.target.value }))}
                    className="border-border-light bg-surface-primary rounded-lg border px-3 py-2 text-xs outline-none"
                  />
                </label>
              ))}
            </div>
            {error && <p role="alert" className="text-text-destructive text-xs">{error}</p>}
            {message && <p role="status" className="text-xs font-medium text-emerald-700">{message}</p>}
            <div className="flex flex-wrap justify-end gap-2 pt-2">
              <Button size="sm" disabled={submitting} onClick={() => void downloadFilled()}>
                <Download className="size-3.5" /> Descarregar .DOCX
              </Button>
              <Button size="sm" variant="outline" disabled={submitting} onClick={() => void saveFilled('personal')}>
                Guardar em Meus Documentos
              </Button>
              {canManage && (
                <Button size="sm" variant="outline" disabled={submitting} onClick={() => void saveFilled('corporate')}>
                  Guardar na Base Corporativa
                </Button>
              )}
            </div>
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}
