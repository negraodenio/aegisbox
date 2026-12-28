import { useState } from 'react';
import { Globe2 } from 'lucide-react';
import { Button } from '@librechat/client';
import { createSovereigntyRecord, statusInfo, updateSovereigntyRecord } from '../api';
import type { SovereigntyData } from '../types';

export default function SovereigntySection({
  data,
  onRefresh,
}: {
  data?: SovereigntyData | null;
  onRefresh: () => Promise<void>;
}) {
  const [name, setName] = useState('');
  const [provider, setProvider] = useState('');
  const [jurisdiction, setJurisdiction] = useState('EU');
  const [pillar, setPillar] = useState('infrastructure');
  const [busy, setBusy] = useState(false);

  if (!data) {
    return (
      <div className="border-border-light rounded-xl border p-5 text-sm" data-testid="section-sovereignty">
        Dados de Digital Sovereignty indisponíveis neste snapshot.
      </div>
    );
  }

  const handleAdd = async () => {
    if (!name.trim() || !provider.trim()) return;
    setBusy(true);
    try {
      await createSovereigntyRecord({
        pillar,
        name: name.trim(),
        provider_or_publisher: provider.trim(),
        jurisdiction: jurisdiction.trim() || 'unknown',
        residency: 'on_premises',
        control_classification: 'customer_controlled',
        verification_status: 'verified',
      });
      setName('');
      setProvider('');
      await onRefresh();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col gap-5" data-testid="section-sovereignty">
      <section className="border-border-light bg-surface-secondary rounded-xl border p-5">
        <div className="flex items-start gap-2.5">
          <Globe2 className="text-text-secondary mt-0.5 h-5 w-5" />
          <div>
            <h2 className="font-semibold">Digital Sovereignty — Proveniência, Modelos, Cadeia SBOM e Dados</h2>
            <p className="text-text-secondary mt-1 text-xs">{data.sovereignty_note}</p>
          </div>
        </div>
        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="border-border-light rounded-lg border p-3 text-xs">
            <div className="text-text-secondary">Alojados / Controlo Local</div>
            <div className="mt-1 text-xl font-semibold">{data.summary.local_hosted_or_controlled}</div>
          </div>
          <div className="border-border-light rounded-lg border p-3 text-xs">
            <div className="text-text-secondary">Dependências Upstream Estrangeiras</div>
            <div className="mt-1 text-xl font-semibold">{data.summary.foreign_upstream_dependencies}</div>
          </div>
          <div className="border-border-light rounded-lg border p-3 text-xs">
            <div className="text-text-secondary">Por Verificar / Desconhecido</div>
            <div className="mt-1 text-xl font-semibold">{data.summary.unverified_or_unknown}</div>
          </div>
          <div className="border-border-light rounded-lg border p-3 text-xs">
            <div className="text-text-secondary">Componentes SBOM (Syft)</div>
            <div className="mt-1 text-xl font-semibold">
              {data.supply_chain_sbom.available ? data.supply_chain_sbom.latest_component_count : 'N/D'}
            </div>
          </div>
        </div>
      </section>

      <section className="border-border-light rounded-xl border p-5">
        <h3 className="mb-3 text-sm font-semibold">Registar Ativo / Fornecedor de Soberania</h3>
        <div className="flex flex-wrap gap-2">
          <select
            aria-label="Pilar de soberania"
            value={pillar}
            onChange={(e) => setPillar(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2 py-1.5 text-xs"
          >
            <option value="infrastructure">Infraestrutura</option>
            <option value="ai_model">Modelo IA</option>
            <option value="supply_chain">Cadeia de Fornecimento</option>
            <option value="data">Dados &amp; Backups</option>
          </select>
          <input
            type="text"
            placeholder="Nome do componente / nó"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
          />
          <input
            type="text"
            placeholder="Fornecedor / Publicador"
            value={provider}
            onChange={(e) => setProvider(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
          />
          <input
            type="text"
            placeholder="Jurisdição (ex.: EU / PT)"
            value={jurisdiction}
            onChange={(e) => setJurisdiction(e.target.value)}
            className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5 text-xs"
          />
          <Button size="sm" disabled={busy} onClick={() => void handleAdd()}>
            Adicionar Registo
          </Button>
        </div>
      </section>

      <section className="border-border-light rounded-xl border p-5">
        <h3 className="mb-3 font-semibold">Registos de Soberania e Proveniência</h3>
        <div className="divide-border-light divide-y">
          {data.records.map((rec) => {
            const vBadge = statusInfo(rec.verification_status);
            return (
              <div key={rec.record_id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-xs">
                <div>
                  <div className="font-semibold">
                    [{rec.pillar}] {rec.name}
                  </div>
                  <div className="text-text-secondary">
                    Fornecedor: {rec.provider_or_publisher} · Jurisdição: <strong>{rec.jurisdiction}</strong> · Classificação:{' '}
                    <code>{rec.control_classification}</code> · Licença: {rec.license}
                  </div>
                  {rec.evidence_note && <div className="text-text-secondary mt-0.5">{rec.evidence_note}</div>}
                </div>
                <div className="flex items-center gap-2">
                  <span className={`rounded-full border px-2 py-0.5 font-medium ${vBadge.badgeClass}`}>
                    {vBadge.label}
                  </span>
                  {rec.verification_status !== 'verified' && (
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        void updateSovereigntyRecord(rec.record_id, { verification_status: 'verified' }).then(onRefresh)
                      }
                    >
                      Marcar verificado
                    </Button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {data.live_models.length > 0 && (
        <section className="border-border-light rounded-xl border p-5">
          <h3 className="mb-3 font-semibold">Proveniência dos Modelos Locais (Ollama)</h3>
          <div className="divide-border-light divide-y">
            {data.live_models.map((m) => (
              <div key={m.name} className="py-2.5 text-xs">
                <div className="font-semibold">
                  {m.name} ({m.role}) — {m.publisher}
                </div>
                <div className="text-text-secondary">
                  Jurisdição: {m.jurisdiction} · Classificação: <code>{m.control_classification}</code> · Licença: {m.license}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
