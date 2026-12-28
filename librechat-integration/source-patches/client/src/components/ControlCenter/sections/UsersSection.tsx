import { useCallback, useEffect, useState } from 'react';
import {
  Search,
  Shield,
  Trash2,
  UserCheck,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { Button, Spinner } from '@librechat/client';
import {
  ControlCenterApiError,
  createManagedUser,
  deleteManagedUser,
  fetchManagedUsers,
  formatTimestamp,
  updateManagedUserRole,
} from '../api';
import type { UsersListResponse } from '../types';

export default function UsersSection() {
  const [data, setData] = useState<UsersListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string>('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');

  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'USER' | 'ADMIN'>('USER');
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setError('');
    try {
      const res = await fetchManagedUsers(signal);
      if (!signal?.aborted) setData(res);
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

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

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

  const users = data?.users ?? [];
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
            <span>Utilizadores Operacionais</span>
            <UserCheck className="size-4 text-emerald-600" aria-hidden="true" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums">{userCount}</div>
        </div>
      </div>

      {/* Governance banner */}
      <div className="border-indigo-200 bg-indigo-50/60 text-indigo-950 dark:border-indigo-900 dark:bg-indigo-950/30 dark:text-indigo-100 rounded-2xl border p-4 text-xs leading-relaxed">
        <strong>Modelo de acessos AegisBox:</strong> O 1.º utilizador criado na instalação recebe
        automaticamente perfil de <strong>Administrador</strong>. Todos os utilizadores podem executar
        ferramentas de IA, validação, criação documental e diagnósticos no seu espaço privado;{' '}
        <strong>apenas administradores</strong> carregam documentos corporativos partilhados e gerem
        contas de utilizadores.
      </div>

      {/* Create User Form */}
      <form
        onSubmit={(e) => void handleCreate(e)}
        className="border-border-light bg-surface-primary rounded-2xl border p-4 shadow-sm sm:p-5"
      >
        <h2 className="flex items-center gap-2 text-sm font-semibold">
          <UserPlus className="size-4 text-indigo-600" aria-hidden="true" />
          Adicionar Utilizador
        </h2>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <input
            aria-label="Nome completo"
            required
            minLength={2}
            placeholder="Nome completo"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500"
          />
          <input
            aria-label="Email do utilizador"
            type="email"
            required
            placeholder="email@empresa.pt"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500"
          />
          <input
            aria-label="Palavra-passe inicial"
            type="password"
            required
            minLength={8}
            placeholder="Palavra-passe (mín. 8 car.)"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500"
          />
          <select
            aria-label="Perfil"
            value={role}
            onChange={(e) => setRole(e.target.value === 'ADMIN' ? 'ADMIN' : 'USER')}
            className="border-border-light bg-surface-primary-alt rounded-lg border px-3 py-2 text-xs outline-none focus:border-indigo-500"
          >
            <option value="USER">Utilizador (Padrão)</option>
            <option value="ADMIN">Administrador</option>
          </select>
          <Button
            type="submit"
            disabled={busyId === 'create'}
            className="bg-indigo-600 text-white hover:bg-indigo-700 dark:bg-indigo-600 dark:hover:bg-indigo-500"
          >
            {busyId === 'create' ? <Spinner className="size-4" /> : <UserPlus className="size-4" />}
            Criar Utilizador
          </Button>
        </div>
      </form>

      {error && (
        <p
          role="alert"
          className="border-red-300 bg-red-50 text-red-900 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200 rounded-xl border px-4 py-2.5 text-xs"
        >
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          className="border-emerald-300 bg-emerald-50 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200 rounded-xl border px-4 py-2.5 text-xs"
        >
          {notice}
        </p>
      )}

      {/* Users Table/List */}
      <section className="border-border-light bg-surface-primary rounded-2xl border shadow-sm">
        <div className="border-border-light flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3">
          <h2 className="text-sm font-semibold">Contas registadas ({filtered.length})</h2>
          <div className="relative min-w-[220px] max-w-xs flex-1">
            <Search
              className="text-text-secondary pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2"
              aria-hidden="true"
            />
            <input
              type="search"
              aria-label="Pesquisar utilizadores"
              placeholder="Pesquisar nome ou email…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="border-border-light bg-surface-primary-alt h-8 w-full rounded-lg border pr-7 pl-8 text-xs outline-none focus:border-indigo-500"
            />
            {query && (
              <button
                type="button"
                aria-label="Limpar pesquisa"
                onClick={() => setQuery('')}
                className="text-text-secondary hover:text-text-primary absolute top-1/2 right-2 -translate-y-1/2"
              >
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
                <li
                  key={u.id}
                  data-user-email={u.email}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-xs"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    <div
                      className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                        isAdm
                          ? 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-200'
                          : 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200'
                      }`}
                    >
                      {initials}
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate text-sm font-semibold">{u.name}</span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                            isAdm
                              ? 'border-indigo-200 bg-indigo-50 text-indigo-800 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200'
                              : 'border-border-light bg-surface-primary-alt text-text-secondary'
                          }`}
                        >
                          {isAdm ? 'Administrador' : 'Utilizador'}
                        </span>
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
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={isLastAdmin || busyId === `role-${u.id}`}
                      title={
                        isLastAdmin
                          ? 'Deve existir pelo menos um Administrador.'
                          : undefined
                      }
                      onClick={() => void handleRoleToggle(u.id, u.role, u.email)}
                    >
                      {isAdm ? 'Passar a Utilizador' : 'Promover a Admin'}
                    </Button>
                    {!isSelf && (
                      confirmDeleteId === u.id ? (
                        <div className="flex items-center gap-1">
                          <Button
                            size="sm"
                            variant="destructive"
                            disabled={isLastAdmin || busyId === `del-${u.id}`}
                            onClick={() => void handleDelete(u.id, u.email)}
                          >
                            Confirmar
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => setConfirmDeleteId(null)}
                          >
                            Cancelar
                          </Button>
                        </div>
                      ) : (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={isLastAdmin}
                          aria-label={`Remover ${u.email}`}
                          onClick={() => setConfirmDeleteId(u.id)}
                          className="text-red-600 hover:bg-red-50 dark:text-red-300 dark:hover:bg-red-950/40"
                        >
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
      </section>
    </div>
  );
}
