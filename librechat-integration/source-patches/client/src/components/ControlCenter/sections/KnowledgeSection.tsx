import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Database, ExternalLink, Play } from 'lucide-react';
import { Button } from '@librechat/client';
import { formatBytes, formatTimestamp, runRagEvaluation, statusInfo } from '../api';
import type { KnowledgeData } from '../types';

export default function KnowledgeSection({ data }: { data: KnowledgeData }) {
  const ragBadge = statusInfo(data.rag_status);
  const pgBadge = statusInfo(data.postgresql_status);
  const pct = Math.min(100, (data.documents_total / Math.max(1, data.max_documents)) * 100);
  const [evalBusy, setEvalBusy] = useState(false);
  const [evalRes, setEvalRes] = useState<Array<{ query: string; usable_hits: number; best_distance: number | null; status: string }> | null>(null);

  const handleEval = async () => {
    setEvalBusy(true);
    try {
      const resp = await runRagEvaluation(['Qual a política e requisitos documentados no repositório?']);
      setEvalRes(resp.results);
    } finally {
      setEvalBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-5" data-testid="section-knowledge">
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Serviço RAG &amp; Retrieval</div>
          <div className="mt-2 flex items-center gap-2">
            <span className={`inline-block h-2.5 w-2.5 rounded-full ${ragBadge.dotClass}`} />
            <span className="text-lg font-semibold">{ragBadge.label}</span>
          </div>
          <div className="text-text-secondary mt-1 text-xs">
            {data.retrieval_health.detail}
            {data.retrieval_health.latency_ms != null ? ` (${data.retrieval_health.latency_ms} ms)` : ''}
          </div>
        </div>

        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Documentos no Catálogo</div>
          <div className="mt-2 text-2xl font-semibold">
            {data.documents_total}
            <span className="text-text-secondary text-sm font-normal"> / {data.max_documents}</span>
          </div>
          <div className="bg-surface-tertiary mt-2 h-1.5 overflow-hidden rounded-full">
            <div className="h-full rounded-full bg-blue-500" style={{ width: `${pct}%` }} />
          </div>
          {data.supported_formats && (
            <div className="text-text-secondary mt-1 text-[11px]">
              Formatos: {data.supported_formats.join(', ')}
            </div>
          )}
        </div>

        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Modelo de Embedding &amp; pgvector</div>
          <div className="mt-2 truncate text-sm font-semibold">{data.embedding_model}</div>
          <div className="text-text-secondary mt-1 truncate text-xs">
            Coleção: {data.collection_name}
          </div>
          <div className="text-text-secondary mt-1 flex items-center gap-1.5 text-xs">
            <span className={`inline-block h-2 w-2 rounded-full ${pgBadge.dotClass}`} />
            <span>PostgreSQL: {pgBadge.label}</span>
          </div>
        </div>

        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Armazenamento &amp; Chunks</div>
          <div className="mt-2 text-xl font-semibold">{formatBytes(data.storage_bytes)}</div>
          <div className="text-text-secondary mt-1 text-xs">
            Distância máx. retrieval: {data.retrieval_health.retrieval_distance_threshold}
          </div>
          <div className="text-text-secondary mt-1 text-xs">
            Chunks vetoriais:{' '}
            {data.chunks_stats.available && data.chunks_stats.count != null
              ? `${data.chunks_stats.count} chunks em pgvector`
              : data.chunks_stats.reason}
          </div>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-5 lg:grid-cols-3">
        <div className="border-border-light rounded-xl border p-5">
          <div className="mb-3 flex items-center gap-2">
            <Database className="text-text-secondary h-5 w-5" />
            <h2 className="font-semibold">Estado de Ingestão &amp; Avaliação RAG</h2>
          </div>
          {Object.keys(data.by_status).length ? (
            <div className="grid grid-cols-2 gap-3">
              {Object.entries(data.by_status).map(([state, count]) => (
                <div key={state} className="bg-surface-secondary rounded-lg p-3">
                  <div className="text-xl font-semibold">{count}</div>
                  <div className="text-text-secondary text-xs">{state}</div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-text-secondary text-sm">Nenhum documento ingerido até ao momento.</p>
          )}
          <div className="mt-4">
            <Button size="sm" variant="outline" disabled={evalBusy} onClick={() => void handleEval()}>
              <Play className="h-3.5 w-3.5" />
              Testar Retrieval RAG
            </Button>
            {evalRes && (
              <div className="mt-2 space-y-1 text-xs">
                {evalRes.map((r) => (
                  <div key={r.query} className="bg-surface-secondary rounded p-2">
                    Hits úteis: <strong>{r.usable_hits}</strong> · Distância mín:{' '}
                    {r.best_distance != null ? r.best_distance : '—'} ({r.status})
                  </div>
                ))}
              </div>
            )}
          </div>
          <div className="border-border-light mt-5 border-t pt-4">
            <Link
              to={data.management_route || '/company-documents'}
              className="text-text-primary inline-flex items-center gap-1.5 text-sm font-medium underline"
            >
              Gerir fontes documentais
              <ExternalLink className="h-3.5 w-3.5" />
            </Link>
            <p className="text-text-secondary mt-1 text-xs">
              Vista administrativa no Centro de Controlo; vetores de produção nunca são alterados automaticamente.
            </p>
          </div>
        </div>

        <div className="border-border-light rounded-xl border p-5 lg:col-span-2">
          <h2 className="mb-3 font-semibold">Documentos Recentes</h2>
          {data.recent_documents.length ? (
            <div className="divide-border-light divide-y">
              {data.recent_documents.map((doc) => (
                <div key={doc.id} className="flex flex-wrap items-center justify-between gap-3 py-2.5 text-sm">
                  <div className="min-w-0">
                    <div className="truncate font-medium">{doc.name}</div>
                    <div className="text-text-secondary text-xs">
                      {formatBytes(doc.size)} · Atualizado: {formatTimestamp(doc.updated_at)}
                    </div>
                  </div>
                  <span className="border-border-light bg-surface-secondary rounded-full border px-2.5 py-0.5 text-xs">
                    {doc.status}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-text-secondary py-6 text-sm">Nenhum documento registado.</p>
          )}
        </div>
      </section>
    </div>
  );
}
