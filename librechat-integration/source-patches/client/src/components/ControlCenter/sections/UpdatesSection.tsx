import { useCallback, useEffect, useState } from 'react';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Download,
  History,
  KeyRound,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Upload,
} from 'lucide-react';
import { Button } from '@librechat/client';
import {
  acknowledgeUpdateNotice,
  approvePendingUpdate,
  checkUpdatesNow,
  deferPendingUpdate,
  fetchUpdatesStatus,
  formatTimestamp,
  importUsbUpdatePackage,
  pinUpdateVersion,
  rollbackUpdateSnapshot,
  schedulePendingUpdate,
  updateUpdatesPolicy,
} from '../api';
import type { UpdatesStatusData } from '../types';

const TYPE_LABELS: Record<string, string> = {
  stack: 'Sistema / Stack',
  models: 'Modelos IA',
  content: 'Conteúdo & Cláusulas',
  key_rotation: 'Rotação de Chave',
};

const STATUS_LABELS: Record<string, { label: string; cls: string }> = {
  applied: { label: 'Aplicada', cls: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300' },
  key_rotated: { label: 'Chave rodada', cls: 'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300' },
  rolled_back: { label: 'Rollback automático', cls: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300' },
  rejected: { label: 'Recusada', cls: 'border-red-500/30 bg-red-500/10 text-red-700 dark:text-red-300' },
};

export default function UpdatesSection() {
  const [status, setStatus] = useState<UpdatesStatusData | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [channel, setChannel] = useState('stable');
  const [approvalMode, setApprovalMode] = useState('manual');
  const [windowText, setWindowText] = useState('Dia 30 · 02:00-05:00');
  const [autoEnabled, setAutoEnabled] = useState(true);
  const [emergencyContract, setEmergencyContract] = useState(false);
  const [serverUrl, setServerUrl] = useState('');
  const [scheduleInputs, setScheduleInputs] = useState<Record<string, string>>({});
  const [pinInputs, setPinInputs] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    setErr('');
    try {
      const res = await fetchUpdatesStatus();
      setStatus(res);
      setChannel(res.channel || 'stable');
      setApprovalMode(res.approval_mode || 'manual');
      setWindowText(res.maintenance_window || 'Dia 30 · 02:00-05:00');
      setAutoEnabled(res.auto_updates_enabled !== false);
      setEmergencyContract(Boolean(res.emergency_window_contract));
      setServerUrl(res.update_server_url || '');
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao consultar atualizações.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const handleSavePolicy = async () => {
    setBusy('policy');
    setErr('');
    setMsg('');
    try {
      const next = await updateUpdatesPolicy({
        channel,
        approval_mode: approvalMode,
        maintenance_window: windowText,
        auto_updates_enabled: autoEnabled,
        emergency_window_contract: emergencyContract,
        update_server_url: serverUrl,
      });
      setStatus(next);
      setMsg(
        autoEnabled
          ? 'Política de atualizações guardada com sucesso.'
          : 'Política guardada: atualizações automáticas desligadas (risco de segurança registado na auditoria).',
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao guardar política.');
    } finally {
      setBusy('');
    }
  };

  const handleToggleAutoUpdates = async (nextEnabled: boolean) => {
    setBusy('auto');
    setErr('');
    setMsg('');
    try {
      const next = await updateUpdatesPolicy({ auto_updates_enabled: nextEnabled });
      setAutoEnabled(nextEnabled);
      setStatus(next);
      setMsg(
        nextEnabled
          ? 'Atualizações automáticas reativadas conforme o calendário mensal.'
          : 'Atualizações automáticas desligadas — o administrador assume o risco de segurança (registado na auditoria).',
      );
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao alterar atualizações automáticas.');
    } finally {
      setBusy('');
    }
  };

  const handleDefer = async (pkgId: string) => {
    const nextDate = new Date(Date.now() + 7 * 86400 * 1000).toISOString();
    setBusy(`def-${pkgId}`);
    setErr('');
    setMsg('');
    try {
      await deferPendingUpdate(pkgId, nextDate);
      setMsg(`Atualização '${pkgId}' adiada por 7 dias.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao adiar atualização.');
    } finally {
      setBusy('');
    }
  };

  const handleCheckNow = async () => {
    setBusy('check');
    setErr('');
    setMsg('');
    try {
      const res = await checkUpdatesNow(serverUrl);
      if (res.status === 'staged' && res.staged) {
        setMsg(`Nova atualização assinada verificada (${res.staged.package_id} · v${res.staged.version}).`);
      } else if (res.status === 'up_to_date') {
        setMsg(`A caixa já está na versão mais recente (v${res.version || ''}).`);
      } else {
        setMsg(res.detail || `Estado da verificação: ${res.status}.`);
      }
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao verificar atualizações.');
    } finally {
      setBusy('');
    }
  };

  const handlePin = async (ptype: 'stack' | 'models' | 'content', version: string | null) => {
    setBusy(`pin-${ptype}`);
    setErr('');
    setMsg('');
    try {
      await pinUpdateVersion(ptype, version);
      setMsg(
        version
          ? `Componente '${ptype}' fixado na versão v${version} (risco assumido pelo admin).`
          : `Fixação de versão removida de '${ptype}'.`,
      );
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao atualizar pin de versão.');
    } finally {
      setBusy('');
    }
  };

  const handleUsbImport = async (file: File | null) => {
    if (!file) return;
    setBusy('usb');
    setErr('');
    setMsg('');
    try {
      const res = await importUsbUpdatePackage(file);
      setMsg(`Pacote USB verificado (Ed25519 + SHA-256) e pronto para aprovação: ${res.staged.package_id} (${res.staged.version}).`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Pacote USB recusado.');
      await load();
    } finally {
      setBusy('');
    }
  };

  const handleSchedule = async (pkgId: string) => {
    const target = (scheduleInputs[pkgId] || windowText || 'Domingo 03:00').trim();
    setBusy(`sched-${pkgId}`);
    setErr('');
    setMsg('');
    try {
      await schedulePendingUpdate(pkgId, target);
      setMsg(`Atualização '${pkgId}' agendada para: ${target}.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao agendar atualização.');
    } finally {
      setBusy('');
    }
  };

  const handleApprove = async (pkgId: string) => {
    setBusy(`app-${pkgId}`);
    setErr('');
    setMsg('');
    try {
      const res = await approvePendingUpdate(pkgId);
      if (res.status === 'rolled_back') {
        setErr(`Falha pós-atualização em '${pkgId}': rollback automático executado (${res.error || 'healthcheck falhou'}).`);
      } else {
        setMsg(`Atualização '${pkgId}' instalada e validada pelos healthchecks.`);
      }
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao aplicar atualização.');
    } finally {
      setBusy('');
    }
  };

  const handleRollback = async (snapId: string) => {
    setBusy(`rb-${snapId}`);
    setErr('');
    setMsg('');
    try {
      await rollbackUpdateSnapshot(snapId);
      setMsg(`Sistema restaurado para o snapshot ${snapId}.`);
      await load();
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao executar rollback.');
    } finally {
      setBusy('');
    }
  };

  const handleAckNotice = async (noticeId: string) => {
    setBusy(`ack-${noticeId}`);
    try {
      const next = await acknowledgeUpdateNotice(noticeId);
      setStatus(next);
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Erro ao reconhecer aviso.');
    } finally {
      setBusy('');
    }
  };

  if (loading && !status) {
    return (
      <div className="border-border-light bg-surface-secondary rounded-xl border p-6 text-sm" data-testid="section-updates">
        A carregar estado das atualizações assinadas...
      </div>
    );
  }

  const unreadNotices = (status?.admin_notices || []).filter((n) => !n.acknowledged);

  return (
    <div className="flex flex-col gap-5" data-testid="section-updates">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="flex items-center gap-2 text-base font-semibold">
            <Download className="h-4 w-4" /> Atualizações Assinadas (O cliente puxa, nunca empurramos)
          </h2>
          <p className="text-text-secondary text-xs">
            Todos os pacotes (online ou Pen USB) são validados localmente por assinatura Ed25519 e SHA-256 antes de instalar.
          </p>
        </div>
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-700 dark:text-emerald-300">
          <KeyRound className="h-3.5 w-3.5" /> Chaves ativas: {status?.active_key_ids?.length || 0}
        </span>
      </div>

      {msg && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-3 text-xs text-emerald-800 dark:text-emerald-200">
          {msg}
        </div>
      )}
      {err && (
        <div role="alert" className="rounded-lg border border-red-500/30 bg-red-500/10 p-3 text-xs text-red-700 dark:text-red-300">
          {err}
        </div>
      )}

      {/* Unread Rollback / Update Notices */}
      {unreadNotices.map((n) => (
        <div
          key={n.id}
          data-testid={`update-notice-${n.id}`}
          className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
            <div>
              <div className="font-semibold text-amber-900 dark:text-amber-100">{n.title}</div>
              <div className="text-text-secondary mt-0.5">{n.message}</div>
            </div>
          </div>
          <Button size="sm" variant="outline" disabled={busy === `ack-${n.id}`} onClick={() => void handleAckNotice(n.id)}>
            Marcar como lido
          </Button>
        </div>
      ))}

      {/* Current Installed Versions + Pin Control */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {(['stack', 'models', 'content'] as const).map((ptype) => {
          const curVer = status?.current_versions?.[ptype] || '2.2.0';
          const pinned = status?.pinned_versions?.[ptype] || '';
          const label = ptype === 'stack' ? 'Sistema / Stack' : ptype === 'models' ? 'Modelos IA Locais' : 'Conteúdo (Cláusulas & Templates)';
          return (
            <div key={ptype} className="border-border-light bg-surface-secondary rounded-xl border p-4">
              <div className="flex items-center justify-between gap-2">
                <div className="text-text-secondary text-xs">{label}</div>
                {pinned && (
                  <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-700 dark:text-amber-300">
                    Pin v{pinned}
                  </span>
                )}
              </div>
              <div className="mt-1 text-xl font-semibold">v{curVer}</div>
              <div className="mt-2 flex items-center gap-1.5">
                {pinned ? (
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy === `pin-${ptype}`}
                    onClick={() => void handlePin(ptype, null)}
                  >
                    Remover pin ({ptype})
                  </Button>
                ) : (
                  <>
                    <input
                      type="text"
                      aria-label={`Versão para fixar ${ptype}`}
                      placeholder={curVer}
                      value={pinInputs[ptype] || ''}
                      onChange={(e) => setPinInputs((prev) => ({ ...prev, [ptype]: e.target.value }))}
                      className="border-border-light bg-surface-primary w-24 rounded border px-2 py-1 text-xs"
                    />
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy === `pin-${ptype}`}
                      onClick={() => void handlePin(ptype, (pinInputs[ptype] || curVer).trim())}
                    >
                      Fixar ({ptype})
                    </Button>
                  </>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Monthly Calendar Banner */}
      <section
        data-testid="updates-monthly-calendar"
        className="border-border-light bg-surface-secondary rounded-xl border p-4 text-xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="font-semibold">Calendário Mensal de Atualizações</div>
            <div className="text-text-secondary mt-0.5">
              Dia {status?.monthly_schedule?.beta_day ?? 25}: entrada em <strong>beta</strong> · Dia {status?.monthly_schedule?.stable_day ?? 30} (em Fev: último dia): promoção a <strong>stable</strong> · Janela {status?.monthly_schedule?.window_start ?? '02:00'}–{status?.monthly_schedule?.window_end ?? '05:00'} · Máx. {status?.monthly_schedule?.max_retries ?? 3} tentativas · Dia {status?.monthly_schedule?.report_day ?? 1}: relatório mensal local.
            </div>
            {status?.next_window && (
              <div className="mt-1 font-mono text-[11px]">
                Próxima janela ({status.next_window.channel}): {status.next_window.date} ({status.next_window.window_start}–{status.next_window.window_end})
              </div>
            )}
          </div>
          <label className="flex items-center gap-2 font-medium">
            <input
              type="checkbox"
              aria-label="Atualizações automáticas"
              checked={autoEnabled}
              disabled={busy === 'auto'}
              onChange={(e) => void handleToggleAutoUpdates(e.target.checked)}
            />
            <span>{autoEnabled ? 'Automáticas ativas' : 'Automáticas desligadas (risco assumido)'}</span>
          </label>
        </div>
        {!autoEnabled && (
          <div className="mt-2 rounded border border-amber-500/40 bg-amber-500/10 p-2 text-amber-800 dark:text-amber-200">
            Aviso: atualizações automáticas desligadas. O administrador assume o risco de segurança até reativar ou instalar manualmente.
          </div>
        )}
      </section>

      {/* Policy + USB Import */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <ShieldCheck className="h-4 w-4" /> Canal e Janela de Manutenção
          </h3>
          <div className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
            <label className="flex flex-col gap-1">
              <span className="text-text-secondary">Canal de atualizações</span>
              <select
                aria-label="Canal de atualizações"
                value={channel}
                onChange={(e) => setChannel(e.target.value)}
                className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5"
              >
                <option value="stable">Estável (stable — clientes)</option>
                <option value="beta">Beta (pilotos voluntários)</option>
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="text-text-secondary">Modo de aprovação</span>
              <select
                aria-label="Modo de aprovação"
                value={approvalMode}
                onChange={(e) => setApprovalMode(e.target.value)}
                className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5"
              >
                <option value="manual">Aprovação manual por atualização</option>
                <option value="window">Agendar na janela de manutenção</option>
              </select>
            </label>
            <label className="flex flex-col gap-1 sm:col-span-2">
              <span className="text-text-secondary">Janela preferida (ex.: Dia 30 · 02:00-05:00)</span>
              <input
                type="text"
                aria-label="Janela de manutenção"
                value={windowText}
                onChange={(e) => setWindowText(e.target.value)}
                className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5"
              />
            </label>
            <label className="flex flex-col gap-1 sm:col-span-2">
              <span className="text-text-secondary">Servidor HTTPS de atualizações (vazio = offline/USB)</span>
              <input
                type="url"
                aria-label="Servidor HTTPS de atualizações"
                placeholder="https://updates.aegisbox.pt"
                value={serverUrl}
                onChange={(e) => setServerUrl(e.target.value)}
                className="border-border-light bg-surface-primary rounded border px-2.5 py-1.5"
              />
            </label>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <Button size="sm" disabled={busy === 'policy'} onClick={() => void handleSavePolicy()}>
              Guardar política
            </Button>
            <Button size="sm" variant="outline" disabled={busy === 'check'} onClick={() => void handleCheckNow()}>
              Verificar atualizações agora
            </Button>
          </div>
        </section>

        <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
          <h3 className="flex items-center gap-2 text-sm font-semibold">
            <Upload className="h-4 w-4" /> Importar por Pen USB (modo offline total)
          </h3>
          <p className="text-text-secondary mt-1 text-xs">
            Selecione o ficheiro <code>.zip</code> entregue por USB. A assinatura Ed25519 e os hashes SHA-256 de cada artefacto são verificados antes de listar como pendente.
          </p>
          <div className="mt-3">
            <input
              type="file"
              accept=".zip"
              aria-label="Importar pacote USB assinado"
              disabled={busy === 'usb'}
              onChange={(e) => {
                const f = e.target.files?.[0] || null;
                void handleUsbImport(f);
                e.target.value = '';
              }}
              className="text-xs"
            />
          </div>
          <div className="text-text-secondary mt-2 text-[11px]">
            Nenhum ficheiro é instalado sem verificação bem-sucedida e aprovação do administrador.
          </div>
        </section>
      </div>

      {/* Pending Verified Updates */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <CalendarClock className="h-4 w-4" /> Atualizações Disponíveis / Pendentes ({status?.pending?.length || 0})
        </h3>
        {(status?.pending?.length || 0) === 0 ? (
          <div className="text-text-secondary mt-3 text-xs">Nenhuma atualização pendente neste momento.</div>
        ) : (
          <div className="mt-3 space-y-3">
            {status!.pending.map((p) => (
              <div key={p.package_id} className="border-border-light bg-surface-primary rounded-lg border p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">
                      {TYPE_LABELS[p.package_type] || p.package_type} · v{p.version}
                    </span>
                    <span className="bg-surface-secondary rounded px-1.5 py-0.5 font-mono text-[10px]">{p.channel}</span>
                    <span className="bg-surface-secondary rounded px-1.5 py-0.5 text-[10px]">origem: {p.source}</span>
                    {p.security_critical && (
                      <span className="inline-flex items-center gap-1 rounded border border-red-500/30 bg-red-500/10 px-1.5 py-0.5 text-[10px] text-red-700 dark:text-red-300">
                        <ShieldAlert className="h-3 w-3" /> Segurança crítica
                      </span>
                    )}
                    {p.reboot_required && (
                      <span className="rounded border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-700">
                        Reinício necessário
                      </span>
                    )}
                  </div>
                  <span className="text-text-secondary">
                    {p.scheduled_for ? `Agendada: ${p.scheduled_for}` : 'Aguarda aprovação manual'}
                  </span>
                </div>
                <p className="text-text-primary mt-2 whitespace-pre-wrap">{p.changelog_pt}</p>
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    aria-label={`Agendar ${p.package_id}`}
                    placeholder={windowText || 'Domingo 03:00'}
                    value={scheduleInputs[p.package_id] || ''}
                    onChange={(e) => setScheduleInputs((prev) => ({ ...prev, [p.package_id]: e.target.value }))}
                    className="border-border-light bg-surface-secondary w-44 rounded border px-2 py-1 text-xs"
                  />
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy === `sched-${p.package_id}`}
                    onClick={() => void handleSchedule(p.package_id)}
                  >
                    Agendar
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy === `def-${p.package_id}`}
                    onClick={() => void handleDefer(p.package_id)}
                  >
                    Adiar
                  </Button>
                  <Button
                    size="sm"
                    disabled={busy === `app-${p.package_id}`}
                    onClick={() => void handleApprove(p.package_id)}
                  >
                    <CheckCircle2 className="h-3.5 w-3.5" /> Aprovar e instalar
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* History & Rollback Snapshots */}
      <section className="border-border-light bg-surface-secondary rounded-xl border p-4">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <History className="h-4 w-4" /> Histórico de Atualizações &amp; Rollbacks ({status?.history?.length || 0})
        </h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="text-text-secondary border-border-light border-b">
              <tr>
                <th className="py-1.5">Data</th>
                <th className="py-1.5">Estado</th>
                <th className="py-1.5">Tipo / Versão</th>
                <th className="py-1.5">Origem</th>
                <th className="py-1.5">Detalhe</th>
                <th className="py-1.5 text-right">Snapshot</th>
              </tr>
            </thead>
            <tbody>
              {(status?.history || []).slice(0, 20).map((h) => {
                const st = STATUS_LABELS[h.status] || { label: h.status, cls: 'border-border-light' };
                return (
                  <tr key={h.id} className="border-border-light/50 border-b">
                    <td className="py-1.5 whitespace-nowrap">{formatTimestamp(h.timestamp)}</td>
                    <td className="py-1.5">
                      <span className={`rounded border px-1.5 py-0.5 text-[10px] ${st.cls}`}>{st.label}</span>
                    </td>
                    <td className="py-1.5">
                      {h.package_type ? (TYPE_LABELS[h.package_type] || h.package_type) : '—'}{' '}
                      {h.version ? `v${h.version}` : h.attempted_version ? `v${h.attempted_version}` : ''}
                    </td>
                    <td className="py-1.5">{h.source || '—'}</td>
                    <td className="text-text-secondary max-w-[260px] truncate py-1.5" title={h.error || h.error_code || ''}>
                      {h.error || h.error_code || 'Verificada e concluída'}
                    </td>
                    <td className="py-1.5 text-right whitespace-nowrap">
                      {h.snapshot_id && status?.snapshots?.includes(h.snapshot_id) ? (
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={busy === `rb-${h.snapshot_id}`}
                          onClick={() => void handleRollback(h.snapshot_id!)}
                        >
                          <RotateCcw className="h-3.5 w-3.5" /> Repor
                        </Button>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                );
              })}
              {(status?.history?.length || 0) === 0 && (
                <tr>
                  <td colSpan={6} className="text-text-secondary py-4 text-center">
                    Ainda sem histórico de atualizações.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
