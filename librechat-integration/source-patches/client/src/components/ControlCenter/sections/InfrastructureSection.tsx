import { Server } from 'lucide-react';
import { formatBytes, formatUptime, statusInfo } from '../api';
import type { InfrastructureData } from '../types';

export default function InfrastructureSection({ data }: { data: InfrastructureData }) {
  return (
    <div className="flex flex-col gap-5" data-testid="section-infrastructure">
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Uptime do Gateway FastAPI</div>
          <div className="mt-2 text-xl font-semibold">{formatUptime(data.resources.uptime_seconds)}</div>
          <div className="text-text-secondary mt-1 text-xs">
            Fonte de estado: {data.resources.container_status_source || 'sondas HTTP/TCP'}
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Catálogo SQLite &amp; Originais</div>
          <div className="mt-2 text-xl font-semibold">{formatBytes(data.resources.catalog_sqlite_bytes)}</div>
          <div className="text-text-secondary mt-1 text-xs">
            Originais: {formatBytes(data.resources.originals_bytes)}
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Disco do Volume de Dados</div>
          <div className="mt-2 text-xl font-semibold">
            {data.resources.disk_free_bytes != null ? `${formatBytes(data.resources.disk_free_bytes)} livres` : '—'}
          </div>
          <div className="text-text-secondary mt-1 text-xs">
            {data.resources.disk_total_bytes != null
              ? `${formatBytes(data.resources.disk_used_bytes)} usados de ${formatBytes(data.resources.disk_total_bytes)}`
              : 'Uso de disco indisponível'}
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">CPU &amp; Carga Média (1m)</div>
          <div className="mt-2 text-xl font-semibold">
            {data.resources.cpu_count != null ? `${data.resources.cpu_count} vCPU(s)` : '—'}
          </div>
          <div className="text-text-secondary mt-1 text-xs">
            {data.resources.host_metrics_supported && data.resources.load_avg_1m != null
              ? `Load avg 1m: ${data.resources.load_avg_1m.toFixed(2)}`
              : 'Carga /proc disponível apenas em Linux'}
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Memória RAM do Host</div>
          <div className="mt-2 text-xl font-semibold">
            {data.resources.host_metrics_supported && data.resources.memory_available_bytes != null
              ? `${formatBytes(data.resources.memory_available_bytes)} disp.`
              : 'Indisponível'}
          </div>
          <div className="text-text-secondary mt-1 text-xs">
            {data.resources.host_metrics_supported && data.resources.memory_total_bytes != null
              ? `Total Linux: ${formatBytes(data.resources.memory_total_bytes)}`
              : 'Métrica /proc/meminfo apenas em Linux'}
          </div>
        </div>
        <div className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <div className="text-text-secondary text-xs">Isolamento do Socket Docker</div>
          <div className="mt-2 text-xl font-semibold">
            {data.resources.docker_socket_exposed ? 'Exposto' : 'Protegido (Não exposto)'}
          </div>
          <div className="text-text-secondary mt-1 text-xs">
            Sem acesso direto ao daemon Docker no runtime web
          </div>
        </div>
      </section>

      <section className="border-border-light rounded-xl border p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Server className="text-text-secondary h-5 w-5" />
            <h2 className="font-semibold">Estado dos Serviços e Bases de Dados</h2>
          </div>
          <span className="text-text-secondary text-xs">
            {data.healthy_count} de {data.total_count} operacionais
          </span>
        </div>

        {data.services.length ? (
          <div className="divide-border-light divide-y">
            {data.services.map((service) => {
              const badge = statusInfo(service.status);
              return (
                <div
                  key={service.id}
                  className="flex flex-wrap items-center justify-between gap-4 py-3.5"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <span className={`inline-block h-2.5 w-2.5 shrink-0 rounded-full ${badge.dotClass}`} />
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium">{service.name}</div>
                      <div className="text-text-secondary text-xs">
                        {service.role} · {service.detail}
                      </div>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-3">
                    <span className="text-text-secondary text-xs">
                      {service.latency_ms == null ? '—' : `${service.latency_ms} ms`}
                    </span>
                    <span className="text-text-secondary hidden text-xs sm:inline">
                      {service.probe_type}
                    </span>
                    <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${badge.badgeClass}`}>
                      {badge.label}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="text-text-secondary text-sm">Sem serviços reportados.</p>
        )}
      </section>
    </div>
  );
}
