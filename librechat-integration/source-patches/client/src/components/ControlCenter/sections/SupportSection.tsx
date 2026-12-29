import { useCallback, useEffect, useState } from 'react';
import {
  Bell,
  Download,
  FileSearch,
  FileText,
  KeyRound,
  LifeBuoy,
  ShieldCheck,
  XCircle,
} from 'lucide-react';
import { Button } from '@librechat/client';
import {
  createSupportSession,
  fetchHealthAlerts,
  fetchMonthlyReport,
  fetchSupportDiagnosticsPreview,
  fetchSupportSessions,
  formatTimestamp,
  revokeSupportSession,
  updateHealthAlertsPolicy,
} from '../api';
import type { HealthAlertRuleMap, HealthAlertsData, SupportSessionRecord, SupportSessionsData } from '../types';

const RULE_LABELS: Array<{ key: keyof HealthAlertRuleMap; label: string }> = [
  { key: 'backup_failed', label: 'Backup falhado' },
  { key: 'disk_high', label: 'Disco acima do limiar (>85%)' },
  { key: 'cert_expiring', label: 'Certificado a expirar (≤30 dias)' },
  { key: 'update_pending_stale', label: 'Atualização pendente (>30 dias)' },
  { key: 'healthcheck_failed', label: 'Healthcheck falhado / rollback' },
];

export default function SupportSection({
  onActiveSessionChange,
}: {
  onActiveSessionChange?: (session: SupportSessionRecord | null) => void;
}) {
  const [sessionsData, setSessionsData] = useState<SupportSessionsData | null>(null);
  const [diagPreview, setDiagPreview] = useState<Record<string, unknown> | null>(null);
  const [alertsData, setAlertsData] = useState<HealthAlertsData | null>(null);
  const [monthlyMd, setMonthlyMd] = useState('');
  const [ttlMinutes, setTtlMinutes] = useState(30);
  const [reason, setReason] = useState('');
  const [issuedCode, setIssuedCode] = useState('');
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');
  const [msg, setMsg] = useState('');

  const loadSessions = useCallback(async () => {
    try {
      const res = await fetchSupportSessions();
      setSessionsData(res);
      onActiveSessionChange?.(res.active_session);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao consultar sessões de suporte.');
    }
  }, [onActiveSessionChange]);

  const loadAlerts = useCallback(async () => {
    try {
      const res = await fetchHealthAlerts();
      if (res && res.policy && res.policy.rules) {
        setAlertsData(res);
      }
    } catch {
      // Keep UI functional when alerts endpoint is unavailable in older mocks
    }
  }, []);

  useEffect(() => {
    void loadSessions();
    void loadAlerts();
  }, [loadSessions, loadAlerts]);

  const handleToggleAlertsOptIn = async (nextEnabled: boolean) => {
    setBusy('alerts');
    setErr('');
    setMsg('');
    try {
      const res = await updateHealthAlertsPolicy({ enabled: nextEnabled });
      setAlertsData(res);
      setMsg(
        nextEnabled
          ? 'Alertas opt-in de saúde ativados (apenas metadados, registado na auditoria).'
          : 'Alertas opt-in de saúde desativados (registado na auditoria).',
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao atualizar política de alertas.');
    } finally {
      setBusy('');
    }
  };

  const handleToggleAlertRule = async (key: keyof HealthAlertRuleMap, nextValue: boolean) => {
    setBusy(`rule-${key}`);
    setErr('');
    try {
      const res = await updateHealthAlertsPolicy({ rules: { [key]: nextValue } });
      setAlertsData(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao atualizar regra de alerta.');
    } finally {
      setBusy('');
    }
  };

  const handlePreviewMonthlyMd = async () => {
    setBusy('rep-md');
    setErr('');
    setMsg('');
    try {
      const md = (await fetchMonthlyReport('markdown')) as string;
      setMonthlyMd(md);
      setMsg('Relatório mensal gerado localmente. O envio é sempre decisão do cliente.');
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao gerar relatório mensal.');
    } finally {
      setBusy('');
    }
  };

  const handleDownloadMonthly = async (format: 'pdf' | 'json') => {
    setBusy(`rep-${format}`);
    setErr('');
    try {
      const data = await fetchMonthlyReport(format);
      const blob =
        format === 'pdf'
          ? (data as Blob)
          : new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `aegisbox-relatorio-mensal.${format}`;
      a.click();
      URL.revokeObjectURL(url);
      setMsg(`Relatório mensal (${format.toUpperCase()}) transferido localmente.`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao descarregar relatório mensal.');
    } finally {
      setBusy('');
    }
  };

  const handleGenerateDiag = async () => {
    setBusy('diag');
    setErr('');
    setMsg('');
    try {
      const bundle = await fetchSupportDiagnosticsPreview();
      setDiagPreview(bundle);
      setMsg('Pré-visualização gerada. Reveja antes de enviar — sem conteúdo do cliente.');
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao gerar diagnóstico.');
    } finally {
      setBusy('');
    }
  };

  const handleDownloadDiag = () => {
    if (!diagPreview) return;
    const blob = new Blob([JSON.stringify(diagPreview, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `aegisbox-diagnostico-sem-conteudo.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCreateSession = async () => {
    setBusy('create');
    setErr('');
    setMsg('');
    try {
      const res = await createSupportSession(ttlMinutes, reason);
      setIssuedCode(res.temporary_code);
      setReason('');
      setMsg(`Sessão temporária aberta por ${ttlMinutes} minutos. Pode cortá-la a qualquer momento.`);
      await loadSessions();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao gerar código temporário.');
    } finally {
      setBusy('');
    }
  };

  const handleRevoke = async (sessionId: string) => {
    setBusy(`rev-${sessionId}`);
    setErr('');
    setMsg('');
    try {
      await revokeSupportSession(sessionId);
      setIssuedCode('');
      setMsg('Sessão de suporte cortada imediatamente e registada na auditoria.');
      await loadSessions();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao cortar sessão.');
    } finally {
      setBusy('');
    }
  };

  const active = sessionsData?.active_session || null;

  return (
    <div className="flex flex-col gap-5" data-testid="section-support">
      <div>
        <h2 className="flex items-center gap-2 text-base font-semibold">
          <LifeBuoy className="h-4 w-4" /> Suporte Consentido &amp; Diagnóstico sem Conteúdo
        </h2>
        <p className="text-text-secondary text-xs">
          Sem VPN permanente, sem contas de fornecedor pré-criadas e sem envio automático de dados.
        </p>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-800 dark:text-emerald-200">
          {msg}
        </div>
      )}
      {err && (
        <div role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-700 dark:text-red-300">
          {err}
        </div>
      )}

      {/* Active session alert card */}
      {active && (
        <section
          data-testid="support-active-card"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/50 bg-amber-500/10 p-4 text-xs"
        >
          <div>
            <div className="font-semibold text-amber-900 dark:text-amber-100">
              Sessão de suporte ativa ({active.code_prefix})
            </div>
            <div className="text-text-secondary mt-0.5">
              Motivo: {active.reason} · Expira em: {formatTimestamp(active.expires_at)} · Acessos: {active.access_count}
            </div>
          </div>
          <Button
            size="sm"
            variant="destructive"
            disabled={busy === `rev-${active.id}`}
            onClick={() => void handleRevoke(active.id)}
          >
            <XCircle className="h-3.5 w-3.5" /> Cortar sessão imediatamente
          </Button>
        </section>
      )}

      {/* Temporary code one-time display */}
      {issuedCode && (
        <section className="border-border-light bg-surface-secondary rounded-xl border p-4 text-xs">
          <div className="font-semibold">Código temporário (exibido apenas uma vez):</div>
          <div
            data-testid="support-issued-code"
            className="bg-surface-primary mt-2 inline-block rounded border px-3 py-1.5 font-mono text-base font-bold tracking-wider"
          >
            {issuedCode}
          </div>
        </section>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Content-free diagnostics */}
        <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <FileSearch className="h-4 w-4" /> Diagnóstico de Suporte sem Conteúdo
          </h3>
          <p className="text-text-secondary mt-1 text-xs">
            Inclui apenas versões, saúde (disco/RAM/temperatura), estado de backups/atualizações e logs redigidos. Nunca inclui documentos, conversas, perguntas ou nomes de ficheiros.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy === 'diag'} onClick={() => void handleGenerateDiag()}>
              <ShieldCheck className="h-3.5 w-3.5" /> Gerar pré-visualização
            </Button>
            {diagPreview && (
              <Button size="sm" variant="outline" onClick={handleDownloadDiag}>
                <Download className="h-3.5 w-3.5" /> Descarregar JSON
              </Button>
            )}
          </div>
          {diagPreview && (
            <pre
              data-testid="support-diagnostics-preview"
              className="border-border-light bg-surface-primary mt-3 max-h-64 overflow-auto rounded border p-3 font-mono text-[11px]"
            >
              {JSON.stringify(diagPreview, null, 2)}
            </pre>
          )}
        </section>

        {/* Consented temporary remote session */}
        <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <KeyRound className="h-4 w-4" /> Sessão Remota Consentida (Temporária)
          </h3>
          <div className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
            <label className="flex flex-col gap-1">
              <span className="text-text-secondary">Validade</span>
              <select
                aria-label="Validade da sessão de suporte"
                value={ttlMinutes}
                onChange={(e) => setTtlMinutes(Number(e.target.value))}
                className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5"
              >
                <option value={15}>15 minutos</option>
                <option value={30}>30 minutos (recomendado)</option>
                <option value={60}>60 minutos</option>
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-text-secondary">Motivo</span>
              <input
                type="text"
                aria-label="Motivo da sessão de suporte"
                value={reason}
                placeholder="Ex.: verificar backup semanal"
                onChange={(e) => setReason(e.target.value)}
                className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5"
              />
            </label>
          </div>
          <div className="mt-3">
            <Button size="sm" disabled={busy === 'create'} onClick={() => void handleCreateSession()}>
              Gerar código temporário
            </Button>
          </div>
        </section>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Opt-in health alerts */}
        <section
          data-testid="support-alerts-panel"
          className="border-border-light bg-surface-secondary rounded-xl border p-4"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="flex items-center gap-2 text-sm font-semibold">
              <Bell className="h-4 w-4" /> Alertas de Saúde (Opt-in)
            </h3>
            <label className="flex items-center gap-2 text-xs">
              <input
                type="checkbox"
                aria-label="Ativar alertas de saúde opt-in"
                checked={Boolean(alertsData?.policy?.enabled)}
                disabled={busy === 'alerts' || !alertsData}
                onChange={(e) => void handleToggleAlertsOptIn(e.target.checked)}
              />
              <span>{alertsData?.policy?.enabled ? 'Ativos' : 'Desativados'}</span>
            </label>
          </div>
          <p className="text-text-secondary mt-1 text-xs">
            Desativados por omissão e auditados. Contêm apenas metadados de saúde (nunca documentos, conversas, perguntas ou nomes de ficheiros).
          </p>
          {alertsData?.policy?.rules && (
            <>
              <div className="mt-3 grid grid-cols-1 gap-1.5 text-xs">
                {RULE_LABELS.map(({ key, label }) => (
                  <label key={key} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      aria-label={label}
                      checked={Boolean(alertsData.policy.rules[key])}
                      disabled={busy === `rule-${key}`}
                      onChange={(e) => void handleToggleAlertRule(key, e.target.checked)}
                    />
                    <span>{label}</span>
                  </label>
                ))}
              </div>
              <div className="mt-3 text-xs">
                <div className="font-semibold">
                  Alertas ativos: {alertsData.triggered_count ?? 0}
                </div>
                {(alertsData.alerts || []).length === 0 ? (
                  <div className="text-text-secondary mt-1">Sem alertas de saúde ativos neste momento.</div>
                ) : (
                  <ul className="mt-1 space-y-1">
                    {(alertsData.alerts || []).map((al) => (
                      <li
                        key={al.rule}
                        className="rounded border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px]"
                      >
                        <strong>{al.title}</strong> — {al.detail}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </>
          )}
        </section>

        {/* Local 1-page monthly report */}
        <section
          data-testid="support-monthly-report-panel"
          className="border-border-light bg-surface-secondary rounded-xl border p-4"
        >
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <FileText className="h-4 w-4" /> Relatório Mensal (1 página — gerado localmente)
          </h3>
          <p className="text-text-secondary mt-1 text-xs">
            Resume uptime, backups, atualizações aplicadas, tamanho da memória corporativa, utilização agregada e incidentes. O envio é decisão exclusiva do cliente.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy === 'rep-md'} onClick={() => void handlePreviewMonthlyMd()}>
              <FileSearch className="h-3.5 w-3.5" /> Pré-visualizar Markdown
            </Button>
            <Button size="sm" variant="outline" disabled={busy === 'rep-pdf'} onClick={() => void handleDownloadMonthly('pdf')}>
              <Download className="h-3.5 w-3.5" /> Descarregar PDF
            </Button>
            <Button size="sm" variant="outline" disabled={busy === 'rep-json'} onClick={() => void handleDownloadMonthly('json')}>
              <Download className="h-3.5 w-3.5" /> Descarregar JSON
            </Button>
          </div>
          {monthlyMd && (
            <pre
              data-testid="support-monthly-report-preview"
              className="border-border-light bg-surface-primary mt-3 max-h-64 overflow-auto whitespace-pre-wrap rounded border p-3 font-mono text-[11px]"
            >
              {monthlyMd}
            </pre>
          )}
        </section>
      </div>

      {/* Audit History */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <h3 className="text-sm font-semibold">Histórico de Sessões de Suporte</h3>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-text-secondary border-border-light border-b">
              <tr>
                <th className="py-1.5">Código</th>
                <th className="py-1.5">Estado</th>
                <th className="py-1.5">Início</th>
                <th className="py-1.5">Fim / Expira</th>
                <th className="py-1.5">Motivo</th>
                <th className="py-1.5 text-right">Acessos</th>
              </tr>
            </thead>
            <tbody>
              {(sessionsData?.sessions || []).map((s) => (
                <tr key={s.id} className="border-border-light/50 border-b">
                  <td className="py-1.5 font-mono">{s.code_prefix}</td>
                  <td className="py-1.5">{s.status}</td>
                  <td className="py-1.5 whitespace-nowrap">{formatTimestamp(s.created_at)}</td>
                  <td className="py-1.5 whitespace-nowrap">{formatTimestamp(s.ended_at || s.expires_at)}</td>
                  <td className="py-1.5">{s.reason}</td>
                  <td className="py-1.5 text-right">{s.access_count}</td>
                </tr>
              ))}
              {(sessionsData?.sessions?.length || 0) === 0 && (
                <tr>
                  <td colSpan={6} className="text-text-secondary py-4 text-center">
                    Nenhuma sessão de suporte registada.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
