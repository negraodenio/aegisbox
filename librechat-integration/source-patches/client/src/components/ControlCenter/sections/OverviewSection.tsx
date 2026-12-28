import {
  Activity,
  ChevronRight,
  Clock3,
  Cpu,
  Database,
  HardDrive,
  ShieldAlert,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react';
import { formatTimestamp, humanizeAuditLabel, shortActor, statusInfo } from '../api';
import type { ControlCenterSnapshot, ControlCenterTab } from '../types';

export default function OverviewSection({
  snapshot,
  onSelectTab,
}: {
  snapshot: ControlCenterSnapshot;
  onSelectTab: (tab: ControlCenterTab) => void;
}) {
  const { overview, identity, infrastructure, audit } = snapshot;
  const platformBadge = statusInfo(overview.platform_status);
  const dbBadge = statusInfo(overview.database_connectivity);
  const ragBadge = statusInfo(overview.rag_availability);
  const llmBadge = statusInfo(overview.active_llm_runtime.status);
  const secBadge = statusInfo(overview.security_module_status);

  return (
    <div className="flex flex-col gap-5" data-testid="section-overview">
      <section
        className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3"
        aria-label="Resumo executivo da plataforma"
      >
        <div className="border-border-light bg-surface-primary flex flex-col justify-between rounded-2xl border border-t-[3px] border-t-emerald-600 p-5 shadow-xs">
          <div className="flex items-center justify-between">
            <span className="text-text-secondary text-xs font-medium">Estado da Plataforma</span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
              <ShieldCheck className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 flex items-center gap-2.5">
            <span className={`inline-block h-2.5 w-2.5 rounded-full ${platformBadge.dotClass}`} />
            <span className="text-2xl font-semibold tracking-tight">{platformBadge.label}</span>
          </div>
          <div className="border-border-light/70 text-text-secondary mt-4 border-t pt-3 text-xs tabular-nums">
            {overview.services_healthy}/{overview.services_total} serviços ativos
          </div>
        </div>

        <button
          type="button"
          onClick={() => onSelectTab('infrastructure')}
          className="border-border-light bg-surface-primary hover:bg-surface-hover group flex flex-col justify-between rounded-2xl border border-t-[3px] border-t-blue-600 p-5 text-left shadow-xs transition-all hover:border-blue-500/40 hover:shadow-md"
        >
          <div className="flex w-full items-center justify-between">
            <span className="text-text-secondary text-xs font-medium">Infraestrutura</span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-blue-500/10 text-blue-600 dark:text-blue-400">
              <Activity className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">
            {overview.services_healthy}/{overview.services_total}
          </div>
          <div className="border-border-light/70 text-text-secondary mt-4 flex w-full items-center justify-between border-t pt-3 text-xs">
            <span className="flex items-center gap-1.5">
              <span className={`inline-block h-2 w-2 rounded-full ${dbBadge.dotClass}`} />
              <span>BDs: {dbBadge.label}</span>
            </span>
            <ChevronRight className="h-3.5 w-3.5 opacity-40 transition-transform group-hover:translate-x-0.5 group-hover:opacity-100" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => onSelectTab('models')}
          className="border-border-light bg-surface-primary hover:bg-surface-hover group flex flex-col justify-between rounded-2xl border border-t-[3px] border-t-amber-500 p-5 text-left shadow-xs transition-all hover:border-amber-500/40 hover:shadow-md"
        >
          <div className="flex w-full items-center justify-between">
            <span className="text-text-secondary text-xs font-medium">Runtime LLM Local</span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-500/12 text-amber-700 dark:text-amber-300">
              <Cpu className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 truncate text-2xl font-semibold tracking-tight">
            {overview.active_llm_runtime.configured_chat_model}
          </div>
          <div className="border-border-light/70 text-text-secondary mt-4 flex w-full items-center justify-between border-t pt-3 text-xs tabular-nums">
            <span className="flex items-center gap-1.5">
              <span className={`inline-block h-2 w-2 rounded-full ${llmBadge.dotClass}`} />
              <span>
                {overview.active_llm_runtime.active_models.length} ativo(s) ·{' '}
                {overview.active_llm_runtime.installed_models_count} instalado(s)
              </span>
            </span>
            <ChevronRight className="h-3.5 w-3.5 opacity-40 transition-transform group-hover:translate-x-0.5 group-hover:opacity-100" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => onSelectTab('knowledge')}
          className="border-border-light bg-surface-primary hover:bg-surface-hover group flex flex-col justify-between rounded-2xl border border-t-[3px] border-t-teal-600 p-5 text-left shadow-xs transition-all hover:border-teal-500/40 hover:shadow-md"
        >
          <div className="flex w-full items-center justify-between">
            <span className="text-text-secondary text-xs font-medium">Conhecimento &amp; RAG</span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-500/10 text-teal-600 dark:text-teal-400">
              <Database className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 flex items-center gap-2.5 text-2xl font-semibold tracking-tight">
            <span className={`inline-block h-2.5 w-2.5 rounded-full ${ragBadge.dotClass}`} />
            <span>{ragBadge.label}</span>
          </div>
          <div className="border-border-light/70 text-text-secondary mt-4 flex w-full items-center justify-between gap-2 border-t pt-3 text-xs tabular-nums">
            <span className="truncate">
              {snapshot.knowledge.documents_total} documentos · {overview.adaptive_chunks_active ?? 0} chunks · {overview.knowledge_graph_entities ?? 0} entidades KG · {overview.doc_intel_findings ?? 0} achados
            </span>
            <ChevronRight className="h-3.5 w-3.5 shrink-0 opacity-40 transition-transform group-hover:translate-x-0.5 group-hover:opacity-100" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => onSelectTab('security')}
          className="border-border-light bg-surface-primary hover:bg-surface-hover group flex flex-col justify-between rounded-2xl border border-t-[3px] border-t-rose-600 p-5 text-left shadow-xs transition-all hover:border-rose-500/40 hover:shadow-md"
        >
          <div className="flex w-full items-center justify-between">
            <span className="text-text-secondary text-xs font-medium">Postura de Segurança</span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-amber-500/10 text-amber-600 dark:text-amber-400">
              <ShieldAlert className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 flex items-center gap-2.5 text-2xl font-semibold tracking-tight tabular-nums">
            <span className={`inline-block h-2.5 w-2.5 rounded-full ${secBadge.dotClass}`} />
            <span>{overview.open_findings ?? 0} abertos</span>
          </div>
          <div className="border-border-light/70 text-text-secondary mt-4 flex w-full items-center justify-between border-t pt-3 text-xs tabular-nums">
            <span>
              Críticos: {overview.critical_findings ?? 0} · {snapshot.security.scanners.length} scanners
            </span>
            <ChevronRight className="h-3.5 w-3.5 opacity-40 transition-transform group-hover:translate-x-0.5 group-hover:opacity-100" />
          </div>
        </button>

        <button
          type="button"
          onClick={() => onSelectTab('compliance')}
          className="border-border-light bg-surface-primary hover:bg-surface-hover group flex flex-col justify-between rounded-2xl border border-t-[3px] border-t-indigo-600 p-5 text-left shadow-xs transition-all hover:border-indigo-500/40 hover:shadow-md"
        >
          <div className="flex w-full items-center justify-between">
            <span className="text-text-secondary text-xs font-medium">
              Conformidade &amp; Soberania
            </span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-500/10 text-violet-600 dark:text-violet-400">
              <HardDrive className="h-4 w-4" />
            </span>
          </div>
          <div className="mt-3 text-2xl font-semibold tracking-tight tabular-nums">
            {overview.compliance_gaps ?? 0} lacuna(s)
          </div>
          <div className="border-border-light/70 text-text-secondary mt-4 flex w-full items-center justify-between border-t pt-3 text-xs tabular-nums">
            <span>Soberania por verificar: {overview.sovereignty_unverified ?? 0}</span>
            <ChevronRight className="h-3.5 w-3.5 opacity-40 transition-transform group-hover:translate-x-0.5 group-hover:opacity-100" />
          </div>
        </button>
      </section>

      {overview.productivity_roi && (
        <section
          aria-label="Retorno operacional e tempo poupado"
          data-testid="overview-roi-card"
          className="relative overflow-hidden rounded-2xl border border-[#1E3A6E]/60 border-t-[3px] border-t-amber-400 bg-gradient-to-r from-[#0B1736] via-[#12254E] to-[#0D2F3A] p-5 text-white shadow-sm"
        >
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-start gap-3.5">
              <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-amber-400/15 text-amber-300 ring-1 ring-amber-300/30">
                <TrendingUp className="h-5 w-5" aria-hidden="true" />
              </span>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.16em] text-amber-300">
                  PRODUTIVIDADE &amp; ROI OPERACIONAL
                </div>
                <div className="mt-0.5 flex flex-wrap items-baseline gap-2.5">
                  <span className="text-2xl font-bold tracking-tight tabular-nums">
                    ~{overview.productivity_roi.hours_saved} h poupadas
                  </span>
                  <span className="text-xs text-slate-300 tabular-nums">
                    ({overview.productivity_roi.total_minutes_saved} min em{' '}
                    {overview.productivity_roi.total_actions} análises/minutas +{' '}
                    {overview.productivity_roi.documents_indexed} docs indexados)
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-300">
                  {overview.productivity_roi.methodology_note}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2 text-xs tabular-nums">
              <span className="inline-flex items-center gap-1.5 rounded-lg border border-white/15 bg-white/10 px-2.5 py-1.5 font-medium">
                <Clock3 className="size-3.5 text-emerald-300" aria-hidden="true" />
                {overview.productivity_roi.validations} validações
              </span>
              <span className="rounded-lg border border-white/15 bg-white/10 px-2.5 py-1.5 font-medium">
                {overview.productivity_roi.drafts_generated} minutas .DOCX
              </span>
              <span className="rounded-lg border border-white/15 bg-white/10 px-2.5 py-1.5 font-medium">
                {overview.productivity_roi.comparisons} comparações
              </span>
              <span className="rounded-lg border border-white/15 bg-white/10 px-2.5 py-1.5 font-medium">
                {overview.productivity_roi.ai_queries} pesquisas IA
              </span>
            </div>
          </div>
        </section>
      )}

      <section className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <div className="border-border-light bg-surface-primary rounded-2xl border p-5 shadow-xs xl:col-span-8">
          <div className="mb-3 flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">Atividade &amp; Auditoria Recente</h2>
            <button
              type="button"
              onClick={() => onSelectTab('audit')}
              className="text-text-secondary hover:text-text-primary text-xs font-medium underline"
            >
              Abrir auditoria completa ({audit.total_count ?? audit.total_returned})
            </button>
          </div>
          {audit.events.length ? (
            <div className="divide-border-light divide-y">
              {audit.events.slice(0, 6).map((evt, idx) => (
                <div
                  key={evt.event_id || `${evt.seq}-${idx}`}
                  className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="inline-block h-2 w-2 shrink-0 rounded-full bg-blue-500" />
                    <div className="min-w-0">
                      <div className="text-sm font-medium">{humanizeAuditLabel(evt.label)}</div>
                      <div className="text-text-secondary truncate text-xs">
                        {evt.resource || evt.document_name || evt.document_id || evt.category} ·{' '}
                        {shortActor(evt.actor_id)}
                      </div>
                    </div>
                  </div>
                  <span className="text-text-secondary shrink-0 text-xs tabular-nums">
                    {formatTimestamp(evt.timestamp)}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-text-secondary py-6 text-sm">
              Sem eventos administrativos registados até ao momento.
            </p>
          )}
        </div>

        <div className="border-border-light bg-surface-primary rounded-2xl border p-5 shadow-xs xl:col-span-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">Identidade &amp; Isolamento</h2>
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
              <span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-500" />
              Autoridade: {identity.provider}
            </span>
          </div>

          <div className="border-border-light/70 mt-4 divide-y divide-border-light/60 rounded-xl border px-3.5 text-xs">
            <div className="flex items-center justify-between gap-2 py-2.5">
              <span className="text-text-secondary">Utilizador</span>
              <span className="truncate font-semibold">
                {identity.user?.name || identity.user?.email || 'Administrador'}
              </span>
            </div>
            <div className="flex items-center justify-between gap-2 py-2.5">
              <span className="text-text-secondary">Perfil</span>
              <span className="font-medium">
                {identity.user?.role || 'ADMIN'} · verificado no backend
              </span>
            </div>
            <div className="flex items-center justify-between gap-2 py-2.5">
              <span className="text-text-secondary">Socket Docker</span>
              <span className="font-medium text-emerald-700 dark:text-emerald-300">
                {infrastructure.resources.docker_socket_exposed
                  ? 'Exposto'
                  : 'Isolado (não exposto)'}
              </span>
            </div>
            {snapshot.platform && (
              <>
                <div className="flex items-center justify-between gap-2 py-2.5">
                  <span className="text-text-secondary">Hardware</span>
                  <span className="font-semibold">{snapshot.platform.deployment_profile}</span>
                </div>
                <div className="flex items-center justify-between gap-2 py-2.5">
                  <span className="text-text-secondary">Repositório</span>
                  <span className="font-medium">{snapshot.platform.repository_backend}</span>
                </div>
              </>
            )}
            <div className="flex items-center justify-between gap-2 py-2.5">
              <span className="text-text-secondary">Snapshot</span>
              <span className="tabular-nums">
                {formatTimestamp(overview.last_updated_at || snapshot.generated_at)}
              </span>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
