import { useState } from 'react';
import { FileText, Search } from 'lucide-react';
import { Button } from '@librechat/client';
import { formatTimestamp, humanizeAuditLabel, shortActor, statusInfo } from '../api';
import type { AuditData } from '../types';

export default function AuditSection({
  data,
  loading = false,
  onPageChange,
}: {
  data: AuditData;
  loading?: boolean;
  onPageChange?: (limit: number, offset: number, source?: string, q?: string) => void;
}) {
  const [searchText, setSearchText] = useState('');
  const [sourceFilter, setSourceFilter] = useState('all');

  const totalCount = data.total_count ?? data.total_returned;
  const pageLimit = data.limit || 50;
  const pageOffset = data.offset || 0;
  const startRow = totalCount === 0 || data.events.length === 0 ? 0 : pageOffset + 1;
  const endRow = pageOffset + data.events.length;
  const hasPrev = pageOffset > 0;
  const hasNext = Boolean(data.has_more);

  const coverageRows = Object.entries(data.coverage || {}).map(([key, st]) => ({
    key,
    label: key.replace(/_/g, ' '),
    status: st,
  }));

  return (
    <div className="flex flex-col gap-5" data-testid="section-audit">
      <section className="border-border-light bg-surface-secondary rounded-xl border p-5">
        <h2 className="mb-3 font-semibold">Cobertura Real de Auditoria</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {coverageRows.map((row) => {
            const badge = statusInfo(row.status);
            return (
              <div key={row.key} className="border-border-light rounded-lg border p-3">
                <div className="text-xs font-medium capitalize">{row.label}</div>
                <span className={`mt-2 inline-block rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.badgeClass}`}>
                  {badge.label}
                </span>
              </div>
            );
          })}
        </div>
        <p className="text-text-secondary mt-3 text-xs">{data.note}</p>
      </section>

      <section className="border-border-light rounded-xl border p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <FileText className="text-text-secondary h-5 w-5" />
            <h2 className="font-semibold">Registo Unificado de Eventos</h2>
          </div>
          <div className="text-text-secondary flex flex-wrap items-center gap-2 text-xs">
            <span>
              {totalCount > 0 ? `Mostrando ${startRow}–${endRow} de ${totalCount}` : `${data.total_returned} evento(s)`}
            </span>
            {onPageChange && (
              <>
                <select
                  aria-label="Filtrar origem auditoria"
                  value={sourceFilter}
                  onChange={(e) => {
                    const next = e.target.value;
                    setSourceFilter(next);
                    onPageChange(pageLimit, 0, next, searchText);
                  }}
                  className="border-border-light bg-surface-primary rounded border px-1.5 py-0.5 text-xs"
                >
                  <option value="all">Todas as origens</option>
                  <option value="catalog">Documentos</option>
                  <option value="scanner_worker">Scanner Worker</option>
                  <option value="ai_security">AI Security</option>
                  <option value="compliance">Compliance</option>
                  <option value="sovereignty">Soberania</option>
                </select>
                <div className="flex items-center gap-1">
                  <input
                    type="text"
                    aria-label="Pesquisar auditoria"
                    placeholder="Pesquisar ação/recurso"
                    value={searchText}
                    onChange={(e) => setSearchText(e.target.value)}
                    className="border-border-light bg-surface-primary rounded border px-2 py-0.5 text-xs"
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onPageChange(pageLimit, 0, sourceFilter, searchText)}
                  >
                    <Search className="h-3 w-3" />
                  </Button>
                </div>
                <select
                  aria-label="Eventos por página"
                  disabled={loading}
                  value={pageLimit}
                  onChange={(e) => onPageChange(Number(e.target.value), 0, sourceFilter, searchText)}
                  className="border-border-light bg-surface-primary rounded border px-1.5 py-0.5 text-xs"
                >
                  <option value={25}>25</option>
                  <option value={50}>50</option>
                  <option value={100}>100</option>
                </select>
              </>
            )}
          </div>
        </div>

        {data.events.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-border-light text-text-secondary border-b text-xs">
                <tr>
                  <th className="py-2 pr-3">Origem</th>
                  <th className="py-2 pr-3">Ação / Evento</th>
                  <th className="py-2 pr-3">Recurso</th>
                  <th className="py-2 pr-3">Ator</th>
                  <th className="py-2">Data / Hora</th>
                </tr>
              </thead>
              <tbody className="divide-border-light divide-y">
                {data.events.map((evt, idx) => (
                  <tr key={evt.event_id || `${evt.seq}-${idx}`}>
                    <td className="text-text-secondary py-2.5 pr-3 text-xs">{evt.source}</td>
                    <td className="py-2.5 pr-3 font-medium">{humanizeAuditLabel(evt.label)}</td>
                    <td className="py-2.5 pr-3 text-xs">{evt.resource || evt.document_name || evt.document_id}</td>
                    <td className="text-text-secondary py-2.5 pr-3 text-xs">
                      {shortActor(evt.actor_id)}
                    </td>
                    <td className="text-text-secondary py-2.5 text-xs">
                      {formatTimestamp(evt.timestamp)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-text-secondary py-6 text-sm">
            Nenhum evento administrativo registado no catálogo até ao momento.
          </p>
        )}
        {onPageChange && totalCount > 0 && (
          <div className="border-border-light mt-4 flex items-center justify-between border-t pt-3 text-xs">
            <span className="text-text-secondary">
              Página {Math.floor(pageOffset / pageLimit) + 1} · Total: {totalCount}
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={loading || !hasPrev}
                onClick={() => onPageChange(pageLimit, Math.max(0, pageOffset - pageLimit), sourceFilter, searchText)}
              >
                Anterior
              </Button>
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={loading || !hasNext}
                onClick={() => onPageChange(pageLimit, pageOffset + pageLimit, sourceFilter, searchText)}
              >
                Seguinte
              </Button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
