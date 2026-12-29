import { useState } from 'react';
import { Cpu, Sparkles, Trash2 } from 'lucide-react';
import { Button } from '@librechat/client';
import { deleteOllamaModel, formatBytes, formatTimestamp, statusInfo, switchActiveChatModel } from '../api';
import type { ModelsData, OllamaModelRecord } from '../types';

function ModelList({
  title,
  emptyLabel,
  models,
  busyModel,
  onSetActive,
  onDelete,
}: {
  title: string;
  emptyLabel: string;
  models: OllamaModelRecord[];
  busyModel: string;
  onSetActive?: (name: string) => void;
  onDelete?: (name: string) => void;
}) {
  return (
    <div className="border-border-light rounded-xl border p-5">
      <div className="mb-4 flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Cpu className="text-text-secondary h-5 w-5" />
          <h2 className="font-semibold">{title}</h2>
        </div>
        <span className="text-text-secondary text-xs">{models.length} modelo(s)</span>
      </div>
      {models.length ? (
        <div className="divide-border-light divide-y">
          {models.map((model) => (
            <div key={model.name} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="truncate text-sm font-medium">{model.name}</span>
                  {model.is_active && (
                    <span className="rounded-full border border-green-500/30 bg-green-500/10 px-2 py-0.5 text-[11px] font-medium text-green-700 dark:text-green-300">
                      Ativo em memória
                    </span>
                  )}
                  {(model.is_configured_chat || model.is_configured_embedding) && (
                    <span className="rounded-full border border-blue-500/30 bg-blue-500/10 px-2 py-0.5 text-[11px] font-medium text-blue-700 dark:text-blue-300">
                      {model.is_configured_embedding ? 'Embedding configurado' : 'Modelo principal'}
                    </span>
                  )}
                  {model.sovereignty && (
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                        model.sovereignty.eu_sovereign && model.sovereignty.commercial_approved
                          ? 'border-teal-500/30 bg-teal-500/10 text-teal-700 dark:text-teal-300'
                          : 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300'
                      }`}
                    >
                      {model.sovereignty.region} · {model.sovereignty.license}
                    </span>
                  )}
                </div>
                <div className="text-text-secondary mt-0.5 text-xs">
                  {[
                    model.family ? `Família: ${model.family}` : null,
                    model.parameter_size ? `Parâmetros: ${model.parameter_size}` : null,
                    model.quantization_level ? `Quantização: ${model.quantization_level}` : null,
                    model.modified_at ? `Atualizado: ${formatTimestamp(model.modified_at)}` : null,
                  ]
                    .filter(Boolean)
                    .join(' · ') || 'Metadados locais Ollama'}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2 text-xs">
                <div className="text-text-secondary text-right">
                  <div>{formatBytes(model.size)}</div>
                  {model.vram_bytes ? <div>VRAM: {formatBytes(model.vram_bytes)}</div> : null}
                </div>
                {onSetActive && !model.is_configured_chat && (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busyModel === model.name}
                    onClick={() => onSetActive(model.name)}
                  >
                    Definir Principal
                  </Button>
                )}
                {onDelete && !model.is_configured_chat && !model.is_configured_embedding && (
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busyModel === model.name}
                    aria-label={`Remover ${model.name}`}
                    onClick={() => onDelete(model.name)}
                  >
                    <Trash2 className="h-3.5 w-3.5 text-red-500" />
                  </Button>
                )}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="text-text-secondary text-sm">{emptyLabel}</p>
      )}
    </div>
  );
}

export default function ModelsSection({
  data,
  onRefresh,
}: {
  data: ModelsData;
  onRefresh?: () => Promise<void>;
}) {
  const [busyModel, setBusyModel] = useState('');
  const [message, setMessage] = useState('');
  const isEditionScoped = Boolean(data.edition || data.sovereign_catalog);
  const mistralBadge = statusInfo(data.mistral_readiness.status);
  const editionLabel =
    data.edition === 'pt'
      ? 'Edição Portugal · AMALIA 9B (Apache 2.0)'
      : data.edition_policy?.label
        ? `Edição ${data.edition_policy.label}`
        : 'Catálogo Soberano Europeu & Portugal (Mistral · AMALIA · Teuken Commercial)';
  const offloadLabel =
    data.igpu_offload_status === 'gpu_offload'
      ? 'Offload GPU/iGPU ativo'
      : data.igpu_offload_status === 'cpu_only'
        ? '100% CPU (ative Vulkan/ROCm para maior velocidade)'
        : 'Sem modelo carregado em memória';

  const handleSetActive = async (name: string) => {
    setBusyModel(name);
    setMessage('');
    try {
      await switchActiveChatModel(name);
      if (onRefresh) await onRefresh();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Falha ao trocar modelo.');
    } finally {
      setBusyModel('');
    }
  };

  const handleDelete = async (name: string) => {
    if (typeof window !== 'undefined' && !window.confirm(`Confirmar remoção do modelo Ollama "${name}"?`)) {
      return;
    }
    setBusyModel(name);
    setMessage('');
    try {
      await deleteOllamaModel(name);
      if (onRefresh) await onRefresh();
    } catch (err) {
      setMessage(err instanceof Error ? err.message : 'Falha ao remover modelo.');
    } finally {
      setBusyModel('');
    }
  };

  return (
    <div className="flex flex-col gap-5" data-testid="section-models">
      {message && <p className="text-xs text-red-600">{message}</p>}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <ModelList
          title="Modelos LLM Locais (Chat & Geração)"
          emptyLabel="Não foram encontrados modelos LLM locais no Ollama."
          models={data.llm_models}
          busyModel={busyModel}
          onSetActive={onRefresh ? handleSetActive : undefined}
          onDelete={onRefresh ? handleDelete : undefined}
        />
        <ModelList
          title="Modelos de Embedding (RAG)"
          emptyLabel="Nenhum modelo de embedding separado devolvido pelo Ollama."
          models={data.embedding_models}
          busyModel={busyModel}
        />
      </div>

      <section className="border-border-light bg-surface-primary rounded-xl border p-5 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="flex items-center gap-2">
            <Sparkles className="text-text-secondary h-5 w-5" />
            <div>
              <h2 className="font-semibold">
                {editionLabel}
              </h2>
              <p className="text-text-secondary mt-0.5 text-xs">
                {isEditionScoped && data.edition_policy
                  ? data.edition_policy.preservation_policy
                  : 'Apenas modelos Apache 2.0 aprovados para uso comercial na UE e em Portugal. Variantes não comerciais (ex.: Teuken v0.6 CC-BY-NC-4.0) e LLMs fora da UE ficam excluídos da vitrine comercial.'}
              </p>
            </div>
          </div>
          {isEditionScoped ? (
            <span className="rounded-full border border-teal-500/30 bg-teal-500/10 px-2.5 py-0.5 text-xs font-medium text-teal-700 dark:text-teal-300">
              {data.edition ? `Edição ${data.edition.toUpperCase()}` : 'Edição Ativa'}
              {data.amalia_quant ? ` · ${data.amalia_quant}` : ''}
            </span>
          ) : (
            <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${mistralBadge.badgeClass}`}>
              {mistralBadge.label}
            </span>
          )}
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
          {(
            data.sovereign_catalog ?? [
              {
                id: 'mistral',
                name: 'Mistral AI',
                tag: 'ministral-3:3b / mistral:7b',
                region: 'UE · França',
                provider: 'Mistral AI',
                license: 'Apache 2.0',
                min_ram: '16 GB (3B) / 32 GB (7B)',
                role: 'Motor principal RAG & Talk to Data',
                installed: data.mistral_readiness.detected_models.length > 0,
                detected_models: data.mistral_readiness.detected_models,
              },
              {
                id: 'amalia',
                name: 'AMALIA 9B',
                tag: 'amalia-9b (AMALIA-9B-0626-SFT · Q4_K_M)',
                region: 'UE · Portugal',
                provider: 'Consórcio Nacional (NOVA / IST / Coimbra / Unbabel)',
                license: 'Apache 2.0',
                min_ram: '16 GB Linux / 32 GB+',
                role: 'Português Europeu nativo (pt-PT) · Portugal',
                installed: false,
                detected_models: [],
              },
              {
                id: 'teuken',
                name: 'Teuken-7B Commercial',
                tag: 'teuken-7b-commercial (v0.4 · Q4_K_M)',
                region: 'UE · Alemanha',
                provider: 'OpenGPT-X / Fraunhofer',
                license: 'Apache 2.0',
                min_ram: '16 GB Linux / 32 GB+',
                role: '24 línguas oficiais da UE (v0.6 CC-BY-NC bloqueada)',
                installed: false,
                detected_models: [],
              },
            ]
          ).map((entry) => (
            <div key={entry.id} className="border-border-light bg-surface-primary-alt min-w-0 overflow-hidden rounded-xl border p-3.5 text-xs">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="break-words text-sm font-semibold">{entry.name}</div>
                  <div className="text-text-secondary mt-0.5 text-[11px]">{entry.region}</div>
                </div>
                <span
                  className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                    entry.installed
                      ? 'border-green-500/30 bg-green-500/10 text-green-700 dark:text-green-300'
                      : 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300'
                  }`}
                >
                  {entry.installed ? 'Instalado' : 'Perfil Linux UE'}
                </span>
              </div>
              <div className="text-text-secondary mt-2 break-words">{entry.role}</div>
              <div className="mt-2 space-y-1 text-[11px]">
                <div className="break-all">
                  <span className="text-text-secondary">Tag: </span>
                  <span className="font-mono font-medium">{entry.tag}</span>
                </div>
                <div>
                  <span className="text-text-secondary">Licença: </span>
                  <span className="font-medium">{entry.license}</span>
                </div>
                <div>
                  <span className="text-text-secondary">RAM Mín.: </span>
                  <span className="font-medium">{entry.min_ram}</span>
                </div>
              </div>
            </div>
          ))}
        </div>
        <div className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
          <div className="border-border-light rounded-lg border p-3">
            <div className="text-text-secondary">Modelo Chat Principal (Talk to Data)</div>
            <div className="mt-1 font-medium">{data.configured_chat_model}</div>
          </div>
          <div className="border-border-light rounded-lg border p-3">
            <div className="text-text-secondary">Execução / Offload (`ollama ps`)</div>
            <div className="mt-1 font-medium">{offloadLabel}</div>
          </div>
          <div className="border-border-light rounded-lg border p-3">
            <div className="text-text-secondary">Política Comercial da Edição</div>
            <div className="mt-1 font-medium">
              {data.edition_policy?.preservation_policy ?? data.mistral_readiness.preservation_policy}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
