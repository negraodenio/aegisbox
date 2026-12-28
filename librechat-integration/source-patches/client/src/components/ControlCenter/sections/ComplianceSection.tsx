import { useState } from 'react';
import { ClipboardCheck, Download, Plus } from 'lucide-react';
import { Button } from '@librechat/client';
import {
  addComplianceEvidence,
  fetchComplianceMarkdownReport,
  statusInfo,
  updateComplianceControl,
} from '../api';
import type { ComplianceData } from '../types';

export default function ComplianceSection({
  data,
  onRefresh,
}: {
  data?: ComplianceData | null;
  onRefresh: () => Promise<void>;
}) {
  const [selectedFw, setSelectedFw] = useState<string>('ALL');
  const [busyId, setBusyId] = useState<string>('');
  const [evTitle, setEvTitle] = useState('');
  const [evRef, setEvRef] = useState('');
  const [evCtrl, setEvCtrl] = useState('');
  const [msg, setMsg] = useState('');

  if (!data) {
    return (
      <div className="border-border-light rounded-xl border p-5 text-sm" data-testid="section-compliance">
        Dados de Compliance Intelligence indisponíveis neste snapshot.
      </div>
    );
  }

  const controls = selectedFw === 'ALL'
    ? data.controls
    : data.controls.filter((c) => c.framework_id === selectedFw);

  const handleStatusChange = async (controlId: string, nextStatus: string, gapsText: string, remAction: string) => {
    setBusyId(controlId);
    setMsg('');
    try {
      await updateComplianceControl(controlId, {
        assessment_status: nextStatus,
        gaps_text: gapsText,
        remediation_action: remAction,
      });
      await onRefresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Erro ao atualizar controlo.');
    } finally {
      setBusyId('');
    }
  };

  const handleAddEvidence = async () => {
    const targetId = evCtrl || controls[0]?.control_id;
    if (!targetId || !evTitle.trim() || !evRef.trim()) return;
    setBusyId('evidence');
    setMsg('');
    try {
      await addComplianceEvidence(targetId, {
        evidence_type: 'operational_record',
        title: evTitle.trim(),
        reference: evRef.trim(),
      });
      setEvTitle('');
      setEvRef('');
      await onRefresh();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Erro ao anexar evidência.');
    } finally {
      setBusyId('');
    }
  };

  const handleExportMd = async () => {
    try {
      const md = await fetchComplianceMarkdownReport();
      const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'aegisbox-compliance-report.md';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : 'Falha na exportação.');
    }
  };

  return (
    <div className="flex flex-col gap-5" data-testid="section-compliance">
      <section className="border-border-light bg-surface-secondary rounded-xl border p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <ClipboardCheck className="text-text-secondary mt-0.5 h-5 w-5" />
            <div>
              <h2 className="font-semibold">Compliance Intelligence (GDPR · NIS2 · DORA · EU AI Act · ISO 27001)</h2>
              <p className="text-text-secondary mt-1 text-xs">{data.disclaimer}</p>
            </div>
          </div>
          <Button variant="outline" size="sm" onClick={() => void handleExportMd()}>
            <Download className="h-4 w-4" />
            Exportar Relatório Markdown
          </Button>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button size="sm" variant={selectedFw === 'ALL' ? 'default' : 'outline'} onClick={() => setSelectedFw('ALL')}>
            Todos ({data.controls.length})
          </Button>
          {data.frameworks.map((fw) => (
            <Button
              key={fw.framework_id}
              size="sm"
              variant={selectedFw === fw.framework_id ? 'default' : 'outline'}
              onClick={() => setSelectedFw(fw.framework_id)}
            >
              {fw.framework_id} ({fw.total_controls})
            </Button>
          ))}
        </div>
        {msg && <p className="mt-2 text-xs text-red-600">{msg}</p>}
      </section>

      <section className="border-border-light rounded-xl border p-5">
        <h3 className="mb-3 text-sm font-semibold">Anexar Evidência a um Controlo</h3>
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Selecionar controlo"
            value={evCtrl || controls[0]?.control_id || ''}
            onChange={(e) => setEvCtrl(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2 py-1.5 text-xs"
          >
            {data.controls.map((c) => (
              <option key={c.control_id} value={c.control_id}>
                {c.control_id} — {c.title}
              </option>
            ))}
          </select>
          <input
            type="text"
            placeholder="Título da evidência"
            value={evTitle}
            onChange={(e) => setEvTitle(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
          />
          <input
            type="text"
            placeholder="Referência / documento / SHA"
            value={evRef}
            onChange={(e) => setEvRef(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
          />
          <Button size="sm" disabled={busyId === 'evidence'} onClick={() => void handleAddEvidence()}>
            <Plus className="h-3.5 w-3.5" />
            Adicionar Evidência
          </Button>
        </div>
      </section>

      <section className="border-border-light rounded-xl border p-5">
        <div className="divide-border-light divide-y">
          {controls.map((c) => {
            const badge = statusInfo(c.assessment_status);
            return (
              <div key={c.control_id} className="flex flex-wrap items-start justify-between gap-3 py-3 text-xs">
                <div className="min-w-0 flex-1">
                  <div className="font-semibold">
                    [{c.framework_id} · {c.code}] {c.title}
                  </div>
                  <p className="text-text-secondary mt-0.5">{c.requirement_summary}</p>
                  <div className="text-text-secondary mt-1">
                    Evidências: {c.evidence.length} ·{' '}
                    {c.reviewed_at ? `Revisto por ${c.reviewer_id}` : 'Requer revisão humana'}
                  </div>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <span className={`rounded-full border px-2 py-0.5 font-medium ${badge.badgeClass}`}>
                    {badge.label}
                  </span>
                  <select
                    aria-label={`Estado ${c.control_id}`}
                    disabled={busyId === c.control_id}
                    value={c.assessment_status}
                    onChange={(e) =>
                      void handleStatusChange(c.control_id, e.target.value, c.gaps_text, c.remediation_action)
                    }
                    className="border-border-light bg-surface-primary rounded border px-1.5 py-1 text-xs"
                  >
                    {data.valid_statuses.map((st) => (
                      <option key={st} value={st}>
                        {st}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
