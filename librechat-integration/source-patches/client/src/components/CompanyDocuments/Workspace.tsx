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
  ApplyCorrectionsResponse,
  CompanyDocument,
  CompareResponse,
  ComplianceAssessment,
  DepositPreviewResponse,
  DepositResponse,
  DocumentContentResponse,
  DocumentTemplate,
  DocumentVersionInfo,
  DocumentXrayResponse,
  GenerateDraftResponse,
  StudioFramework,
  ValidationResponse,
  VaultTransparencyResponse,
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

export function ValidationModal({
  doc,
  onClose,
  onUpdated,
}: {
  doc: CompanyDocument;
  onClose: () => void;
  onUpdated?: () => void;
}) {
  const [reviewType, setReviewType] = useState('auto');
  const [activeTab, setActiveTab] = useState<'frameworks' | 'findings' | 'references'>('frameworks');
  const [data, setData] = useState<ValidationResponse | null>(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState('');
  const [decidingId, setDecidingId] = useState<string | null>(null);
  const [applying, setApplying] = useState(false);
  const [applyResult, setApplyResult] = useState<ApplyCorrectionsResponse | null>(null);

  const isEditable = /\.(md|txt|docx)$/i.test(doc.name);

  const run = async (type: string) => {
    setBusy(true);
    setError('');
    setApplyResult(null);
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

  const decide = async (
    findingId: string,
    decision: 'ACCEPTED' | 'REJECTED' | 'DEFERRED',
  ) => {
    setDecidingId(findingId);
    setError('');
    try {
      const res = await companyApi.decideFinding(findingId, decision);
      setData((prev) =>
        prev
          ? {
              ...prev,
              findings: prev.findings.map((item) =>
                item.id === findingId ? { ...item, ...res.finding } : item,
              ),
            }
          : prev,
      );
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setDecidingId(null);
    }
  };

  const applyAccepted = async () => {
    if (!data) return;
    const acceptedIds = data.findings
      .filter((f) => f.validation_status === 'ACCEPTED')
      .map((f) => f.id);
    if (acceptedIds.length === 0) return;
    setApplying(true);
    setError('');
    try {
      const res = await companyApi.applyCorrections(doc.id, {
        job_id: data.job.id,
        finding_ids: acceptedIds,
      });
      setApplyResult(res);
      onUpdated?.();
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError'
          ? 'Não foi possível aplicar as correções aceites. Verifique permissões e formato do documento.'
          : errMsg(e),
      );
    } finally {
      setApplying(false);
    }
  };

  const downloadAppliedRedline = async () => {
    if (!applyResult) return;
    try {
      const blob = await companyApi.downloadVersionRedlineDocx(
        doc.id,
        applyResult.version_number,
        applyResult.previous_version,
      );
      saveBlob(
        blob,
        `redline_${safeName(doc.name.replace(/\.[^.]+$/, ''))}_v${applyResult.previous_version}_to_v${applyResult.version_number}.docx`,
      );
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const acceptedCount = data?.findings.filter((f) => f.validation_status === 'ACCEPTED').length ?? 0;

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
                {data.findings.length > 0 && (
                  <div
                    data-testid="apply-corrections-bar"
                    className="border-border-light bg-surface-primary-alt flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 text-xs"
                  >
                    <div className="flex flex-col">
                      <span className="font-semibold">
                        Decisões humanas: {acceptedCount} de {data.findings.length} aceite(s)
                      </span>
                      <span className="text-text-secondary text-[11px]">
                        {isEditable
                          ? 'Apenas achados com decisão Aceite são aplicados. Cria nova versão preservando a anterior.'
                          : 'Este formato (PDF) não permite edição direta — use Parecer / Redline Word.'}
                      </span>
                    </div>
                    <Button
                      size="sm"
                      disabled={acceptedCount === 0 || applying || !isEditable}
                      onClick={() => void applyAccepted()}
                    >
                      {applying && <Spinner className="size-3.5" />}
                      Aplicar correções aceites
                    </Button>
                  </div>
                )}

                {applyResult && (
                  <div
                    role="status"
                    data-testid="corrections-applied-banner"
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-300 bg-emerald-50/85 px-3 py-2.5 text-xs text-emerald-950 dark:border-emerald-800 dark:bg-emerald-950/35 dark:text-emerald-100"
                  >
                    <span>
                      <strong>
                        Nova versão v{applyResult.version_number} criada
                      </strong>{' '}
                      (v{applyResult.previous_version} preservada e recuperável) ·{' '}
                      {applyResult.applied_count} correção(ões) aplicada(s)
                    </span>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => void downloadAppliedRedline()}
                    >
                      <GitCompare className="size-3.5" aria-hidden="true" />
                      Baixar Redline Word (v{applyResult.previous_version} → v{applyResult.version_number})
                    </Button>
                  </div>
                )}

                {data.findings.length === 0 ? (
                  <div className="border-border-light bg-surface-primary-alt rounded-xl border p-4 text-xs">
                    Nenhuma inconformidade objetiva detetada pelas regras atuais. Recomenda-se revisão humana final.
                  </div>
                ) : (
                  data.findings.map((f) => {
                    const sev = SEVERITY_LABEL[f.severity] ?? { label: f.severity, cls: 'bg-slate-100 text-slate-800' };
                    const dec = f.validation_status || 'PENDING_REVIEW';
                    const decStyle =
                      dec === 'ACCEPTED'
                        ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200'
                        : dec === 'REJECTED'
                          ? 'bg-red-100 text-red-800 dark:bg-red-950/60 dark:text-red-200'
                          : dec === 'DEFERRED'
                            ? 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-200'
                            : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200';
                    const decLabel =
                      dec === 'ACCEPTED'
                        ? 'Aceite'
                        : dec === 'REJECTED'
                          ? 'Rejeitado'
                          : dec === 'DEFERRED'
                            ? 'Adiado'
                            : 'Por rever';
                    return (
                      <div
                        key={f.id}
                        className="border-border-light bg-surface-primary flex flex-col gap-2 rounded-xl border p-3.5 text-xs shadow-sm"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${sev.cls}`}>
                              {sev.label}
                            </span>
                            <strong className="text-sm">{f.section_reference}</strong>
                            <span className="text-text-secondary text-[11px]">
                              {CATEGORY_LABEL[f.category] ?? f.category}
                            </span>
                          </div>
                          <span className={`rounded-full px-2.5 py-0.5 text-[10px] font-semibold ${decStyle}`}>
                            {decLabel}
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
                        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                          <div className="flex flex-wrap gap-1.5">
                            <Button
                              size="sm"
                              variant={dec === 'ACCEPTED' ? 'default' : 'outline'}
                              disabled={decidingId === f.id || applying}
                              onClick={() => void decide(f.id, 'ACCEPTED')}
                            >
                              Aceitar
                            </Button>
                            <Button
                              size="sm"
                              variant={dec === 'REJECTED' ? 'default' : 'outline'}
                              disabled={decidingId === f.id || applying}
                              onClick={() => void decide(f.id, 'REJECTED')}
                            >
                              Rejeitar
                            </Button>
                            <Button
                              size="sm"
                              variant={dec === 'DEFERRED' ? 'default' : 'outline'}
                              disabled={decidingId === f.id || applying}
                              onClick={() => void decide(f.id, 'DEFERRED')}
                            >
                              Adiar
                            </Button>
                          </div>
                          {f.reviewer_id && (
                            <span className="text-text-secondary text-[10px]">
                              Revisto por {f.reviewer_id.slice(-6)}
                              {f.reviewed_at ? ` · ${f.reviewed_at.slice(0, 16).replace('T', ' ')}` : ''}
                            </span>
                          )}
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
  const [vigencia, setVigencia] = useState('');
  const [preAviso, setPreAviso] = useState('');
  const [valor, setValor] = useState('');
  const [limiteResp, setLimiteResp] = useState('');
  const [foro, setForo] = useState('');
  const [prazoSanacao, setPrazoSanacao] = useState('');
  const [notes, setNotes] = useState('');
  const [useAi, setUseAi] = useState(false);
  const [editingText, setEditingText] = useState(false);
  const [editedContent, setEditedContent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [draft, setDraft] = useState<GenerateDraftResponse | null>(null);
  const [showProposalDiff, setShowProposalDiff] = useState(false);
  const [annexDismissed, setAnnexDismissed] = useState(false);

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
        vigencia,
        pre_aviso: preAviso,
        valor,
        limite_responsabilidade: limiteResp,
        foro,
        prazo_sanacao: prazoSanacao,
        extra_notes: notes,
        frameworks: selectedFw,
        use_ai: useAi,
        save_scope: save,
      });
      setDraft(res);
      setEditedContent(res.content);
      setShowProposalDiff(false);
      setAnnexDismissed(false);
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

  const pendingPlaceholders = (() => {
    const matches = activeContent.match(/\[PREENCHER:[^\]]+\]/gi) ?? [];
    const seen = new Set<string>();
    const unique: string[] = [];
    for (const m of matches) {
      const k = m.toLowerCase();
      if (!seen.has(k)) {
        seen.add(k);
        unique.push(m);
      }
    }
    return unique;
  })();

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
        vigencia,
        pre_aviso: preAviso,
        valor,
        limite_responsabilidade: limiteResp,
        foro,
        prazo_sanacao: prazoSanacao,
        extra_notes: notes,
        frameworks: selectedFw,
        use_ai: false,
        edited_content: activeContent,
        save_scope: save,
      });
      setDraft(res);
      setEditedContent(res.content);
      setShowProposalDiff(false);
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

  const downloadDocx = async (mode: 'draft' | 'final' = 'draft') => {
    if (!draft) return;
    try {
      const blob = await companyApi.exportDocx(draft.title, activeContent, undefined, mode);
      const fname =
        mode === 'final'
          ? draft.suggested_docx_filename.replace(/\.docx$/i, '_FINAL.docx')
          : draft.suggested_docx_filename;
      saveBlob(blob, fname);
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError' && mode === 'final'
          ? 'Exportação final bloqueada: preencha todos os campos [PREENCHER: ...] antes de exportar a versão final.'
          : errMsg(e),
      );
    }
  };

  const downloadPdf = async (mode: 'draft' | 'final' = 'draft') => {
    if (!draft) return;
    try {
      const blob = await companyApi.exportPdf(draft.title, activeContent, undefined, mode);
      const base = draft.suggested_filename.replace(/\.md$/i, '');
      saveBlob(blob, mode === 'final' ? `${base}_FINAL.pdf` : `${base}.pdf`);
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError' && mode === 'final'
          ? 'Exportação final bloqueada: preencha todos os campos [PREENCHER: ...] antes de exportar a versão final.'
          : errMsg(e),
      );
    }
  };

  const downloadMd = () => {
    if (!draft) return;
    saveBlob(new Blob([activeContent], { type: 'text/markdown;charset=utf-8' }), draft.suggested_filename);
  };

  const downloadAnnexDocx = async () => {
    if (!draft?.reference_annex_markdown) return;
    try {
      const annexTitle = `Anexo Referências — ${draft.title}`;
      const blob = await companyApi.exportDocx(annexTitle, draft.reference_annex_markdown, undefined, 'draft');
      saveBlob(blob, draft.suggested_docx_filename.replace(/\.docx$/i, '_ANEXO_REFERENCIAS.docx'));
    } catch (e) {
      setError(errMsg(e));
    }
  };

  const downloadAnnexMd = () => {
    if (!draft?.reference_annex_markdown) return;
    saveBlob(
      new Blob([draft.reference_annex_markdown], { type: 'text/markdown;charset=utf-8' }),
      draft.suggested_filename.replace(/\.md$/i, '_ANEXO_REFERENCIAS.md'),
    );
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
            <fieldset className="border-border-light rounded-xl border p-2.5">
              <legend className="px-1 text-[11px] font-semibold">
                Parâmetros jurídicos (sem defaults escondidos — vazios geram [PREENCHER])
              </legend>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  aria-label="Vigência"
                  className={field}
                  placeholder="Vigência (ex.: 12 meses)"
                  value={vigencia}
                  onChange={(e) => setVigencia(e.target.value)}
                />
                <input
                  aria-label="Pré-aviso"
                  className={field}
                  placeholder="Pré-aviso (ex.: 60 dias)"
                  value={preAviso}
                  onChange={(e) => setPreAviso(e.target.value)}
                />
                <input
                  aria-label="Valor"
                  className={field}
                  placeholder="Valor / condições financeiras"
                  value={valor}
                  onChange={(e) => setValor(e.target.value)}
                />
                <input
                  aria-label="Limite de responsabilidade"
                  className={field}
                  placeholder="Limite de responsabilidade"
                  value={limiteResp}
                  onChange={(e) => setLimiteResp(e.target.value)}
                />
                <input
                  aria-label="Foro competente"
                  className={field}
                  placeholder="Foro / comarca (ex.: Lisboa)"
                  value={foro}
                  onChange={(e) => setForo(e.target.value)}
                />
                <input
                  aria-label="Prazo de sanação"
                  className={field}
                  placeholder="Prazo de sanação (ex.: 15 dias úteis)"
                  value={prazoSanacao}
                  onChange={(e) => setPrazoSanacao(e.target.value)}
                />
              </div>
              <input
                aria-label="Duração ou valor"
                className={`${field} mt-2`}
                placeholder="Resumo adicional de prazo/SLA (opcional)"
                value={duration}
                onChange={(e) => setDuration(e.target.value)}
              />
            </fieldset>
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
                      <span>
                        {fw.name}
                        {fw.clause_version && (
                          <span className="ml-1 opacity-70">v{fw.clause_version}</span>
                        )}
                      </span>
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
                  <div className="flex flex-wrap items-center gap-2">
                    <Button size="sm" variant="outline" onClick={() => void downloadDocx('draft')}>
                      <Download className="size-3.5" aria-hidden="true" />
                      Rascunho (.DOCX)
                    </Button>
                    <Button
                      size="sm"
                      disabled={pendingPlaceholders.length > 0}
                      title={
                        pendingPlaceholders.length > 0
                          ? 'Preencha todos os campos [PREENCHER: ...] antes de exportar a versão final.'
                          : 'Exportar versão final para revisão e assinatura'
                      }
                      onClick={() => void downloadDocx('final')}
                    >
                      <Download className="size-3.5" aria-hidden="true" />
                      Final (.DOCX)
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => void downloadPdf('draft')}>
                      Rascunho (.PDF)
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={pendingPlaceholders.length > 0}
                      onClick={() => void downloadPdf('final')}
                    >
                      Final (.PDF)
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
                {pendingPlaceholders.length > 0 && (
                  <div
                    role="alert"
                    data-testid="unfilled-placeholders-banner"
                    className="rounded-xl border border-amber-300 bg-amber-50/90 px-3 py-2 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/35 dark:text-amber-100"
                  >
                    <strong>
                      Exportação Final bloqueada ({pendingPlaceholders.length} campo(s) por preencher):
                    </strong>{' '}
                    edite o texto ou preencha o formulário para remover os marcadores antes de emitir versão para assinatura:{' '}
                    <span className="font-mono text-[11px]">{pendingPlaceholders.join(', ')}</span>
                  </div>
                )}
                {draft.clause_versions && draft.clause_versions.length > 0 && (
                  <div
                    data-testid="clause-versions-bar"
                    className="border-border-light bg-surface-primary-alt text-text-secondary flex flex-wrap items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-[11px]"
                  >
                    <span className="font-semibold">Versões das cláusulas:</span>
                    {draft.clause_versions.map((cv) => (
                      <span
                        key={cv.framework_id}
                        title={cv.revision_note}
                        className="border-border-light bg-surface-primary rounded border px-1.5 py-0.5 font-mono text-[10px]"
                      >
                        {cv.framework_id} v{cv.version} ({cv.updated_at})
                      </span>
                    ))}
                  </div>
                )}
                {draft.ai_refinement_status === 'accepted' && (
                  <div
                    role="status"
                    data-testid="ai-refinement-banner"
                    className="rounded-xl border border-emerald-200 bg-emerald-50/75 px-3 py-2 text-xs text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-100"
                  >
                    <strong>Refinamento IA aceite e validado</strong> ({draft.ai_sections_refined ?? 0} secção(ões) ·{' '}
                    <code>num_ctx={draft.ai_refinement_num_ctx ?? 16384}</code>): todas as cláusulas, prazos, valores e foro foram preservados.
                  </div>
                )}
                {draft.ai_refinement_status === 'unavailable' && (
                  <div
                    role="status"
                    data-testid="ai-refinement-banner"
                    className="rounded-xl border border-amber-200 bg-amber-50/80 px-3 py-2 text-xs text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100"
                  >
                    <strong>Refinamento IA indisponível — rascunho determinístico mantido.</strong>{' '}
                    {(draft.ai_refinement_reasons ?? []).join(' ')}
                  </div>
                )}
                {draft.ai_refinement_status === 'rejected' && (
                  <div
                    role="alert"
                    data-testid="ai-refinement-banner"
                    className="flex flex-col gap-2 rounded-xl border border-red-200 bg-red-50/80 px-3 py-2.5 text-xs text-red-950 dark:border-red-900 dark:bg-red-950/30 dark:text-red-100"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <strong>
                        Refinamento IA rejeitado na validação — rascunho determinístico preservado
                      </strong>
                      <div className="flex flex-wrap gap-1.5">
                        {draft.ai_proposed_diff && draft.ai_proposed_diff.length > 0 && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setShowProposalDiff((v) => !v)}
                          >
                            {showProposalDiff ? 'Ocultar diff da proposta' : 'Ver proposta IA e diff'}
                          </Button>
                        )}
                        {draft.ai_proposed_content && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setEditedContent(draft.ai_proposed_content ?? '');
                              setEditingText(true);
                            }}
                          >
                            Aplicar proposta no editor (revisão manual)
                          </Button>
                        )}
                      </div>
                    </div>
                    {draft.ai_refinement_reasons && draft.ai_refinement_reasons.length > 0 && (
                      <ul className="list-disc space-y-0.5 pl-4 text-[11px]">
                        {draft.ai_refinement_reasons.map((r) => (
                          <li key={r}>{r}</li>
                        ))}
                      </ul>
                    )}
                    {showProposalDiff && draft.ai_proposed_diff && (
                      <div className="flex max-h-48 flex-col gap-1 overflow-y-auto rounded-lg border border-red-200/70 bg-white/80 p-2 dark:bg-slate-950/40">
                        {draft.ai_proposed_diff
                          .filter((c) => c.type !== 'equal')
                          .map((c) => (
                            <div key={c.index} className="font-mono text-[11px]">
                              {c.left_text && <div className="text-red-700 line-through">{c.left_text}</div>}
                              {c.right_text && <div className="text-emerald-700">{c.right_text}</div>}
                            </div>
                          ))}
                      </div>
                    )}
                  </div>
                )}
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
                {draft.reference_annex_markdown && !annexDismissed && (
                  <div
                    data-testid="reference-annex-card"
                    className="border-border-light bg-surface-primary-alt flex flex-col gap-2 rounded-xl border p-3 text-xs"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <p className="font-semibold">
                          Anexo Separado: Base de Referência Consultada (fora do texto para assinatura)
                        </p>
                        <p className="text-text-secondary text-[11px]">
                          Excertos guardados apenas para apoio à revisão interna — não integram o contrato principal.
                        </p>
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        <Button size="sm" variant="outline" onClick={() => void downloadAnnexDocx()}>
                          Baixar Anexo (.DOCX)
                        </Button>
                        <Button size="sm" variant="outline" onClick={downloadAnnexMd}>
                          Baixar Anexo (.MD)
                        </Button>
                        <Button size="sm" variant="ghost" onClick={() => setAnnexDismissed(true)}>
                          Remover anexo
                        </Button>
                      </div>
                    </div>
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

export function VaultTransparencyModal({ onClose }: { onClose: () => void }) {
  const [data, setData] = useState<VaultTransparencyResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    companyApi
      .vaultTransparency()
      .then(setData)
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }, []);

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[90vh] w-11/12 max-w-2xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <ShieldCheck className="size-5 text-emerald-600" aria-hidden="true" />
            A minha privacidade no Cofre AegisBox
          </OGDialogTitle>
        </OGDialogHeader>
        {loading && (
          <p role="status" className="flex items-center gap-2 py-4 text-xs">
            <Spinner className="size-4" /> A carregar resumo de privacidade…
          </p>
        )}
        {error && <p role="alert" className="text-text-destructive text-xs">{error}</p>}
        {data && !loading && (
          <div className="flex flex-col gap-3 text-xs" data-testid="vault-transparency-content">
            <div className="grid grid-cols-2 gap-3">
              <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                <div className="text-text-secondary text-[11px]">No seu Cofre Pessoal</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums">{data.personal_documents_count} doc(s)</div>
              </div>
              <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
                <div className="text-text-secondary text-[11px]">Depositados na Memória</div>
                <div className="mt-0.5 text-lg font-bold tabular-nums">{data.deposited_corporate_count} doc(s)</div>
              </div>
            </div>
            <div className="rounded-xl border border-emerald-200 bg-emerald-50/75 p-3 text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-100">
              <h3 className="font-semibold">O que a empresa NÃO vê</h3>
              <ul className="mt-1 list-disc space-y-1 pl-4">
                {data.what_company_cannot_see.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
            <div className="border-border-light bg-surface-primary rounded-xl border p-3">
              <h3 className="font-semibold">O que a empresa vê</h3>
              <ul className="text-text-secondary mt-1 list-disc space-y-1 pl-4">
                {data.what_company_sees.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
            <div className="border-border-light bg-surface-primary rounded-xl border p-3">
              <h3 className="font-semibold">Os seus direitos</h3>
              <ul className="text-text-secondary mt-1 list-disc space-y-1 pl-4">
                {data.your_rights.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
            <p className="rounded-lg border border-amber-200 bg-amber-50/75 p-2.5 text-[11px] text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
              {data.backup_window_note}
            </p>
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}

export function DepositToMemoryModal({
  doc,
  onClose,
  onDeposited,
}: {
  doc: CompanyDocument;
  onClose: () => void;
  onDeposited: () => void;
}) {
  const [preview, setPreview] = useState<DepositPreviewResponse | null>(null);
  const [groupId, setGroupId] = useState('');
  const [removeFromVault, setRemoveFromVault] = useState(false);
  const [confirmed, setConfirmed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<DepositResponse | null>(null);

  useEffect(() => {
    companyApi
      .depositPreview(doc.id)
      .then(setPreview)
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }, [doc.id]);

  const submit = async () => {
    if (!confirmed) return;
    setSubmitting(true);
    setError('');
    try {
      const res = await companyApi.depositToMemory(doc.id, {
        confirmed: true,
        group_id: groupId || null,
        remove_from_vault: removeFromVault,
      });
      setResult(res);
      onDeposited();
    } catch (e) {
      setError(
        e instanceof Error && e.name === 'CompanyApiError'
          ? 'Não foi possível depositar na memória corporativa. Verifique as permissões e confirmação.'
          : errMsg(e),
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <OGDialog open onOpenChange={(open) => !open && onClose()}>
      <OGDialogContent className="max-h-[90vh] w-11/12 max-w-2xl overflow-y-auto" showCloseButton>
        <OGDialogHeader>
          <OGDialogTitle className="flex items-center gap-2 text-base">
            <Save className="size-5 text-indigo-600" aria-hidden="true" />
            Depositar na Memória da Empresa — {doc.name}
          </OGDialogTitle>
        </OGDialogHeader>
        {loading && (
          <p role="status" className="flex items-center gap-2 py-4 text-xs">
            <Spinner className="size-4" /> A executar scanner local de dados pessoais…
          </p>
        )}
        {error && <p role="alert" className="text-text-destructive text-xs">{error}</p>}
        {result && (
          <div
            role="status"
            data-testid="deposit-success-banner"
            className="flex flex-col gap-2 rounded-xl border border-emerald-300 bg-emerald-50/85 p-3 text-xs text-emerald-950 dark:border-emerald-800 dark:bg-emerald-950/35 dark:text-emerald-100"
          >
            <p>
              <strong>Depositado na Memória Corporativa com sucesso.</strong>
            </p>
            <p>
              Autoria registada · SHA-256:{' '}
              <code className="font-mono text-[11px]">{result.source_sha256}</code>
            </p>
            <div className="flex justify-end pt-1">
              <Button size="sm" onClick={onClose}>Fechar</Button>
            </div>
          </div>
        )}
        {preview && !result && (
          <div className="flex flex-col gap-3 text-xs">
            {preview.pii_scan.has_pii ? (
              <div
                role="alert"
                data-testid="deposit-pii-warning"
                className="rounded-xl border border-amber-300 bg-amber-50/90 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/35 dark:text-amber-100"
              >
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="size-4" aria-hidden="true" />
                  Scanner local de dados pessoais: {preview.pii_scan.total_matches} ocorrência(s)
                </div>
                <p className="mt-1 text-[11px]">{preview.pii_scan.summary}</p>
                <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11px]">
                  {preview.pii_scan.findings.map((f) => (
                    <li key={f.type}>
                      {f.label}: {f.count} ({f.masked_samples.join(', ')})
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="rounded-xl border border-emerald-200 bg-emerald-50/70 p-2.5 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-100">
                {preview.pii_scan.summary}
              </div>
            )}

            <div className="border-border-light bg-surface-primary-alt rounded-xl border p-3">
              <div className="mb-1 text-[11px] font-semibold">Pré-visualização do conteúdo</div>
              <pre className="max-h-36 overflow-auto whitespace-pre-wrap font-mono text-[11px] opacity-90">
                {preview.preview_excerpt || '(Sem pré-visualização textual)'}
              </pre>
            </div>

            <label className="flex flex-col gap-1 font-medium">
              Grupo de destino na Memória Corporativa
              <select
                aria-label="Grupo de destino"
                value={groupId}
                onChange={(e) => setGroupId(e.target.value)}
                className="border-border-light bg-surface-primary rounded-lg border px-3 py-2 text-xs"
              >
                <option value="">Toda a empresa (geral)</option>
                {preview.available_groups.map((g) => (
                  <option key={g.id} value={g.id}>
                    {g.name}
                  </option>
                ))}
              </select>
            </label>

            <label className="text-text-secondary flex items-center gap-2 text-[11px]">
              <input
                type="checkbox"
                checked={removeFromVault}
                onChange={(e) => setRemoveFromVault(e.target.checked)}
              />
              Remover a cópia do meu Cofre Pessoal após o depósito (limpa ambos os índices pessoais)
            </label>

            <label className="flex items-start gap-2 rounded-lg border border-indigo-200 bg-indigo-50/50 p-2.5 text-[11px] dark:border-indigo-900 dark:bg-indigo-950/25">
              <input
                type="checkbox"
                aria-label="Confirmação explícita de depósito"
                checked={confirmed}
                onChange={(e) => setConfirmed(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                Confirmo explicitamente que pretendo partilhar este documento com a Memória Corporativa
                selecionada, ficando registada a minha autoria e o hash SHA-256 na auditoria.
              </span>
            </label>

            <div className="flex justify-end gap-2">
              <Button size="sm" variant="outline" onClick={onClose}>
                Cancelar
              </Button>
              <Button
                size="sm"
                disabled={!confirmed || submitting}
                onClick={() => void submit()}
              >
                {submitting && <Spinner className="size-3.5" />}
                Confirmar depósito na memória
              </Button>
            </div>
          </div>
        )}
      </OGDialogContent>
    </OGDialog>
  );
}
