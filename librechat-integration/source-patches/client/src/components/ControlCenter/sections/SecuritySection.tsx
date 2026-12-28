import { useEffect, useState } from 'react';
import { Lock, Play, ShieldAlert } from 'lucide-react';
import { Button } from '@librechat/client';
import {
  fetchSecurityFindings,
  formatTimestamp,
  statusInfo,
  triggerSecurityScan,
  updateFindingStatus,
} from '../api';
import type { SecurityData, SecurityFindingRecord } from '../types';

export default function SecuritySection({
  data,
  onRefresh,
}: {
  data: SecurityData;
  onRefresh?: () => Promise<void>;
}) {
  const globalBadge = statusInfo(data.status);
  const correlationBadge = statusInfo(data.correlation_engine?.status);
  const [selectedTarget, setSelectedTarget] = useState(data.targets?.[0]?.target_id || 'staging-synthetic-app');
  const [busyScanner, setBusyScanner] = useState('');
  const [actionMsg, setActionMsg] = useState('');
  const [severityFilter, setSeverityFilter] = useState('');
  const [findings, setFindings] = useState<SecurityFindingRecord[]>([]);

  useEffect(() => {
    let active = true;
    fetchSecurityFindings(severityFilter ? { severity: severityFilter } : undefined)
      .then((res) => {
        if (active) setFindings(res.findings || []);
      })
      .catch(() => {
        if (active) setFindings([]);
      });
    return () => {
      active = false;
    };
  }, [severityFilter, data.findings_summary?.total, data.jobs?.length]);

  const handleRunScan = async (scannerId: string) => {
    setBusyScanner(scannerId);
    setActionMsg('');
    try {
      const resp = await triggerSecurityScan(scannerId, selectedTarget);
      setActionMsg(`Scan ${scannerId} agendado (${resp.job.job_id}). Aguarde execução do worker.`);
      if (onRefresh) await onRefresh();
    } catch (err) {
      setActionMsg(err instanceof Error ? err.message : 'Falha ao agendar scan.');
    } finally {
      setBusyScanner('');
    }
  };

  const handleFindingStatus = async (fid: string, st: string) => {
    await updateFindingStatus(fid, st, 'Atualizado via Control Center');
    const next = await fetchSecurityFindings(severityFilter ? { severity: severityFilter } : undefined);
    setFindings(next.findings || []);
    if (onRefresh) await onRefresh();
  };

  return (
    <div className="flex flex-col gap-5" data-testid="section-security">
      <section className="border-border-light bg-surface-secondary rounded-xl border p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <ShieldAlert className="text-text-secondary h-5 w-5" />
            <div>
              <h2 className="font-semibold">Security Intelligence Engine — Scanners, SBOM &amp; Correlação</h2>
              <p className="text-text-secondary mt-0.5 text-xs">{data.notes}</p>
            </div>
          </div>
          <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${globalBadge.badgeClass}`}>
            {globalBadge.label}
          </span>
        </div>

        <div className="text-text-secondary mt-3 flex flex-wrap items-center gap-4 text-xs">
          <span className="flex items-center gap-1.5">
            <Lock className="h-3.5 w-3.5" />
            Execução isolada: <strong>scanner_worker externo (sem Docker socket)</strong>
          </span>
          {data.correlation_engine && (
            <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${correlationBadge.badgeClass}`}>
              Correlação v{data.correlation_engine.normalized_schema_version}: {data.correlation_engine.active_alerts_count} regra(s)
            </span>
          )}
          {data.targets && data.targets.length > 0 && (
            <label className="flex items-center gap-1.5">
              <span>Alvo fidedigno:</span>
              <select
                aria-label="Alvo fidedigno"
                value={selectedTarget}
                onChange={(e) => setSelectedTarget(e.target.value)}
                className="border-border-light bg-surface-primary rounded border px-2 py-1 text-xs"
              >
                {data.targets.map((t) => (
                  <option key={t.target_id} value={t.target_id}>
                    {t.target_id} ({t.name})
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
        {actionMsg && <p className="mt-2 text-xs text-blue-600 dark:text-blue-300">{actionMsg}</p>}
      </section>

      <section className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        {data.scanners.map((scanner) => {
          const badge = statusInfo(scanner.status);
          const runnable = !['wazuh', 'suricata', 'zeek'].includes(scanner.id) && scanner.ready;
          return (
            <div key={scanner.id} className="border-border-light rounded-xl border p-4">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="text-base font-semibold">{scanner.name}</h3>
                  <div className="text-text-secondary text-xs">
                    {scanner.category} {scanner.version ? `· v${scanner.version}` : ''}
                  </div>
                </div>
                <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.badgeClass}`}>
                  {badge.label}
                </span>
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-3 text-xs">
                <div className="min-w-0">
                  <dt className="text-text-secondary">Classe</dt>
                  <dd className="truncate font-medium" title={scanner.deployment_class}>
                    {scanner.deployment_class.replace(/_/g, ' ')}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-text-secondary">RAM Mín. Est.</dt>
                  <dd className="truncate font-medium">{scanner.min_ram_gb} GB</dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-text-secondary">Último Scan</dt>
                  <dd className="truncate font-medium">
                    {scanner.last_scan_at ? formatTimestamp(scanner.last_scan_at) : 'Nunca'}
                  </dd>
                </div>
                <div className="min-w-0">
                  <dt className="text-text-secondary">Achados</dt>
                  <dd className="truncate font-medium">{scanner.findings ?? '—'}</dd>
                </div>
              </dl>
              <div className="border-border-light mt-3 flex items-center justify-between gap-2 border-t pt-3">
                <span className="text-text-secondary truncate text-[11px]">{scanner.integration_notes}</span>
                {runnable && onRefresh && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busyScanner === scanner.id}
                    onClick={() => void handleRunScan(scanner.id)}
                  >
                    <Play className="h-3 w-3" />
                    Executar
                  </Button>
                )}
              </div>
            </div>
          );
        })}
      </section>

      {data.correlations && data.correlations.length > 0 && (
        <section className="border-border-light rounded-xl border p-5">
          <h3 className="mb-3 font-semibold">Correlações Determinísticas ({data.correlations.length})</h3>
          <div className="divide-border-light divide-y text-xs">
            {data.correlations.map((c) => (
              <div key={c.correlation_id} className="py-2.5">
                <div className="font-semibold">
                  [{c.rule_id}] {c.title} ({c.severity})
                </div>
                <div className="text-text-secondary mt-0.5">{c.recommendation}</div>
              </div>
            ))}
          </div>
        </section>
      )}

      {data.sboms && data.sboms.length > 0 && (
        <section className="border-border-light rounded-xl border p-5">
          <h3 className="mb-3 font-semibold">Artefactos SBOM Gerados ({data.sboms.length})</h3>
          <div className="divide-border-light divide-y text-xs">
            {data.sboms.map((s) => (
              <div key={s.sbom_id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>
                  <strong>{s.asset_id}</strong> · {s.format} · {s.component_count} componentes
                </span>
                <span className="text-text-secondary font-mono">sha256:{s.sha256.slice(0, 16)}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="border-border-light rounded-xl border p-5">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold">Repositório Persistente de Achados ({data.findings_summary?.total ?? findings.length})</h3>
          <select
            aria-label="Filtrar severidade"
            value={severityFilter}
            onChange={(e) => setSeverityFilter(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2 py-1 text-xs"
          >
            <option value="">Todas as severidades</option>
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>
        {findings.length ? (
          <div className="divide-border-light divide-y text-xs">
            {findings.slice(0, 25).map((f) => (
              <div key={f.finding_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5">
                <div className="min-w-0 flex-1">
                  <div className="font-semibold">
                    [{f.severity.toUpperCase()} · {f.priority_score}] {f.title}
                  </div>
                  <div className="text-text-secondary">
                    Scanner: {f.scanner_id} · Alvo: {f.asset_id}
                    {f.fixed_version ? ` · Correção: ${f.fixed_version}` : ''}
                  </div>
                </div>
                <select
                  aria-label={`Estado ${f.finding_id}`}
                  value={f.remediation_status}
                  onChange={(e) => void handleFindingStatus(f.finding_id, e.target.value)}
                  className="border-border-light bg-surface-primary rounded border px-2 py-1 text-xs"
                >
                  <option value="open">open</option>
                  <option value="in_progress">in_progress</option>
                  <option value="resolved">resolved</option>
                  <option value="accepted_risk">accepted_risk</option>
                  <option value="false_positive">false_positive</option>
                </select>
              </div>
            ))}
          </div>
        ) : (
          <p className="text-text-secondary text-xs">Sem achados registados ou correspondentes ao filtro.</p>
        )}
      </section>
    </div>
  );
}
