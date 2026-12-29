import { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  KeyRound,
  Lock,
  MailPlus,
  Search,
  Shield,
  ShieldCheck,
  Trash2,
  UserCheck,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { Button, Spinner } from '@librechat/client';
import {
  ControlCenterApiError,
  addGroupMember,
  createAccessGroup,
  createManagedUser,
  createUserInvite,
  deleteAccessGroup,
  deleteManagedUser,
  downloadOffboardingCertificatePdf,
  enrollMfaTotp,
  eraseOffboardingVault,
  exportOffboardingZip,
  exportUserConversations,
  fetchAccessGroups,
  fetchAggregatedUsageReport,
  fetchManagedUsers,
  fetchMfaStatus,
  fetchUserInvites,
  formatTimestamp,
  regenerateMyRecoveryCodes,
  removeGroupMember,
  revokeUserInvite,
  suspendManagedUser,
  updateManagedUserRole,
  updateMfaPolicy,
  verifyMfaTotp,
} from '../api';
import type {
  AccessGroupRecord,
  MfaStatusResponse,
  UsageReportResponse,
  UserInviteRecord,
  UsersListResponse,
} from '../types';

type UsersTab = 'accounts' | 'groups' | 'mfa' | 'usage';

export default function UsersSection() {
  const [tab, setTab] = useState<UsersTab>('accounts');
  const [data, setData] = useState<UsersListResponse | null>(null);
  const [invites, setInvites] = useState<UserInviteRecord[]>([]);
  const [groups, setGroups] = useState<AccessGroupRecord[]>([]);
  const [mfaStatus, setMfaStatus] = useState<MfaStatusResponse | null>(null);
  const [usage, setUsage] = useState<UsageReportResponse | null>(null);
  const [usageDays, setUsageDays] = useState<7 | 30 | 90>(30);

  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string>('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');

  // Create user directly
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'USER' | 'ADMIN'>('USER');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const [offboardingUserId, setOffboardingUserId] = useState<string | null>(null);
  const [offboardingState, setOffboardingState] = useState<{
    suspended?: boolean;
    exported?: boolean;
    conversationsCount?: number;
    certificateId?: string;
  }>({});

  // Invite provisioning
  const [invName, setInvName] = useState('');
  const [invEmail, setInvEmail] = useState('');
  const [invRole, setInvRole] = useState<'USER' | 'ADMIN'>('USER');
  const [lastInviteToken, setLastInviteToken] = useState<string | null>(null);

  // Groups
  const [grpName, setGrpName] = useState('');
  const [grpDesc, setGrpDesc] = useState('');
  const [selectedMemberByGroup, setSelectedMemberByGroup] = useState<Record<string, string>>({});

  // MFA enrollment & recovery
  const [enrollData, setEnrollData] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [totpInput, setTotpInput] = useState('');
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError('');
    try {
      const res = await fetchManagedUsers(signal);
      if (!signal?.aborted) setData(res);
      try {
        const invRes = await fetchUserInvites(signal);
        if (!signal?.aborted && Array.isArray(invRes?.invites)) setInvites(invRes.invites);
      } catch {
        // Optional endpoint fallback in legacy mocks
      }
      try {
        const grpRes = await fetchAccessGroups(signal);
        if (!signal?.aborted && Array.isArray(grpRes?.groups)) setGroups(grpRes.groups);
      } catch {
        // Optional
      }
      try {
        const mfaRes = await fetchMfaStatus(signal);
        if (!signal?.aborted && mfaRes && typeof mfaRes.enabled === 'boolean') {
          setMfaStatus(mfaRes);
        }
      } catch {
        // Optional
      }
    } catch (err) {
      if (!signal?.aborted) {
        setError(
          err instanceof ControlCenterApiError
            ? err.message
            : 'Não foi possível carregar os utilizadores.',
        );
      }
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  const loadUsage = useCallback(async (days: 7 | 30 | 90) => {
    setBusyId('usage');
    setError('');
    try {
      const res = await fetchAggregatedUsageReport(days);
      setUsage(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar relatório agregado.');
    } finally {
      setBusyId('');
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  useEffect(() => {
    if (tab === 'usage') {
      void loadUsage(usageDays);
    }
  }, [tab, usageDays, loadUsage]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setBusyId('create');
    try {
      const res = await createManagedUser({
        name: name.trim(),
        email: email.trim(),
        password,
        role,
      });
      setName('');
      setEmail('');
      setPassword('');
      setRole('USER');
      setNotice(`Utilizador "${res.user.email}" criado (${res.user.role}). Já pode iniciar sessão em /login.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao criar utilizador.');
    } finally {
      setBusyId('');
    }
  };

  const handleCreateInvite = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setLastInviteToken(null);
    setBusyId('invite');
    try {
      const res = await createUserInvite({
        name: invName.trim(),
        email: invEmail.trim(),
        role: invRole,
        expires_in_hours: 72,
      });
      setInvName('');
      setInvEmail('');
      setInvRole('USER');
      setLastInviteToken(res.invite_token);
      setNotice(`Convite gerado para "${res.invite.email}" (válido por 72h). Entregue o token ao utilizador (exibido uma única vez).`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao criar convite.');
    } finally {
      setBusyId('');
    }
  };

  const handleRevokeInvite = async (inviteId: string) => {
    setBusyId(`rev-${inviteId}`);
    setError('');
    try {
      await revokeUserInvite(inviteId);
      setNotice('Convite revogado.');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao revogar convite.');
    } finally {
      setBusyId('');
    }
  };

  const handleRoleToggle = async (userId: string, currentRole: string, userEmail: string) => {
    const nextRole: 'USER' | 'ADMIN' = currentRole === 'ADMIN' ? 'USER' : 'ADMIN';
    setError('');
    setNotice('');
    setBusyId(`role-${userId}`);
    try {
      await updateManagedUserRole(userId, nextRole);
      setNotice(
        nextRole === 'ADMIN'
          ? `${userEmail} promovido a Administrador.`
          : `${userEmail} alterado para Utilizador.`,
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao alterar perfil.');
    } finally {
      setBusyId('');
    }
  };

  const handleDelete = async (userId: string, userEmail: string) => {
    setError('');
    setNotice('');
    setBusyId(`del-${userId}`);
    try {
      await deleteManagedUser(userId);
      setConfirmDeleteId(null);
      setNotice(`Utilizador ${userEmail} removido.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao remover utilizador.');
    } finally {
      setBusyId('');
    }
  };

  const handleOffboardSuspend = async (userId: string) => {
    setBusyId('offb-suspend');
    setError('');
    try {
      const res = await suspendManagedUser(userId);
      setOffboardingState((prev) => ({ ...prev, suspended: true }));
      setNotice(`Conta suspensa e ${res.sessions_revoked} sessão(ões) revogada(s) de imediato.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao suspender conta.');
    } finally {
      setBusyId('');
    }
  };

  const handleOffboardExport = async (userId: string) => {
    setBusyId('offb-export');
    setError('');
    try {
      const conv = await exportUserConversations(userId, false);
      const blob = await exportOffboardingZip(userId, conv.conversations);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `cofre_export_${userId.slice(-8)}.zip`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      setOffboardingState((prev) => ({ ...prev, exported: true, conversationsCount: conv.conversations_count }));
      setNotice('Exportação aberta (ZIP: documentos + conversas) concluída.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao exportar cofre.');
    } finally {
      setBusyId('');
    }
  };

  const handleOffboardErase = async (userId: string) => {
    setBusyId('offb-erase');
    setError('');
    try {
      const conv = await exportUserConversations(userId, true);
      const res = await eraseOffboardingVault(userId, conv.conversations_count || offboardingState.conversationsCount || 0);
      setOffboardingState((prev) => ({ ...prev, certificateId: res.certificate_id }));
      setNotice(
        `Cofre eliminado (${res.deleted_documents_count} doc(s), ${res.deleted_conversations_count} conversa(s)). Memória corporativa intacta (${res.corporate_preserved_count}).`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao eliminar cofre pessoal.');
    } finally {
      setBusyId('');
    }
  };

  const handleDownloadCert = async (certId: string) => {
    setError('');
    try {
      const blob = await downloadOffboardingCertificatePdf(certId);
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `${certId}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao descarregar certificado PDF.');
    }
  };

  const handleCreateGroup = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setNotice('');
    setBusyId('group');
    try {
      await createAccessGroup({ name: grpName.trim(), description: grpDesc.trim() });
      setGrpName('');
      setGrpDesc('');
      setNotice('Grupo departamental criado.');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao criar grupo.');
    } finally {
      setBusyId('');
    }
  };

  const handleDeleteGroup = async (gid: string) => {
    setError('');
    setBusyId(`gdel-${gid}`);
    try {
      await deleteAccessGroup(gid);
      setNotice('Grupo removido.');
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Não foi possível remover o grupo (verifique se tem documentos associados).');
    } finally {
      setBusyId('');
    }
  };

  const handleAddMember = async (gid: string) => {
    const uid = selectedMemberByGroup[gid];
    if (!uid) return;
    setError('');
    setBusyId(`gadd-${gid}`);
    try {
      await addGroupMember(gid, uid);
      setSelectedMemberByGroup((prev) => ({ ...prev, [gid]: '' }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao adicionar membro.');
    } finally {
      setBusyId('');
    }
  };

  const handleRemoveMember = async (gid: string, uid: string) => {
    setError('');
    setBusyId(`grem-${gid}-${uid}`);
    try {
      await removeGroupMember(gid, uid);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao remover membro.');
    } finally {
      setBusyId('');
    }
  };

  const handleStartMfa = async () => {
    setError('');
    setBusyId('mfa-enroll');
    try {
      const res = await enrollMfaTotp();
      setEnrollData({ secret: res.secret, otpauth_uri: res.otpauth_uri });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao iniciar TOTP.');
    } finally {
      setBusyId('');
    }
  };

  const handleVerifyMfa = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setBusyId('mfa-verify');
    try {
      const res = await verifyMfaTotp(totpInput.trim());
      setMfaStatus(res.mfa);
      setRecoveryCodes(res.recovery_codes);
      setEnrollData(null);
      setTotpInput('');
      setNotice('MFA/TOTP ativado com sucesso. Guarde os códigos de recuperação em local seguro.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Código TOTP inválido.');
    } finally {
      setBusyId('');
    }
  };

  const handleToggleUsersMfa = async () => {
    if (!mfaStatus) return;
    setError('');
    setBusyId('mfa-policy');
    try {
      const res = await updateMfaPolicy(!mfaStatus.users_mfa_required);
      setMfaStatus((prev) => (prev ? { ...prev, users_mfa_required: res.users_mfa_required } : prev));
      setNotice(
        res.users_mfa_required
          ? 'Política atualizada: MFA/TOTP agora obrigatório para todos os utilizadores.'
          : 'Política atualizada: MFA/TOTP opcional para utilizadores (permanece obrigatório para ADMIN).',
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao atualizar política MFA.');
    } finally {
      setBusyId('');
    }
  };

  const handleRegenerateRecovery = async () => {
    setError('');
    setBusyId('regen');
    try {
      const res = await regenerateMyRecoveryCodes();
      setRecoveryCodes(res.recovery_codes);
      setNotice('Novos códigos de recuperação gerados (os anteriores foram invalidados).');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao regenerar códigos.');
    } finally {
      setBusyId('');
    }
  };

  const users = Array.isArray(data?.users) ? data.users : [];
  const normQ = query.trim().toLowerCase();
  const filtered = normQ
    ? users.filter(
        (u) =>
          u.name.toLowerCase().includes(normQ) ||
          u.email.toLowerCase().includes(normQ) ||
          u.role.toLowerCase().includes(normQ),
      )
    : users;

  const adminCount = data?.admin_count ?? users.filter((u) => u.role === 'ADMIN').length;
  const userCount = Math.max(0, (data?.total ?? users.length) - adminCount);
  const userMap = Object.fromEntries(users.map((u) => [u.id, u]));

  return (
    <div className="flex flex-col gap-5" data-testid="section-users">
      {/* KPIs */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm">
          <div className="text-text-secondary flex items-center justify-between text-xs font-medium">
            <span>Total de Utilizadores</span>
            <Users className="size-4 text-indigo-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums">{data?.total ?? users.length}</div>
        </div>
        <div className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm">
          <div className="text-text-secondary flex items-center justify-between text-xs font-medium">
            <span>Administradores</span>
            <Shield className="size-4 text-indigo-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums">{adminCount}</div>
        </div>
        <div className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm">
          <div className="text-text-secondary flex items-center justify-between text-xs font-medium">
            <span>Grupos / Departamentos</span>
            <Lock className="size-4 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums">{groups.length || userCount}</div>
        </div>
      </div>

      {/* Inner Navigation Tabs */}
      <div role="tablist" aria-label="Secções de utilizadores e acessos" className="border-border-light flex flex-wrap gap-1.5 border-b pb-2">
        {(
          [
            { id: 'accounts', label: 'Contas & Convites', icon: UserPlus },
            { id: 'groups', label: 'Grupos & ACL', icon: Lock },
            { id: 'mfa', label: 'Política MFA/TOTP', icon: ShieldCheck },
            { id: 'usage', label: 'Utilização Agregada', icon: BarChart3 },
          ] as const
        ).map((item) => {
          const Icon = item.icon;
          return (
            <Button
              key={item.id}
              type="button"
              role="tab"
              size="sm"
              aria-selected={tab === item.id}
              variant={tab === item.id ? 'default' : 'ghost'}
              onClick={() => setTab(item.id)}
              className="gap-1.5 text-xs"
            >
              <Icon className="size-3.5" aria-hidden="true" />
              {item.label}
            </Button>
          );
        })}
      </div>

      {error && (
        <p role="alert" className="border-red-300 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200 rounded-xl border px-4 py-2.5 text-xs">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200 rounded-xl border px-4 py-2.5 text-xs">
          {notice}
        </p>
      )}

      {tab === 'accounts' && (
        <>
          <div className="border-indigo-200 bg-indigo-50/60 text-indigo-950 dark:border-indigo-900 dark:bg-indigo-950/30 dark:text-indigo-100 rounded-2xl border p-4 text-xs leading-relaxed">
            <strong>Modelo de acessos AegisBox:</strong> O 1.º utilizador criado na instalação recebe
            automaticamente perfil de <strong>Administrador</strong>. Todos os utilizadores podem executar
            ferramentas de IA, validação, criação documental e diagnósticos no seu espaço privado;{' '}
            <strong>apenas administradores</strong> carregam documentos corporativos partilhados e gerem
            contas de utilizadores.
          </div>

          {/* Provision by Invite (no manual admin password) */}
          <form onSubmit={(e) => void handleCreateInvite(e)} className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm sm:p-5">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <MailPlus className="size-4 text-indigo-600" aria-hidden="true" />
              Convidar Utilizador (Provisionamento sem palavra-passe manual)
            </h2>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <input aria-label="Nome do convidado" required minLength={2} placeholder="Nome completo" value={invName} onChange={(e) => setInvName(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <input aria-label="Email do convidado" type="email" required placeholder="email@empresa.pt" value={invEmail} onChange={(e) => setInvEmail(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <select aria-label="Perfil do convidado" value={invRole} onChange={(e) => setInvRole(e.target.value === 'ADMIN' ? 'ADMIN' : 'USER')} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500">
                <option value="USER">Utilizador (Padrão)</option>
                <option value="ADMIN">Administrador</option>
              </select>
              <Button type="submit" disabled={busyId === 'invite'} className="bg-indigo-600 text-white hover:bg-indigo-700">
                {busyId === 'invite' ? <Spinner className="size-4" /> : <MailPlus className="size-4" />}
                Gerar Convite
              </Button>
            </div>
            {lastInviteToken && (
              <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50/80 p-2.5 text-xs text-amber-950 dark:border-amber-800 dark:bg-amber-950/35 dark:text-amber-100">
                <strong>Token de uso único (exibido uma só vez):</strong>{' '}
                <code className="select-all font-mono">{lastInviteToken}</code>
              </div>
            )}
            {invites.length > 0 && (
              <ul className="border-border-light mt-3 divide-y rounded-lg border text-xs">
                {invites.map((inv) => (
                  <li key={inv.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
                    <span>
                      <strong>{inv.email}</strong> ({inv.role}) · Estado: <code>{inv.status}</code> · Expira: {formatTimestamp(inv.expires_at)}
                    </span>
                    {inv.status === 'pending' && (
                      <Button size="sm" variant="outline" disabled={busyId === `rev-${inv.id}`} onClick={() => void handleRevokeInvite(inv.id)}>
                        Revogar
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </form>

          {/* Direct User Creation */}
          <form onSubmit={(e) => void handleCreate(e)} className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm sm:p-5">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <UserPlus className="size-4 text-indigo-600" aria-hidden="true" />
              Adicionar Utilizador
            </h2>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
              <input aria-label="Nome completo" required minLength={2} placeholder="Nome completo" value={name} onChange={(e) => setName(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <input aria-label="Email do utilizador" type="email" required placeholder="email@empresa.pt" value={email} onChange={(e) => setEmail(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <input aria-label="Palavra-passe inicial" type="password" required minLength={8} placeholder="Palavra-passe (mín. 8 car.)" value={password} onChange={(e) => setPassword(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <select aria-label="Perfil" value={role} onChange={(e) => setRole(e.target.value === 'ADMIN' ? 'ADMIN' : 'USER')} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500">
                <option value="USER">Utilizador (Padrão)</option>
                <option value="ADMIN">Administrador</option>
              </select>
              <Button type="submit" disabled={busyId === 'create'} className="bg-indigo-600 text-white hover:bg-indigo-700 dark:bg-indigo-600 dark:hover:bg-indigo-500">
                {busyId === 'create' ? <Spinner className="size-4" /> : <UserPlus className="size-4" />}
                Criar Utilizador
              </Button>
            </div>
          </form>

          {/* Users Table/List */}
          <section className="border-border-light bg-surface-primary rounded-2xl border shadow-sm">
            <div className="border-border-light flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3">
              <h2 className="text-sm font-semibold">Contas registadas ({filtered.length})</h2>
              <div className="relative min-w-[220px] max-w-xs flex-1">
                <Search className="text-text-secondary pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2" aria-hidden="true" />
                <input type="search" aria-label="Pesquisar utilizadores" placeholder="Pesquisar nome ou email…" value={query} onChange={(e) => setQuery(e.target.value)} className="border-border-light bg-surface-primary-alt h-8 w-full rounded-lg border pr-7 pl-8 text-xs outline-none focus:border-indigo-500" />
                {query && (
                  <button type="button" aria-label="Limpar pesquisa" onClick={() => setQuery('')} className="text-text-secondary hover:text-text-primary absolute top-1/2 right-2 -translate-y-1/2">
                    <X className="size-3.5" />
                  </button>
                )}
              </div>
            </div>

            {loading && !data ? (
              <div className="text-text-secondary flex items-center gap-2 p-6 text-xs">
                <Spinner className="size-4" /> A carregar utilizadores…
              </div>
            ) : (
              <ul className="divide-border-light divide-y">
                {filtered.map((u) => {
                  const isAdm = u.role === 'ADMIN';
                  const isSelf = u.id === data?.current_user_id;
                  const isLastAdmin = isAdm && adminCount <= 1;
                  const initials = (u.name || u.email || 'U')
                    .split(/\s+/)
                    .slice(0, 2)
                    .map((p) => p[0]?.toUpperCase() || '')
                    .join('');
                  return (
                    <li key={u.id} data-user-email={u.email} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs">
                      <div className="flex min-w-0 items-center gap-3">
                        <div className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-bold ${isAdm ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200' : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200'}`}>
                          {initials}
                        </div>
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="truncate text-sm font-semibold">{u.name}</span>
                            <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${isAdm ? 'border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200' : 'border-border-light bg-surface-primary-alt text-text-secondary'}`}>
                              {isAdm ? 'Administrador' : 'Utilizador'}
                            </span>
                            {u.two_factor_enabled && (
                              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200">
                                MFA Ativo
                              </span>
                            )}
                            {isSelf && (
                              <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-semibold text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-200">
                                Você
                              </span>
                            )}
                          </div>
                          <div className="text-text-secondary mt-0.5 truncate">
                            {u.email} · Criado em {formatTimestamp(u.created_at)}
                          </div>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center gap-2">
                        <Button size="sm" variant="outline" disabled={isLastAdmin || busyId === `role-${u.id}`} title={isLastAdmin ? 'Deve existir pelo menos um Administrador.' : undefined} onClick={() => void handleRoleToggle(u.id, u.role, u.email)}>
                          {isAdm ? 'Passar a Utilizador' : 'Promover a Admin'}
                        </Button>
                        {!isSelf && (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={isLastAdmin}
                            onClick={() => {
                              setOffboardingUserId(offboardingUserId === u.id ? null : u.id);
                              setOffboardingState({ suspended: Boolean(u.suspended) });
                            }}
                          >
                            Offboarding
                          </Button>
                        )}
                        {!isSelf && (
                          confirmDeleteId === u.id ? (
                            <div className="flex items-center gap-1">
                              <Button size="sm" variant="destructive" disabled={isLastAdmin || busyId === `del-${u.id}`} onClick={() => void handleDelete(u.id, u.email)}>
                                Confirmar
                              </Button>
                              <Button size="sm" variant="ghost" onClick={() => setConfirmDeleteId(null)}>
                                Cancelar
                              </Button>
                            </div>
                          ) : (
                            <Button size="sm" variant="outline" disabled={isLastAdmin} aria-label={`Remover ${u.email}`} onClick={() => setConfirmDeleteId(u.id)} className="text-red-600 hover:bg-red-50 dark:text-red-300 dark:hover:bg-red-950/40">
                              <Trash2 className="size-3.5" aria-hidden="true" />
                              Remover
                            </Button>
                          )
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
            {offboardingUserId && (
              <div
                data-testid="offboarding-panel"
                className="border-border-light bg-surface-primary-alt m-4 flex flex-col gap-3 rounded-xl border p-4 text-xs"
              >
                <div className="flex items-center justify-between">
                  <strong className="text-sm">
                    Offboarding guiado — {userMap[offboardingUserId]?.email ?? offboardingUserId}
                  </strong>
                  <Button size="sm" variant="ghost" onClick={() => setOffboardingUserId(null)}>
                    Fechar
                  </Button>
                </div>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="outline" disabled={busyId === 'offb-suspend' || Boolean(offboardingState.suspended)} onClick={() => void handleOffboardSuspend(offboardingUserId)}>
                    1. {offboardingState.suspended ? 'Conta suspensa' : 'Suspender & revogar sessões'}
                  </Button>
                  <Button size="sm" variant="outline" disabled={busyId === 'offb-export'} onClick={() => void handleOffboardExport(offboardingUserId)}>
                    2. Exportar Cofre (ZIP)
                  </Button>
                  <Button size="sm" variant="destructive" disabled={busyId === 'offb-erase' || !offboardingState.suspended} onClick={() => void handleOffboardErase(offboardingUserId)}>
                    3. Apagar Cofre &amp; Índices
                  </Button>
                  {offboardingState.certificateId && (
                    <Button size="sm" onClick={() => void handleDownloadCert(offboardingState.certificateId!)}>
                      4. Baixar Certificado (.PDF)
                    </Button>
                  )}
                </div>
              </div>
            )}
          </section>
        </>
      )}

      {tab === 'groups' && (
        <section className="flex flex-col gap-4" data-testid="users-tab-groups">
          <form onSubmit={(e) => void handleCreateGroup(e)} className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm">
            <h2 className="text-sm font-semibold">Criar Grupo / Departamento (ACL pré-RAG)</h2>
            <p className="text-text-secondary mt-1 text-xs">
              Documentos corporativos associados a um grupo ficam invisíveis (biblioteca, URL direto e RAG) para utilizadores fora desse grupo.
            </p>
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
              <input aria-label="Nome do grupo" required minLength={2} placeholder="Ex.: Financeiro, Jurídico" value={grpName} onChange={(e) => setGrpName(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <input aria-label="Descrição do grupo" placeholder="Descrição opcional" value={grpDesc} onChange={(e) => setGrpDesc(e.target.value)} className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500" />
              <Button type="submit" disabled={busyId === 'group'}>Criar Grupo</Button>
            </div>
          </form>
          {groups.length === 0 ? (
            <p className="text-text-secondary text-xs">Ainda não existem grupos criados. Crie o primeiro acima (ex.: Financeiro ou Jurídico).</p>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {groups.map((g) => (
                <div key={g.id} className="border-border-light bg-surface-primary flex flex-col gap-2 rounded-2xl border p-4 text-xs shadow-sm">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-sm font-semibold">{g.name}</div>
                      {g.description && <p className="text-text-secondary text-[11px]">{g.description}</p>}
                      <p className="text-text-secondary mt-1 text-[11px]">{g.member_count} membro(s) · {g.document_count} documento(s)</p>
                    </div>
                    <Button size="sm" variant="outline" disabled={busyId === `gdel-${g.id}` || g.document_count > 0} onClick={() => void handleDeleteGroup(g.id)}>
                      Remover
                    </Button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {g.member_user_ids.map((uid) => (
                      <span key={uid} className="border-border-light bg-surface-primary-alt inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px]">
                        {userMap[uid]?.email ?? uid.slice(-6)}
                        <button type="button" aria-label={`Remover membro ${uid}`} onClick={() => void handleRemoveMember(g.id, uid)} className="hover:text-red-600">
                          <X className="size-3" />
                        </button>
                      </span>
                    ))}
                  </div>
                  <div className="flex gap-2">
                    <select aria-label={`Adicionar membro a ${g.name}`} value={selectedMemberByGroup[g.id] ?? ''} onChange={(e) => setSelectedMemberByGroup((p) => ({ ...p, [g.id]: e.target.value }))} className="border-border-light bg-surface-primary-alt flex-1 rounded-lg border px-2 py-1 text-xs">
                      <option value="">Selecionar utilizador…</option>
                      {users.filter((u) => !g.member_user_ids.includes(u.id)).map((u) => (
                        <option key={u.id} value={u.id}>{u.email}</option>
                      ))}
                    </select>
                    <Button size="sm" variant="outline" disabled={!selectedMemberByGroup[g.id] || busyId === `gadd-${g.id}`} onClick={() => void handleAddMember(g.id)}>
                      Adicionar
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      )}

      {tab === 'mfa' && (
        <section className="flex flex-col gap-4" data-testid="users-tab-mfa">
          <div className="border-border-light bg-surface-primary rounded-2xl border p-4 text-xs shadow-sm">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <ShieldCheck className="size-4 text-emerald-600" aria-hidden="true" />
              Política MFA / TOTP
            </h2>
            <p className="text-text-secondary mt-1">
              <strong>Administradores:</strong> MFA/TOTP <strong>obrigatório (forçado)</strong> e não pode ser desativado.
            </p>
            <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-200 bg-indigo-50/50 p-3 dark:border-indigo-900 dark:bg-indigo-950/25">
              <span>
                <strong>Utilizadores padrão:</strong>{' '}
                {mfaStatus?.users_mfa_required ? 'MFA obrigatório' : 'MFA opcional (recomendado)'}
              </span>
              <Button size="sm" variant="outline" disabled={busyId === 'mfa-policy'} onClick={() => void handleToggleUsersMfa()}>
                {mfaStatus?.users_mfa_required ? 'Tornar opcional para utilizadores' : 'Exigir MFA para todos os utilizadores'}
              </Button>
            </div>
          </div>

          <div className="border-border-light bg-surface-primary flex flex-col gap-3 rounded-2xl border p-4 text-xs shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="flex items-center gap-2 text-sm font-semibold">
                  <KeyRound className="size-4 text-indigo-600" aria-hidden="true" />
                  O meu MFA/TOTP e códigos de recuperação
                </h3>
                <p className="text-text-secondary text-[11px]">
                  Estado atual: <strong>{mfaStatus?.enabled ? 'Ativo' : 'Por configurar'}</strong>
                </p>
              </div>
              <div className="flex gap-2">
                {!mfaStatus?.enabled && (
                  <Button size="sm" disabled={busyId === 'mfa-enroll'} onClick={() => void handleStartMfa()}>
                    Configurar TOTP
                  </Button>
                )}
                <Button size="sm" variant="outline" disabled={busyId === 'regen'} onClick={() => void handleRegenerateRecovery()}>
                  Regenerar códigos de recuperação
                </Button>
              </div>
            </div>

            {enrollData && (
              <form onSubmit={(e) => void handleVerifyMfa(e)} className="border-border-light bg-surface-primary-alt flex flex-col gap-2 rounded-xl border p-3">
                <p>Adicione este segredo Base32 à sua app autenticadora (FreeOTP, Aegis, Bitwarden):</p>
                <code className="select-all font-mono text-xs font-semibold">{enrollData.secret}</code>
                <div className="flex gap-2">
                  <input aria-label="Código TOTP de 6 dígitos" required pattern="[0-9]{6}" maxLength={6} placeholder="000000" value={totpInput} onChange={(e) => setTotpInput(e.target.value)} className="border-border-light bg-surface-primary w-32 rounded-lg border px-3 py-1.5 font-mono text-xs" />
                  <Button size="sm" type="submit" disabled={busyId === 'mfa-verify'}>Ativar MFA</Button>
                </div>
              </form>
            )}

            {recoveryCodes && (
              <div className="rounded-xl border border-amber-300 bg-amber-50/80 p-3 text-amber-950 dark:border-amber-800 dark:bg-amber-950/35 dark:text-amber-100">
                <p className="font-semibold">Códigos de recuperação autónomos (uso único — exibidos uma só vez):</p>
                <div className="mt-2 grid grid-cols-2 gap-1 font-mono text-xs sm:grid-cols-4">
                  {recoveryCodes.map((c) => (
                    <span key={c} className="select-all rounded bg-white/70 px-2 py-1 dark:bg-slate-900/60">{c}</span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </section>
      )}

      {tab === 'usage' && (
        <section className="flex flex-col gap-3" data-testid="users-tab-usage">
          <div className="border-emerald-200 bg-emerald-50/70 text-emerald-950 dark:border-emerald-900 dark:bg-emerald-950/30 dark:text-emerald-100 rounded-2xl border p-3 text-xs">
            <strong>Privacidade garantida:</strong>{' '}
            {usage?.privacy_guarantee ??
              'Relatório estritamente agregado por grupo e período. Sem perguntas individuais, nomes de ficheiros nem vigilância de colaboradores.'}
          </div>
          <div className="flex items-center gap-2">
            {([7, 30, 90] as const).map((d) => (
              <Button key={d} size="sm" variant={usageDays === d ? 'default' : 'outline'} onClick={() => setUsageDays(d)}>
                Últimos {d} dias
              </Button>
            ))}
          </div>
          <div className="border-border-light bg-surface-primary overflow-x-auto rounded-2xl border shadow-sm">
            <table className="w-full text-left text-xs">
              <thead className="border-border-light bg-surface-primary-alt border-b">
                <tr>
                  <th className="px-4 py-2.5">Grupo</th>
                  <th className="px-3 py-2.5 text-right">Membros</th>
                  <th className="px-3 py-2.5 text-right">Uploads</th>
                  <th className="px-3 py-2.5 text-right">Consultas RAG</th>
                  <th className="px-3 py-2.5 text-right">Validações</th>
                  <th className="px-3 py-2.5 text-right">Minutas</th>
                  <th className="px-3 py-2.5 text-right">Total</th>
                </tr>
              </thead>
              <tbody className="divide-border-light divide-y">
                {(usage?.groups ?? []).map((row) => (
                  <tr key={row.group_id}>
                    <td className="px-4 py-2.5 font-medium">{row.group_name}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{row.member_count}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{row.documents_uploaded}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{row.rag_queries}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{row.validations}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums">{row.drafts_generated}</td>
                    <td className="px-3 py-2.5 text-right font-semibold tabular-nums">{row.total_actions}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
