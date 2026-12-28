import { useState } from 'react';
import { Check, FileSearch, GitCompare, X } from 'lucide-react';
import { Button } from '@librechat/client';
import {
  analyzeDocumentIntelligence,
  compareDocIntelDocuments,
  decideDocIntelFinding,
  formatTimestamp,
  statusInfo,
} from '../api';
import type { DocumentIntelligenceData } from '../types';

export default function DocumentIntelligenceSection({
  data,
  onRefresh,
}: {
  data?: DocumentIntelligenceData;
  onRefresh: () => Promise<void> | void;
}) {
  const readyDocs = (data?.documents || []).filter((d) => d.status === 'ready');
  const [selectedDocId, setSelectedDocId] = useState(readyDocs[0]?.id || '');
  const [reviewType, setReviewType] = useState('auto');
  const [compareLeft, setCompareLeft] = useState(readyDocs[0]?.id || '');
  const [compareRight, setCompareRight] = useState(readyDocs[1]?.id || readyDocs[0]?.id || '');
  const [compareOut, setCompareOut] = useState<Awaited<ReturnType<typeof compareDocIntelDocuments>> | null>(null);
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');

  if (!data || !data.available) {
    return (
      <div className="border-border-light bg-surface-secondary rounded-xl border p-6 text-sm" data-testid="section-document-intelligence">
        Módulo Document Intelligence indisponível nesta instância.
      </div>
    );
  }

  const handleAnalyze = async () => {
    if (!selectedDocId) return;
    setBusy('analyze');
    setErr('');
    try {
      await analyzeDocumentIntelligence({ document_id: selectedDocId, review_type: reviewType });
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro na análise.');
    } finally {
      setBusy('');
    }
  };

  const handleDecision = async (fid: string, decision: 'ACCEPTED' | 'REJECTED') => {
    setBusy(`${decision}-${fid}`);
    setErr('');
    try {
      await decideDocIntelFinding(fid, decision, `Decisão registada via Control Center (${decision}).`);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao gravar decisão.');
    } finally {
      setBusy('');
    }
  };

  const handleCompare = async () => {
    if (!compareLeft || !compareRight) return;
    setBusy('compare');
    setErr('');
    try {
      const out = await compareDocIntelDocuments(compareLeft, compareRight);
      setCompareOut(out);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro na comparação.');
    } finally {
      setBusy('');
    }
  };

  const latestJob = data.jobs[0];

  return (
    <div className="flex flex-col gap-5" data-testid="section-document-intelligence">
      {data.disclaimer && (
        <div className="border-amber-500/30 bg-amber-500/5 rounded-xl border p-3 text-xs">
          <strong>Aviso de Governação:</strong> {data.disclaimer}
        </div>
      )}

      {err && (
        <div role="alert" className="border-red-500/30 bg-red-500/5 rounded-lg border p-3 text-xs text-red-600 dark:text-red-300">
          {err}
        </div>
      )}

      {/* Document / Contract Review Launcher */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <h2 className="flex items-center gap-2 text-sm font-semibold">
          <FileSearch className="h-4 w-4" /> Revisão Documental &amp; Inteligência Contratual
        </h2>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <select
            aria-label="Documento a analisar"
            value={selectedDocId}
            onChange={(e) => setSelectedDocId(e.target.value)}
            className="border-border-light bg-surface-primary min-w-[220px] rounded border px-2 py-1.5 text-xs"
          >
            {readyDocs.length === 0 && <option value="">Sem documentos indexados</option>}
            {readyDocs.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Tipo de revisão"
            value={reviewType}
            onChange={(e) => setReviewType(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2 py-1.5 text-xs"
          >
            <option value="auto">Deteção Automática</option>
            <option value="contract">Contrato / Jurídico</option>
            <option value="compliance">Conformidade / Política</option>
            <option value="technical">Especificação Técnica</option>
            <option value="regulatory">Regulamentar</option>
          </select>
          <Button size="sm" disabled={!selectedDocId || busy === 'analyze'} onClick={() => void handleAnalyze()}>
            Analisar Documento
          </Button>
        </div>

        {/* Comparison */}
        {readyDocs.length >= 2 && (
          <div className="border-border-light mt-4 flex flex-wrap items-center gap-2 border-t pt-3 text-xs">
            <GitCompare className="h-4 w-4" />
            <span>Comparar documentos:</span>
            <select
              aria-label="Documento A"
              value={compareLeft}
              onChange={(e) => setCompareLeft(e.target.value)}
              className="border-border-light bg-surface-primary rounded border px-2 py-1"
            >
              {readyDocs.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
            <span>vs</span>
            <select
              aria-label="Documento B"
              value={compareRight}
              onChange={(e) => setCompareRight(e.target.value)}
              className="border-border-light bg-surface-primary rounded border px-2 py-1"
            >
              {readyDocs.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
            <Button size="sm" variant="outline" disabled={busy === 'compare'} onClick={() => void handleCompare()}>
              Comparar
            </Button>
          </div>
        )}

        {compareOut && (
          <div className="border-border-light bg-surface-primary mt-3 rounded border p-3 text-xs">
            <div className="font-semibold">
              Diferenças ({compareOut.left.name} vs {compareOut.right.name}): {compareOut.differences.length}
            </div>
            {compareOut.differences.map((diff, i) => (
              <div key={i} className="mt-1">
                <strong>{diff.dimension}:</strong> Esq=[{diff.only_in_left.join(', ')}] · Dir=[{diff.only_in_right.join(', ')}]
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Findings List & Human Review Proposals */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold">
            Achados e Propostas de Correção ({data.findings.length})
          </h2>
          {latestJob && (
            <span className="text-text-secondary text-xs">
              Última revisão: {latestJob.document_name} ({latestJob.review_type}) · {formatTimestamp(latestJob.created_at)}
            </span>
          )}
        </div>

        <div className="mt-3 space-y-2.5">
          {data.findings.map((f) => {
            const sev = statusInfo(f.severity);
            return (
              <div key={f.id} className="border-border-light bg-surface-primary rounded-lg border p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${sev.badgeClass}`}>
                      {f.category}
                    </span>
                    <strong>{f.section_reference}</strong>
                    <span className="text-text-secondary">
                      Severidade: {f.severity} · Confiança: {(f.confidence * 100).toFixed(0)}% · Estado: {f.validation_status}
                    </span>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy === `ACCEPTED-${f.id}` || f.validation_status === 'ACCEPTED'}
                      onClick={() => void handleDecision(f.id, 'ACCEPTED')}
                    >
                      <Check className="h-3.5 w-3.5" /> Aceitar
                    </Button>
                    <Button
                      size="sm"
                      variant="ghost"
                      disabled={busy === `REJECTED-${f.id}` || f.validation_status === 'REJECTED'}
                      onClick={() => void handleDecision(f.id, 'REJECTED')}
                    >
                      <X className="h-3.5 w-3.5" /> Rejeitar
                    </Button>
                  </div>
                </div>
                <p className="mt-1.5">{f.explanation}</p>
                <div className="text-text-secondary mt-1">
                  <strong>Original:</strong> <code>{f.original_text}</code>
                </div>
                <div className="mt-1 text-emerald-700 dark:text-emerald-300">
                  <strong>Correção proposta (não destrutiva):</strong> {f.proposed_correction}
                </div>
              </div>
            );
          })}
          {data.findings.length === 0 && (
            <div className="text-text-secondary py-6 text-center text-xs">
              Sem achados registados. Execute uma revisão num documento ou contrato acima.
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
