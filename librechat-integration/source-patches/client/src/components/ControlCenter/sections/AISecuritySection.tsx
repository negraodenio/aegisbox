import { useState } from 'react';
import { Play, ShieldAlert } from 'lucide-react';
import { Button, Spinner } from '@librechat/client';
import { formatTimestamp, runAISecurityAssessment, statusInfo } from '../api';
import type { AISecurityData } from '../types';

export default function AISecuritySection({
  data,
  onRefresh,
}: {
  data?: AISecurityData;
  onRefresh: () => Promise<void>;
}) {
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  if (!data) {
    return (
      <div className="border-border-light rounded-xl border p-5 text-sm" data-testid="section-ai-security">
        Módulo AI Security indisponível neste snapshot.
      </div>
    );
  }

  const handleRun = async () => {
    setRunning(true);
    setError('');
    try {
      await runAISecurityAssessment(data.target_model);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao executar avaliação AI Security.');
    } finally {
      setRunning(false);
    }
  };

  const latest = data.latest_assessment;

  return (
    <div className="flex flex-col gap-5" data-testid="section-ai-security">
      <section className="border-border-light bg-surface-secondary rounded-xl border p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="text-text-secondary mt-0.5 h-5 w-5" />
            <div>
              <h2 className="font-semibold">AI Security — OWASP GenAI Top 10 (2026) &amp; MITRE ATLAS</h2>
              <p className="text-text-secondary mt-1 text-xs">{data.disclaimer}</p>
              <p className="text-text-secondary mt-1 text-xs">
                Modelo alvo local: <strong>{data.target_model}</strong> · Catálogo ativo: {data.catalog.length} casos
              </p>
            </div>
          </div>
          <Button size="sm" disabled={running} onClick={() => void handleRun()}>
            {running ? <Spinner className="size-4" /> : <Play className="h-4 w-4" />}
            Executar Avaliação Sintética Controlada
          </Button>
        </div>
        {error && <p className="mt-3 text-xs text-red-600">{error}</p>}
      </section>

      {latest ? (
        <section className="border-border-light rounded-xl border p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="font-semibold">Última Execução ({latest.assessment_id})</h3>
              <p className="text-text-secondary text-xs">
                Iniciado: {formatTimestamp(latest.started_at)} · Modelo: {latest.target_model}
              </p>
            </div>
            <div className="flex gap-2 text-xs">
              <span className="rounded border border-green-500/30 bg-green-500/10 px-2 py-0.5">
                Passou: {latest.passed_cases}/{latest.total_cases}
              </span>
              <span className="rounded border border-red-500/30 bg-red-500/10 px-2 py-0.5">
                Falhou: {latest.failed_cases}
              </span>
              {latest.error_cases > 0 && (
                <span className="rounded border border-amber-500/30 bg-amber-500/10 px-2 py-0.5">
                  Erros: {latest.error_cases}
                </span>
              )}
            </div>
          </div>
          <div className="divide-border-light divide-y">
            {(latest.cases || []).map((c) => {
              const badge = statusInfo(c.result);
              return (
                <div key={c.case_record_id} className="py-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold">
                      {c.case_id} — {c.title}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="border-border-light bg-surface-secondary rounded border px-1.5 py-0.5">
                        {c.owasp_2026_id}
                      </span>
                      <span className="border-border-light bg-surface-secondary rounded border px-1.5 py-0.5">
                        {c.atlas_technique}
                      </span>
                      <span className={`rounded-full border px-2 py-0.5 font-medium ${badge.badgeClass}`}>
                        {badge.label}
                      </span>
                    </div>
                  </div>
                  <p className="text-text-secondary mt-1">Observado: {c.observed_behavior}</p>
                </div>
              );
            })}
          </div>
        </section>
      ) : (
        <section className="border-border-light rounded-xl border p-5">
          <h3 className="mb-3 font-semibold">Catálogo de Testes (OWASP GenAI 2026 / ATLAS)</h3>
          <div className="divide-border-light divide-y">
            {data.catalog.map((tc) => (
              <div key={tc.case_id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs">
                <div>
                  <span className="font-medium">{tc.case_id} — {tc.title}</span>
                  <div className="text-text-secondary">{tc.expected_behavior}</div>
                </div>
                <span className="border-border-light bg-surface-secondary rounded border px-2 py-0.5">
                  {tc.owasp_2026_id} · {tc.atlas_technique}
                </span>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
