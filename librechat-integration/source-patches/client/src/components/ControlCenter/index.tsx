import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  ClipboardCheck,
  Clock3,
  Cpu,
  Database,
  Download,
  FileSearch,
  FileText,
  Globe2,
  LifeBuoy,
  Network,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
  Users,
} from 'lucide-react';
import { Button, Spinner } from '@librechat/client';
import { useAuthContext } from '~/hooks';
import {
  ControlCenterApiError,
  fetchControlCenterAudit,
  fetchControlCenterSnapshot,
  fetchSanitizedExport,
  revokeSupportSession,
  updatePlatformConfig,
} from './api';
import AISecuritySection from './sections/AISecuritySection';
import AuditSection from './sections/AuditSection';
import ComplianceSection from './sections/ComplianceSection';
import DocumentIntelligenceSection from './sections/DocumentIntelligenceSection';
import AdaptiveIngestionSection from './sections/AdaptiveIngestionSection';
import InfrastructureSection from './sections/InfrastructureSection';
import KnowledgeGraphSection from './sections/KnowledgeGraphSection';
import KnowledgeSection from './sections/KnowledgeSection';
import ModelsSection from './sections/ModelsSection';
import OverviewSection from './sections/OverviewSection';
import SecuritySection from './sections/SecuritySection';
import SovereigntySection from './sections/SovereigntySection';
import SupportSection from './sections/SupportSection';
import UpdatesSection from './sections/UpdatesSection';
import UsersSection from './sections/UsersSection';
import type { AuditData, ControlCenterSnapshot, ControlCenterTab, SupportSessionRecord } from './types';

type NavGroupId = 'plataforma' | 'conhecimento' | 'governo';

const NAV_GROUPS: Array<{ id: NavGroupId; label: string }> = [
  { id: 'plataforma', label: 'Plataforma & Runtime' },
  { id: 'conhecimento', label: 'Conhecimento & Inteligência IA' },
  { id: 'governo', label: 'Segurança, Conformidade & Acessos' },
];

const BASE_TABS: Array<{
  id: ControlCenterTab;
  label: string;
  group: NavGroupId;
  icon: typeof Activity;
  adminOnly?: boolean;
}> = [
  { id: 'overview', label: 'Visão Geral', group: 'plataforma', icon: Activity },
  { id: 'infrastructure', label: 'Infraestrutura', group: 'plataforma', icon: Server },
  { id: 'models', label: 'Modelos IA', group: 'plataforma', icon: Cpu },
  { id: 'updates', label: 'Atualizações', group: 'plataforma', icon: Download, adminOnly: true },
  { id: 'knowledge', label: 'Conhecimento & RAG', group: 'conhecimento', icon: Database },
  { id: 'adaptive-ingestion', label: 'Ingestão Adaptativa', group: 'conhecimento', icon: Activity },
  { id: 'knowledge-graph', label: 'Grafo de Conhecimento', group: 'conhecimento', icon: Network },
  { id: 'document-intelligence', label: 'Inteligência Documental', group: 'conhecimento', icon: FileSearch },
  { id: 'security', label: 'Segurança', group: 'governo', icon: ShieldAlert },
  { id: 'ai-security', label: 'AI Security', group: 'governo', icon: ShieldCheck },
  { id: 'compliance', label: 'Conformidade', group: 'governo', icon: ClipboardCheck },
  { id: 'sovereignty', label: 'Soberania Digital', group: 'governo', icon: Globe2 },
  { id: 'audit', label: 'Auditoria', group: 'governo', icon: FileText },
  { id: 'users', label: 'Utilizadores & Acessos', group: 'governo', icon: Users, adminOnly: true },
  { id: 'support', label: 'Suporte & Diagnóstico', group: 'governo', icon: LifeBuoy, adminOnly: true },
];

export default function ControlCenter() {
  const { user, isAuthenticated } = useAuthContext();
  const [activeTab, setActiveTab] = useState<ControlCenterTab>('overview');
  const [data, setData] = useState<ControlCenterSnapshot | null>(null);
  const [auditOverride, setAuditOverride] = useState<AuditData | null>(null);
  const [auditLoading, setAuditLoading] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [errorStatus, setErrorStatus] = useState<number | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [activeSupportSession, setActiveSupportSession] = useState<SupportSessionRecord | null>(null);

  const isAdminUser = user?.role?.toUpperCase() === 'ADMIN';

  const refresh = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError('');
    setErrorStatus(null);
    try {
      const snapshot = await fetchControlCenterSnapshot(signal);
      if (signal?.aborted) return;
      setData(snapshot);
      setAuditOverride(null);
      setUpdatedAt(new Date());
    } catch (err) {
      if (signal?.aborted) return;
      if (err instanceof ControlCenterApiError) {
        setErrorStatus(err.status);
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : 'Falha ao consultar o Centro de Controlo.');
      }
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  const handleAuditPageChange = useCallback(async (limit: number, offset: number, source?: string, q?: string) => {
    setAuditLoading(true);
    setError('');
    setErrorStatus(null);
    try {
      const nextAudit = await fetchControlCenterAudit(limit, offset, undefined, source, q);
      setAuditOverride(nextAudit);
    } catch (err) {
      if (err instanceof ControlCenterApiError) {
        setErrorStatus(err.status);
        setError(err.message);
      } else {
        setError(err instanceof Error ? err.message : 'Falha ao paginar auditoria.');
      }
    } finally {
      setAuditLoading(false);
    }
  }, []);

  const handleDownloadExport = async (kind: 'config' | 'diagnostics') => {
    try {
      const payload = await fetchSanitizedExport(kind);
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `aegisbox-${kind}.json`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : `Falha ao exportar ${kind}.`);
    }
  };

  useEffect(() => {
    if (!isAuthenticated || !user?.id) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => controller.abort();
  }, [isAuthenticated, user?.id, refresh]);

  if (!isAuthenticated || !user?.id) {
    return null;
  }

  const visibleTabs = BASE_TABS.filter((t) => !t.adminOnly || isAdminUser);

  return (
    <main className="bg-surface-canvas text-text-primary h-full w-full overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 md:px-7">
        <header className="relative overflow-hidden rounded-2xl border border-slate-800/80 border-t-2 border-t-amber-400/75 bg-gradient-to-r from-[#0B1736] via-[#11244A] to-[#0D2F3A] px-5 py-4 text-slate-100 shadow-md">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 w-1/2 bg-cover bg-center opacity-35"
            style={{ backgroundImage: "url('/assets/aegisbox/aegisbox-hero-vault.png')" }}
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#0B1736] via-[#11244A]/85 to-transparent"
          />
          <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3.5">
              <img
                src="/assets/aegisbox/aegisbox-emblem.png"
                alt="AegisBox Europe"
                className="h-10 w-10 shrink-0 rounded-xl object-cover shadow-md ring-1 ring-amber-300/40"
              />
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-300">
                  AEGISBOX EUROPE · CONTROL CENTER
                </div>
                <h1 className="mt-0.5 text-lg font-semibold tracking-tight text-white sm:text-xl">
                  Centro de Controlo v2.1
                </h1>
                <p className="text-xs text-slate-300">
                  IA Privada · Resiliência Cibernética · Soberania Digital · Conformidade Europeia.
                </p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {data?.platform && (
                <select
                  aria-label="Perfil de hardware"
                  value={data.platform.deployment_profile}
                  onChange={(e) =>
                    void updatePlatformConfig({ deployment_profile: e.target.value }).then(() =>
                      refresh(),
                    )
                  }
                  className="rounded-lg border border-white/20 bg-slate-900/90 px-2.5 py-1.5 text-xs text-slate-100 shadow-sm outline-none focus:border-blue-400"
                >
                  <option value="unconfigured">Perfil: não definido</option>
                  <option value="entry_16gb">Entry — 16 GB Micro-PC</option>
                  <option value="mid_32gb">Mid — 32 GB Micro-PC</option>
                  <option value="enterprise_64gb">Enterprise — 64 GB+</option>
                </select>
              )}
              <Button
                variant="outline"
                size="sm"
                onClick={() => void handleDownloadExport('diagnostics')}
                className="border-white/20 bg-white/10 text-white hover:bg-white/20 hover:text-white"
              >
                <Download className="size-4" />
                Diagnóstico
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={loading}
                onClick={() => void refresh()}
                className="border-white/20 bg-white/10 text-white hover:bg-white/20 hover:text-white"
              >
                {loading ? <Spinner className="size-4" /> : <RefreshCw className="size-4" />}
                Atualizar
              </Button>
            </div>
          </div>
        </header>

        <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
          <nav
            aria-label="Secções do Centro de Controlo"
            className="border-border-light bg-surface-primary flex w-full shrink-0 flex-col gap-4 rounded-2xl border p-3 shadow-xs lg:sticky lg:top-5 lg:w-60"
          >
            {NAV_GROUPS.map((grp) => {
              const groupTabs = visibleTabs.filter((t) => t.group === grp.id);
              return (
                <div key={grp.id} className="flex flex-col gap-1">
                  <div className="text-text-secondary px-2.5 text-[10px] font-semibold uppercase tracking-[0.14em]">
                    {grp.label}
                  </div>
                  <div className="flex flex-wrap gap-1 lg:flex-col">
                    {groupTabs.map((tab) => {
                      const Icon = tab.icon;
                      const active = activeTab === tab.id;
                      return (
                        <Button
                          key={tab.id}
                          type="button"
                          variant={active ? 'default' : 'ghost'}
                          size="sm"
                          aria-pressed={active}
                          onClick={() => setActiveTab(tab.id)}
                          className={`gap-2 rounded-xl lg:w-full lg:justify-start ${
                            active
                              ? 'bg-slate-900 text-white hover:bg-slate-800 dark:bg-blue-600 dark:text-white dark:hover:bg-blue-500'
                              : 'text-text-secondary hover:text-text-primary'
                          }`}
                        >
                          <Icon className="h-4 w-4 shrink-0" />
                          <span className="truncate">{tab.label}</span>
                          {tab.adminOnly && (
                            <span
                              className={`ml-auto rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                                active
                                  ? 'bg-white/20 text-white'
                                  : 'bg-indigo-500/15 text-indigo-700 dark:text-indigo-300'
                              }`}
                            >
                              Admin
                            </span>
                          )}
                        </Button>
                      );
                    })}
                  </div>
                </div>
              );
            })}
          </nav>

          <div className="flex min-w-0 flex-1 flex-col gap-5">
            {isAdminUser && activeSupportSession && (
              <div
                data-testid="active-support-session-banner"
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/50 bg-amber-500/15 px-4 py-2.5 text-xs text-amber-900 dark:text-amber-100"
              >
                <span>
                  <strong>Sessão de suporte ativa</strong> ({activeSupportSession.code_prefix}) — motivo: {activeSupportSession.reason}
                </span>
                <Button
                  size="sm"
                  variant="destructive"
                  onClick={() => {
                    void revokeSupportSession(activeSupportSession.id)
                      .then(() => setActiveSupportSession(null))
                      .catch((e) => setError(e instanceof Error ? e.message : 'Erro ao cortar sessão.'));
                  }}
                >
                  Cortar sessão
                </Button>
              </div>
            )}
            {error && (
              <div
                role="alert"
                data-testid="control-center-error"
                className="border-red-500/30 bg-red-500/5 flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4 text-sm"
              >
                <div>
                  <strong>{errorStatus ? `HTTP ${errorStatus}: ` : ''}</strong>
                  {error}
                </div>
                {errorStatus !== 401 && errorStatus !== 403 && (
                  <Button variant="outline" size="sm" onClick={() => void refresh()}>
                    Tentar novamente
                  </Button>
                )}
              </div>
            )}

            {loading && !data && (
              <div
                data-testid="control-center-loading"
                className="text-text-secondary flex items-center gap-2 py-12 text-sm"
              >
                <Spinner className="size-4" /> A recolher telemetria administrativa do AegisBox…
              </div>
            )}

            {data && (
              <>
                {activeTab === 'overview' && (
                  <OverviewSection snapshot={data} onSelectTab={setActiveTab} />
                )}
                {activeTab === 'infrastructure' && (
                  <InfrastructureSection data={data.infrastructure} />
                )}
                {activeTab === 'models' && (
                  <ModelsSection data={data.models} onRefresh={() => refresh()} />
                )}
                {activeTab === 'knowledge' && <KnowledgeSection data={data.knowledge} />}
                {activeTab === 'adaptive-ingestion' && (
                  <AdaptiveIngestionSection
                    data={data.adaptive_ingestion}
                    onRefresh={() => refresh()}
                  />
                )}
                {activeTab === 'knowledge-graph' && (
                  <KnowledgeGraphSection data={data.knowledge_graph} onRefresh={() => refresh()} />
                )}
                {activeTab === 'document-intelligence' && (
                  <DocumentIntelligenceSection
                    data={data.document_intelligence}
                    onRefresh={() => refresh()}
                  />
                )}
                {activeTab === 'security' && (
                  <SecuritySection data={data.security} onRefresh={() => refresh()} />
                )}
                {activeTab === 'ai-security' && (
                  <AISecuritySection data={data.ai_security} onRefresh={() => refresh()} />
                )}
                {activeTab === 'compliance' && (
                  <ComplianceSection data={data.compliance} onRefresh={() => refresh()} />
                )}
                {activeTab === 'sovereignty' && (
                  <SovereigntySection data={data.sovereignty} onRefresh={() => refresh()} />
                )}
                {activeTab === 'audit' && (
                  <AuditSection
                    data={auditOverride ?? data.audit}
                    loading={auditLoading}
                    onPageChange={handleAuditPageChange}
                  />
                )}
                {activeTab === 'users' && isAdminUser && <UsersSection />}
                {activeTab === 'updates' && isAdminUser && <UpdatesSection />}
                {activeTab === 'support' && isAdminUser && (
                  <SupportSection onActiveSessionChange={setActiveSupportSession} />
                )}

                <footer className="text-text-secondary flex flex-wrap items-center justify-between gap-2 pb-4 text-xs">
                  <span className="flex items-center gap-2">
                    <Clock3 className="h-3.5 w-3.5" /> Última atualização:{' '}
                    {updatedAt?.toLocaleString('pt-PT') ?? '—'}
                  </span>
                  <span>AEGISBOX Control Center · v{data.version}</span>
                </footer>
              </>
            )}
          </div>
        </div>
      </div>
    </main>
  );
}
