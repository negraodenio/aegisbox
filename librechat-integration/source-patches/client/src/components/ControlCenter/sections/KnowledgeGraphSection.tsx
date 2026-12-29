import { useState } from 'react';
import { GitBranch, Network, Play, Search, CheckCircle2, ShieldCheck, X } from 'lucide-react';
import { Button } from '@librechat/client';
import {
  fetchKnowledgeGraph,
  formatTimestamp,
  runGraphRagSearch,
  runImpactAnalysis,
  statusInfo,
  traverseKnowledgeGraph,
  triggerKnowledgeExtraction,
  updateKnowledgeEntityStatus,
} from '../api';
import type { KnowledgeGraphData } from '../types';

export default function KnowledgeGraphSection({
  data,
  onRefresh,
}: {
  data?: KnowledgeGraphData;
  onRefresh: () => Promise<void> | void;
}) {
  const [scopedData, setScopedData] = useState<KnowledgeGraphData | null>(null);
  const [groupFilter, setGroupFilter] = useState('');
  const [documentFilter, setDocumentFilter] = useState('');
  const viewData = scopedData ?? data;
  const [selectedEntityId, setSelectedEntityId] = useState(viewData?.entities?.[0]?.id || '');
  const [depth, setDepth] = useState(2);
  const [graphView, setGraphView] = useState<{
    nodes: Array<{ id: string; entity_type: string; canonical_name: string; domain: string; validation_status: string; hop?: number }>;
    edges: Array<{ id: string; source_entity_id: string; target_entity_id: string; relationship_type: string; description?: string }>;
  } | null>(null);
  const [searchQuery, setSearchQuery] = useState('Que normas se aplicam ou que sistemas dependem de componentes vulneráveis?');
  const [strategy, setStrategy] = useState('AUTO');
  const [graphRagRes, setGraphRagRes] = useState<Awaited<ReturnType<typeof runGraphRagSearch>> | null>(null);
  const [impactRes, setImpactRes] = useState<Awaited<ReturnType<typeof runImpactAnalysis>> | null>(null);
  const [busy, setBusy] = useState('');
  const [err, setErr] = useState('');

  if (!viewData || !viewData.available) {
    return (
      <div className="border-border-light bg-surface-secondary rounded-xl border p-6 text-sm" data-testid="section-knowledge-graph">
        Repositório de Grafo de Conhecimento indisponível nesta instância.
      </div>
    );
  }

  const stats = viewData.stats;
  const counts = stats?.counts || {};
  const availableGroups = data?.available_groups || viewData.available_groups || [];
  const allAvailableDocs = data?.available_documents || viewData.available_documents || [];
  const filteredDocs = groupFilter
    ? groupFilter === '__unassigned__'
      ? allAvailableDocs.filter((d) => !d.group_id)
      : allAvailableDocs.filter((d) => d.group_id === groupFilter)
    : allAvailableDocs;

  const applyScopeFilters = async (nextGroup: string, nextDoc: string) => {
    setGroupFilter(nextGroup);
    setDocumentFilter(nextDoc);
    setBusy('filter');
    setErr('');
    try {
      const res = await fetchKnowledgeGraph({
        groupId: nextGroup || undefined,
        documentId: nextDoc || undefined,
      });
      setScopedData(res);
      setSelectedEntityId(res.entities?.[0]?.id || '');
      if (nextGroup || nextDoc) {
        const nodeIds = new Set((res.entities || []).slice(0, 14).map((e) => e.id));
        const edges = (res.relationships || []).filter(
          (r) => nodeIds.has(r.source_entity_id) && nodeIds.has(r.target_entity_id),
        );
        setGraphView({
          nodes: (res.entities || []).slice(0, 14).map((e) => ({
            id: e.id,
            entity_type: e.entity_type,
            canonical_name: e.canonical_name,
            domain: e.domain,
            validation_status: e.validation_status,
            hop: 1,
          })),
          edges: edges.map((r) => ({
            id: r.id,
            source_entity_id: r.source_entity_id,
            target_entity_id: r.target_entity_id,
            relationship_type: r.relationship_type,
            description: r.description,
          })),
        });
      } else {
        setGraphView(null);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao filtrar grafo.');
    } finally {
      setBusy('');
    }
  };

  const handleShowVisibleOverview = () => {
    const ents = (viewData.entities || []).slice(0, 14);
    const nodeIds = new Set(ents.map((e) => e.id));
    const edges = (viewData.relationships || []).filter(
      (r) => nodeIds.has(r.source_entity_id) && nodeIds.has(r.target_entity_id),
    );
    setGraphView({
      nodes: ents.map((e) => ({
        id: e.id,
        entity_type: e.entity_type,
        canonical_name: e.canonical_name,
        domain: e.domain,
        validation_status: e.validation_status,
        hop: 1,
      })),
      edges: edges.map((r) => ({
        id: r.id,
        source_entity_id: r.source_entity_id,
        target_entity_id: r.target_entity_id,
        relationship_type: r.relationship_type,
        description: r.description,
      })),
    });
  };

  const handleTraverse = async (eid: string, d = depth) => {
    if (!eid) return;
    setBusy('traverse');
    setErr('');
    try {
      const res = await traverseKnowledgeGraph(eid, d);
      setSelectedEntityId(eid);
      setGraphView({ nodes: res.nodes, edges: res.edges });
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro na travessia.');
    } finally {
      setBusy('');
    }
  };

  const handleExtractDoc = async (docId: string) => {
    setBusy(`extract-${docId}`);
    setErr('');
    try {
      await triggerKnowledgeExtraction(docId);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro na extração.');
    } finally {
      setBusy('');
    }
  };

  const handleGraphRag = async () => {
    setBusy('graphrag');
    setErr('');
    try {
      const res = await runGraphRagSearch(searchQuery, strategy);
      setGraphRagRes(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro GraphRAG.');
    } finally {
      setBusy('');
    }
  };

  const handleImpact = async () => {
    if (!selectedEntityId) return;
    setBusy('impact');
    setErr('');
    try {
      const res = await runImpactAnalysis(selectedEntityId, undefined, 3);
      setImpactRes(res);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro na análise de impacto.');
    } finally {
      setBusy('');
    }
  };

  const handleValidateEntity = async (eid: string, st: string) => {
    setBusy(`val-${eid}`);
    setErr('');
    try {
      await updateKnowledgeEntityStatus(eid, st);
      await onRefresh();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao validar entidade.');
    } finally {
      setBusy('');
    }
  };

  // Compute radial SVG positions for lightweight built-in graph visualization (zero external bundle dependency)
  const visNodes = graphView?.nodes.slice(0, 14) || [];
  const nodePos: Record<string, { x: number; y: number }> = {};
  visNodes.forEach((n, idx) => {
    if (idx === 0) {
      nodePos[n.id] = { x: 260, y: 140 };
    } else {
      const angle = ((idx - 1) / Math.max(1, visNodes.length - 1)) * Math.PI * 2;
      const radius = n.hop && n.hop > 1 ? 115 : 85;
      nodePos[n.id] = {
        x: Math.round(260 + Math.cos(angle) * radius * 1.45),
        y: Math.round(140 + Math.sin(angle) * radius),
      };
    }
  });

  return (
    <div className="flex flex-col gap-5" data-testid="section-knowledge-graph">
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Entidades</div>
          <div className="mt-1 text-2xl font-semibold">{counts.entities ?? 0}</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Relações</div>
          <div className="mt-1 text-2xl font-semibold">{counts.relationships ?? 0}</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Factos Atómicos</div>
          <div className="mt-1 text-2xl font-semibold">{counts.facts ?? 0}</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Evidências</div>
          <div className="mt-1 text-2xl font-semibold">{counts.evidence ?? 0}</div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Por Extrair / Falhas</div>
          <div className="mt-1 text-2xl font-semibold">
            {viewData.pending_extraction_count ?? 0} / {stats?.extraction_failures ?? 0}
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Isolamento PostgreSQL RLS</div>
          <div className="mt-1 text-sm font-semibold">
            {stats?.rls_enforced ? 'RLS Ativo (Force)' : stats?.backend} · v{stats?.migration_version}
          </div>
        </div>
      </div>

      {err && (
        <div role="alert" className="border-red-500/30 bg-red-500/5 rounded-lg border p-3 text-xs text-red-600 dark:text-red-300">
          {err}
        </div>
      )}

      {/* GraphRAG Query & Strategy Tester */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <Search className="h-4 w-4" /> Diagnóstico &amp; Pesquisa GraphRAG (Vector + Lexical + Grafo)
          </h2>
          <span className="text-text-secondary text-xs">Última atualização: {formatTimestamp(stats?.last_knowledge_update_at)}</span>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <input
            type="text"
            aria-label="Consulta GraphRAG"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="border-border-light bg-surface-primary min-w-[260px] flex-1 rounded border px-3 py-1.5 text-sm"
          />
          <select
            aria-label="Estratégia GraphRAG"
            value={strategy}
            onChange={(e) => setStrategy(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2 py-1.5 text-xs"
          >
            <option value="AUTO">AUTO</option>
            <option value="HYBRID">HYBRID</option>
            <option value="GRAPH_EXPANDED">GRAPH_EXPANDED</option>
            <option value="GRAPH_FIRST">GRAPH_FIRST</option>
            <option value="VECTOR_ONLY">VECTOR_ONLY</option>
          </select>
          <Button size="sm" disabled={busy === 'graphrag'} onClick={() => void handleGraphRag()}>
            <Play className="h-3.5 w-3.5" /> Pesquisar GraphRAG
          </Button>
        </div>
        {graphRagRes && (
          <div className="mt-3 space-y-2 text-xs">
            <div className="text-text-secondary">
              Estratégia aplicada: <strong>{graphRagRes.effective_strategy}</strong> · Resultados:{' '}
              <strong>{graphRagRes.total_results}</strong> · Latência: <strong>{graphRagRes.latency_ms} ms</strong>
            </div>
            {graphRagRes.results.map((r, i) => (
              <div key={i} className="border-border-light bg-surface-primary rounded border p-2.5">
                <div className="font-semibold">
                  {r.document_name} · {r.section_reference} (score {r.score} · [{r.channels.join(', ')}])
                </div>
                <div className="text-text-secondary mt-1 line-clamp-2">{r.excerpt}</div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* ACL-Scoped Filters by Department/Group and Document */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4" data-testid="kg-acl-filter-bar">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 font-medium text-emerald-700 dark:text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" /> ACL ativa · apenas documentos autorizados
            </span>
            <select
              aria-label="Filtrar grafo por grupo"
              value={groupFilter}
              disabled={busy === 'filter'}
              onChange={(e) => void applyScopeFilters(e.target.value, '')}
              className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
            >
              <option value="">Todos os grupos autorizados</option>
              <option value="__unassigned__">Corporativo geral (sem grupo)</option>
              {availableGroups.map((grp) => (
                <option key={grp.id} value={grp.id}>
                  {grp.name}
                </option>
              ))}
            </select>
            <select
              aria-label="Filtrar grafo por documento"
              value={documentFilter}
              disabled={busy === 'filter'}
              onChange={(e) => void applyScopeFilters(groupFilter, e.target.value)}
              className="border-border-light bg-surface-primary max-w-[260px] rounded border px-2.5 py-1.5 text-xs"
            >
              <option value="">Todos os documentos autorizados ({filteredDocs.length})</option>
              {filteredDocs.map((doc) => (
                <option key={doc.id} value={doc.id}>
                  {doc.name}
                </option>
              ))}
            </select>
            {(groupFilter || documentFilter) && (
              <Button
                variant="ghost"
                size="sm"
                disabled={busy === 'filter'}
                onClick={() => void applyScopeFilters('', '')}
              >
                <X className="h-3.5 w-3.5" /> Limpar filtros
              </Button>
            )}
          </div>
          {viewData.entities.length > 0 && (
            <Button variant="outline" size="sm" onClick={handleShowVisibleOverview}>
              <Network className="h-3.5 w-3.5" /> Ver subgrafo autorizado
            </Button>
          )}
        </div>
      </section>

      {/* Interactive Graph Explorer + Lightweight SVG Graph Visualizer */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <Network className="h-4 w-4" /> Explorador de Entidades ({viewData.entities.length})
            </h2>
            <div className="flex items-center gap-1.5 text-xs">
              <span>Profundidade:</span>
              <select
                aria-label="Profundidade"
                value={depth}
                onChange={(e) => setDepth(Number(e.target.value))}
                className="border-border-light bg-surface-primary rounded border px-1.5 py-1"
              >
                <option value={1}>1</option>
                <option value={2}>2 (padrão)</option>
                <option value={3}>3</option>
                <option value={4}>4 (máx)</option>
              </select>
              <Button variant="outline" size="sm" disabled={!selectedEntityId || busy === 'impact'} onClick={() => void handleImpact()}>
                <GitBranch className="h-3.5 w-3.5" /> Impacto
              </Button>
            </div>
          </div>

          <div className="mt-3 max-h-72 overflow-y-auto overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead className="text-text-secondary border-border-light border-b">
                <tr>
                  <th className="px-2 py-2">Tipo</th>
                  <th className="px-2 py-2">Nome Canónico</th>
                  <th className="px-2 py-2">Estado</th>
                  <th className="px-2 py-2 text-right">Ações</th>
                </tr>
              </thead>
              <tbody>
                {viewData.entities.slice(0, 30).map((ent) => {
                  const st = statusInfo(ent.validation_status.toLowerCase());
                  return (
                    <tr key={ent.id} className="border-border-light/50 border-b">
                      <td className="px-2 py-2 whitespace-nowrap">
                        <span className="bg-surface-primary text-text-secondary inline-block rounded px-1.5 py-0.5 font-mono text-[10px]">
                          {ent.entity_type}
                        </span>
                      </td>
                      <td className="max-w-[200px] truncate px-2 py-2 font-medium" title={ent.canonical_name}>
                        {ent.canonical_name}
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap">
                        <span className={`rounded border px-1.5 py-0.5 text-[10px] ${st.badgeClass}`}>
                          {ent.validation_status}
                        </span>
                      </td>
                      <td className="px-2 py-2 whitespace-nowrap">
                        <div className="flex justify-end gap-1">
                          <Button variant="ghost" size="sm" onClick={() => void handleTraverse(ent.id)}>
                            Grafo
                          </Button>
                          {ent.validation_status !== 'VALIDATED' && (
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={busy === `val-${ent.id}`}
                              onClick={() => void handleValidateEntity(ent.id, 'VALIDATED')}
                            >
                              <CheckCircle2 className="h-3.5 w-3.5" />
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
                {viewData.entities.length === 0 && (
                  <tr>
                    <td colSpan={4} className="text-text-secondary py-6 text-center">
                      Nenhuma entidade extraída ainda. Execute a extração num documento pronto abaixo.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* SVG Graph Canvas + Impact Summary */}
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <h2 className="text-sm font-semibold">Visualizador de Subgrafo e Impacto</h2>
          {graphView && visNodes.length > 0 ? (
            <div className="mt-2">
              <svg viewBox="0 0 520 280" className="border-border-light bg-surface-primary h-60 w-full rounded border">
                {graphView.edges.map((edge) => {
                  const s = nodePos[edge.source_entity_id];
                  const t = nodePos[edge.target_entity_id];
                  if (!s || !t) return null;
                  const mx = Math.round((s.x + t.x) / 2);
                  const my = Math.round((s.y + t.y) / 2);
                  return (
                    <g key={edge.id}>
                      <line x1={s.x} y1={s.y} x2={t.x} y2={t.y} stroke="currentColor" strokeOpacity={0.35} strokeWidth={1.5} />
                      <text x={mx} y={my} textAnchor="middle" fontSize="8" fill="currentColor" opacity={0.75}>
                        {edge.relationship_type}
                      </text>
                    </g>
                  );
                })}
                {visNodes.map((n, idx) => {
                  const pt = nodePos[n.id];
                  return (
                    <g key={n.id}>
                      <circle cx={pt.x} cy={pt.y} r={idx === 0 ? 11 : 7} fill={idx === 0 ? '#2563eb' : '#10b981'} />
                      <text x={pt.x} y={pt.y + 18} textAnchor="middle" fontSize="9" fill="currentColor">
                        {n.canonical_name.slice(0, 22)}
                      </text>
                    </g>
                  );
                })}
              </svg>
            </div>
          ) : (
            <div className="text-text-secondary mt-3 rounded border border-dashed p-6 text-center text-xs">
              Selecione &ldquo;Grafo&rdquo; numa entidade para visualizar relações até profundidade {depth}.
            </div>
          )}

          {impactRes && (
            <div className="border-border-light bg-surface-primary mt-3 rounded border p-3 text-xs">
              <div className="font-semibold">
                Impacto: Confirmados ({impactRes.confirmed_impact.length}) · Potenciais/Inferidos ({impactRes.inferred_impact.length})
              </div>
              <div className="text-text-secondary mt-1">{impactRes.disclaimer}</div>
            </div>
          )}
        </div>
      </section>

      {/* Extraction Jobs & Pending Documents */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 text-sm font-semibold">
            <Network className="h-4 w-4" /> Grafo de Conhecimento ({viewData.jobs.length} trabalhos)
          </h2>
          {viewData.pending_documents && viewData.pending_documents.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {viewData.pending_documents.slice(0, 4).map((doc) => (
                <Button
                  key={doc.id}
                  size="sm"
                  variant="outline"
                  disabled={busy === `extract-${doc.id}`}
                  onClick={() => void handleExtractDoc(doc.id)}
                >
                  Extrair: {doc.name}
                </Button>
              ))}
            </div>
          )}
        </div>
        <div className="mt-2 overflow-x-auto">
          <table className="w-full text-left">
            <thead className="text-text-secondary border-border-light border-b">
              <tr>
                <th className="py-1.5">Trabalho</th>
                <th className="py-1.5">Documento</th>
                <th className="py-1.5">Estado</th>
                <th className="py-1.5">Chunks / Entidades / Relações / Factos</th>
                <th className="py-1.5">Concluído</th>
              </tr>
            </thead>
            <tbody>
              {viewData.jobs.slice(0, 12).map((job) => (
                <tr key={job.id} className="border-border-light/50 border-b">
                  <td className="py-1.5 font-mono">{job.id}</td>
                  <td className="py-1.5 font-mono">{job.document_id.slice(0, 14)}</td>
                  <td className="py-1.5">{job.status}</td>
                  <td className="py-1.5">
                    {job.chunks_processed} / {job.entities_extracted} / {job.relationships_extracted} / {job.facts_extracted}
                  </td>
                  <td className="py-1.5">{formatTimestamp(job.completed_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
