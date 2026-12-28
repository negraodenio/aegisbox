import { useState } from 'react';
import { Activity, Cpu, Database, Layers, Pause, Play, RefreshCw } from 'lucide-react';
import { Button, Spinner } from '@librechat/client';
import {
  pauseAdaptiveIngestion,
  resumeAdaptiveIngestion,
  runAdaptiveBenchmark,
  updateAdaptiveIngestionConfig,
} from '../api';
import type { AdaptiveBenchmarkResult, AdaptiveIngestionData } from '../types';

export default function AdaptiveIngestionSection({
  data,
  onRefresh,
}: {
  data?: AdaptiveIngestionData;
  onRefresh: () => Promise<void> | void;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [benchmark, setBenchmark] = useState<AdaptiveBenchmarkResult | null>(null);

  const stats = data?.stats;
  const resources = data?.resources;
  const emb = data?.embedding;
  const [batchSizeInput, setBatchSizeInput] = useState<number>(resources?.configured_batch_size ?? 2);
  const [workersInput, setWorkersInput] = useState<number>(resources?.configured_workers ?? 1);

  if (!data || !data.available) {
    return (
      <div className="border-border-light bg-surface-secondary rounded-xl border p-6 text-sm" data-testid="section-adaptive-ingestion">
        Adaptive Ingestion Engine não inicializado neste ambiente.
      </div>
    );
  }

  const handleProfileChange = async (profile: string) => {
    setBusy(true);
    setErr('');
    setMsg('');
    try {
      const updated = await updateAdaptiveIngestionConfig({ profile });
      setBatchSizeInput(updated.batch_size);
      setWorkersInput(updated.max_workers);
      setMsg(`Perfil alterado para ${updated.profile} (batch ${updated.batch_size}, workers ${updated.max_workers}).`);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Falha ao atualizar perfil.');
    } finally {
      setBusy(false);
    }
  };

  const handleSaveParams = async () => {
    setBusy(true);
    setErr('');
    setMsg('');
    try {
      const updated = await updateAdaptiveIngestionConfig({
        batch_size: batchSizeInput,
        max_workers: workersInput,
      });
      setMsg(`Parâmetros guardados: batch=${updated.batch_size}, workers=${updated.max_workers}.`);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Falha ao guardar parâmetros.');
    } finally {
      setBusy(false);
    }
  };

  const handlePauseResume = async () => {
    setBusy(true);
    setErr('');
    setMsg('');
    try {
      if (resources?.paused) {
        await resumeAdaptiveIngestion();
        setMsg('Ingestão adaptativa retomada.');
      } else {
        await pauseAdaptiveIngestion();
        setMsg('Ingestão adaptativa colocada em pausa.');
      }
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Falha ao alterar estado da fila.');
    } finally {
      setBusy(false);
    }
  };

  const handleBenchmark = async () => {
    setBusy(true);
    setErr('');
    setMsg('');
    try {
      const res = await runAdaptiveBenchmark();
      setBenchmark(res);
      setMsg(`Benchmark concluído (${res.execution_tier}).`);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Falha ao executar benchmark.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-5" data-testid="section-adaptive-ingestion">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="border-border-light bg-surface-secondary rounded-xl border p-3.5">
          <div className="text-text-secondary flex items-center justify-between text-xs">
            <span>Docs Processados</span>
            <Database className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-xl font-semibold">{stats?.documents_processed ?? 0}</div>
          <div className="text-text-secondary text-[11px]">{stats?.documents_pending ?? 0} pendentes</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-3.5">
          <div className="text-text-secondary flex items-center justify-between text-xs">
            <span>Chunks / Unidades</span>
            <Layers className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-xl font-semibold">{stats?.active_chunks_total ?? 0}</div>
          <div className="text-text-secondary text-[11px]">{stats?.semantic_units_total ?? 0} unidades Nível 2</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-3.5">
          <div className="text-text-secondary text-xs">Embeddings</div>
          <div className="mt-1 text-xl font-semibold">
            {stats?.embeddings_generated ?? 0} / {stats?.embeddings_reused ?? 0}
          </div>
          <div className="text-text-secondary text-[11px]">gerados / reutilizados</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-3.5">
          <div className="text-text-secondary text-xs">Duplicações Evitadas</div>
          <div className="mt-1 text-xl font-semibold">{stats?.duplicates_avoided ?? 0}</div>
          <div className="text-text-secondary text-[11px]">cache: {stats?.embedding_cache_entries ?? 0} entradas</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-3.5">
          <div className="text-text-secondary flex items-center justify-between text-xs">
            <span>Recursos / Batch</span>
            <Cpu className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-xl font-semibold">
            {resources?.effective_batch_size ?? 1} · {resources?.effective_workers ?? 1}w
          </div>
          <div className="text-text-secondary text-[11px]">
            RAM liv: {Math.round(resources?.telemetry?.available_ram_mb ?? 0)} MiB
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-3.5">
          <div className="text-text-secondary flex items-center justify-between text-xs">
            <span>Latência Média</span>
            <Activity className="h-3.5 w-3.5" />
          </div>
          <div className="mt-1 text-xl font-semibold">{stats?.avg_ingestion_ms ?? 0} ms</div>
          <div className="text-text-secondary text-[11px]">
            erros: {stats?.errors_count ?? 0} · retries: {stats?.retries_count ?? 0}
          </div>
        </div>
      </div>

      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold">Perfil de Hardware, Embeddings &amp; Controlo de Fila</h2>
            <p className="text-text-secondary mt-0.5 text-xs">
              Modelo ativo: <code>{emb?.active_model ?? '—'}</code> (v{emb?.model_version ?? '1.0'}, {emb?.vector_dim ?? 0}d) ·
              Backpressure: <strong>{resources?.backpressure ?? 'normal'}</strong> · Estado:{' '}
              <strong>{resources?.paused ? 'EM PAUSA' : 'ATIVO'}</strong>
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Perfil Adaptive Ingestion"
              disabled={busy}
              value={resources?.profile ?? 'economy'}
              onChange={(e) => void handleProfileChange(e.target.value)}
              className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
            >
              <option value="economy">Economy (16 GB)</option>
              <option value="balanced">Balanced (32 GB)</option>
              <option value="performance">Performance (64 GB)</option>
            </select>
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void handlePauseResume()}>
              {resources?.paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
              <span>{resources?.paused ? 'Retomar Ingestão' : 'Pausar Ingestão'}</span>
            </Button>
            <Button type="button" size="sm" variant="outline" disabled={busy} onClick={() => void handleBenchmark()}>
              {busy ? <Spinner className="size-3.5" /> : <RefreshCw className="h-3.5 w-3.5" />}
              <span>Executar Benchmark</span>
            </Button>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-end gap-3 text-xs">
          <label className="flex flex-col gap-1">
            <span>Batch size (1–32)</span>
            <input
              type="number"
              min={1}
              max={32}
              value={batchSizeInput}
              onChange={(e) => setBatchSizeInput(Number(e.target.value) || 1)}
              className="border-border-light bg-surface-primary w-24 rounded border px-2 py-1"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span>Workers (1–4)</span>
            <input
              type="number"
              min={1}
              max={4}
              value={workersInput}
              onChange={(e) => setWorkersInput(Number(e.target.value) || 1)}
              className="border-border-light bg-surface-primary w-24 rounded border px-2 py-1"
            />
          </label>
          <Button type="button" size="sm" disabled={busy} onClick={() => void handleSaveParams()}>
            Aplicar Parâmetros
          </Button>
        </div>

        {msg && <div className="mt-2 text-xs text-emerald-600">{msg}</div>}
        {err && <div className="mt-2 text-xs text-red-500">{err}</div>}
      </section>

      {benchmark && (
        <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <h3 className="text-sm font-semibold">
            Benchmark Reproduzível — <code>{benchmark.execution_tier}</code>
          </h3>
          <p className="text-text-secondary mt-1 text-xs">{benchmark.note}</p>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-border-light border-b">
                  <th className="py-1.5">Modo Chunking</th>
                  <th className="py-1.5">Unidades / Chunks</th>
                  <th className="py-1.5">Ingestão (ms)</th>
                  <th className="py-1.5">RAM Pico (KiB)</th>
                  <th className="py-1.5">AUTO Recall@5</th>
                  <th className="py-1.5">AUTO MRR</th>
                  <th className="py-1.5">Evidence Attr</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(benchmark.comparison || {}).map(([mode, m]) => (
                  <tr key={mode} className="border-border-light border-b last:border-0">
                    <td className="py-1.5 font-medium">{mode}</td>
                    <td className="py-1.5">{m.semantic_units} / {m.retrieval_chunks}</td>
                    <td className="py-1.5">{m.ingestion_latency_ms}</td>
                    <td className="py-1.5">{m.ram_peak_kib}</td>
                    <td className="py-1.5">{m.strategies?.AUTO?.recall_at_5 ?? 0}</td>
                    <td className="py-1.5">{m.strategies?.AUTO?.mrr ?? 0}</td>
                    <td className="py-1.5">{m.strategies?.AUTO?.evidence_attribution ?? 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <h3 className="text-sm font-semibold">Histórico de Trabalhos Adaptive Ingestion</h3>
        {(!data.jobs || data.jobs.length === 0) ? (
          <p className="text-text-secondary mt-2 text-xs">Sem trabalhos de ingestão adaptativa registados ainda.</p>
        ) : (
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-border-light border-b">
                  <th className="py-1.5">Ficheiro</th>
                  <th className="py-1.5">Estado</th>
                  <th className="py-1.5">Estratégia</th>
                  <th className="py-1.5">Perfil</th>
                  <th className="py-1.5">Chunks (C/R)</th>
                  <th className="py-1.5">Embeddings (G/R)</th>
                  <th className="py-1.5">Duração</th>
                </tr>
              </thead>
              <tbody>
                {data.jobs.map((j) => (
                  <tr key={j.id} className="border-border-light border-b last:border-0">
                    <td className="py-1.5 font-medium">{j.filename || j.document_id}</td>
                    <td className="py-1.5">{j.status}</td>
                    <td className="py-1.5">{j.strategy}</td>
                    <td className="py-1.5">{j.profile}</td>
                    <td className="py-1.5">{j.chunks_created}/{j.chunks_reused}</td>
                    <td className="py-1.5">{j.embeddings_generated}/{j.embeddings_reused}</td>
                    <td className="py-1.5">{j.ingestion_ms} ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
