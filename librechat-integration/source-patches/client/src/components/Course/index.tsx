import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  Clock3,
  Copy,
  FolderOpen,
  GraduationCap,
  MessageSquare,
} from 'lucide-react';
import { Button, Spinner } from '@librechat/client';
import { cn } from '~/utils';
import { COURSE_LESSONS, COURSE_STORAGE_KEY, type CourseLesson } from './lessons';

const LEVEL_BADGE_CLASSES: Record<CourseLesson['level'], string> = {
  Essencial: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300',
  Produtividade: 'border-blue-500/30 bg-blue-500/10 text-blue-700 dark:text-blue-300',
  Avançado: 'border-violet-500/30 bg-violet-500/10 text-violet-700 dark:text-violet-300',
  Governança: 'border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300',
};

function loadCompletedLessons(): string[] {
  try {
    const raw = window.localStorage.getItem(COURSE_STORAGE_KEY);
    if (!raw) {
      return [];
    }
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((id): id is string => typeof id === 'string') : [];
  } catch {
    return [];
  }
}

function saveCompletedLessons(ids: string[]): void {
  try {
    window.localStorage.setItem(COURSE_STORAGE_KEY, JSON.stringify(ids));
  } catch {
    // Ignorar erros de quota/storage privado.
  }
}

function extractText(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') {
    return String(node);
  }
  if (Array.isArray(node)) {
    return node.map(extractText).join('');
  }
  if (node && typeof node === 'object' && 'props' in node) {
    return extractText((node as { props?: { children?: ReactNode } }).props?.children);
  }
  return '';
}

function CopyablePromptBlock({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const text = extractText(children).replace(/\n$/, '');

  const handleCopy = async () => {
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
      }
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="border-border-light bg-surface-secondary my-4 overflow-hidden rounded-xl border shadow-xs">
      <div className="flex items-center justify-between border-b border-slate-800 bg-[#0F1E40] px-3.5 py-2">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-amber-300">
          Modelo pronto a usar
        </span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1.5 rounded-md border border-white/20 bg-white/10 px-2.5 py-1 text-xs font-medium text-white transition-colors hover:bg-white/20"
        >
          {copied ? (
            <>
              <Check className="size-3.5 text-emerald-600 dark:text-emerald-400" />
              Copiado
            </>
          ) : (
            <>
              <Copy className="size-3.5" />
              Copiar
            </>
          )}
        </button>
      </div>
      <pre className="text-text-primary overflow-x-auto p-4 font-sans text-sm leading-relaxed whitespace-pre-wrap">
        {text}
      </pre>
    </div>
  );
}

const LEVEL_FILTERS: Array<'Todos' | CourseLesson['level']> = [
  'Todos',
  'Essencial',
  'Produtividade',
  'Avançado',
  'Governança',
];

export default function CoursePage() {
  const [activeIndex, setActiveIndex] = useState(0);
  const [levelFilter, setLevelFilter] = useState<'Todos' | CourseLesson['level']>('Todos');
  const [completedIds, setCompletedIds] = useState<string[]>(() => loadCompletedLessons());
  const [markdownById, setMarkdownById] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const viewportRef = useRef<HTMLElement>(null);

  const lesson = COURSE_LESSONS[activeIndex] ?? COURSE_LESSONS[0];
  const cachedMarkdown = markdownById[lesson.id];

  useEffect(() => {
    if (typeof viewportRef.current?.scrollTo === 'function') {
      viewportRef.current.scrollTo({ top: 0, behavior: 'smooth' });
    }
  }, [activeIndex]);

  const fetchLesson = useCallback(async (target: CourseLesson, signal?: AbortSignal) => {
    setLoading(true);
    setError('');
    try {
      const response = await fetch(target.file, { signal, cache: 'no-cache' });
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const text = await response.text();
      if (!signal?.aborted) {
        setMarkdownById((prev) => ({ ...prev, [target.id]: text }));
      }
    } catch (err) {
      if ((err as { name?: string })?.name === 'AbortError') {
        return;
      }
      setError('Não foi possível carregar este módulo em Markdown.');
    } finally {
      if (!signal?.aborted) {
        setLoading(false);
      }
    }
  }, []);

  useEffect(() => {
    if (cachedMarkdown !== undefined) {
      setError('');
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    void fetchLesson(lesson, controller.signal);
    return () => controller.abort();
  }, [cachedMarkdown, fetchLesson, lesson]);

  const completedSet = useMemo(() => new Set(completedIds), [completedIds]);
  const completedCount = COURSE_LESSONS.filter((item) => completedSet.has(item.id)).length;
  const progressPercent = Math.round((completedCount / COURSE_LESSONS.length) * 100);
  const isLessonDone = completedSet.has(lesson.id);

  const toggleLessonDone = (id: string) => {
    setCompletedIds((prev) => {
      const next = prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id];
      saveCompletedLessons(next);
      return next;
    });
  };

  const visibleLessons = useMemo(
    () =>
      COURSE_LESSONS.map((item, idx) => ({ item, idx })).filter(
        ({ item }) => levelFilter === 'Todos' || item.level === levelFilter,
      ),
    [levelFilter],
  );

  return (
    <main ref={viewportRef} className="bg-surface-canvas text-text-primary h-full w-full overflow-y-auto">
      <div className="mx-auto flex w-full max-w-[1440px] flex-col gap-5 px-4 py-5 md:px-7">
        <header className="relative overflow-hidden rounded-2xl border border-slate-800/80 border-t-2 border-t-amber-400/75 bg-gradient-to-r from-[#0B1736] via-[#11244A] to-[#0D2F3A] px-5 py-4 text-slate-100 shadow-md">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 w-1/2 bg-cover bg-center opacity-30"
            style={{ backgroundImage: "url('/assets/aegisbox/aegisbox-hero-vault.png')" }}
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 bg-gradient-to-r from-[#0B1736] via-[#11244A]/85 to-transparent"
          />
          <div className="relative z-10 flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-3.5">
              <img
                src="/assets/aegisbox/aegisbox-emblem.png"
                alt="AegisBox Europe"
                className="h-10 w-10 shrink-0 rounded-xl object-cover shadow-md ring-1 ring-amber-300/40"
              />
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-[0.18em] text-amber-300">
                  AEGISBOX EUROPE · CURSO PRÁTICO
                </div>
                <h1 className="mt-0.5 text-lg font-semibold tracking-tight text-white sm:text-xl">
                  Academia AegisBox — Guia de Utilização
                </h1>
                <p className="text-xs text-slate-300">
                  {COURSE_LESSONS.length} módulos práticos (~48 min) · Produtividade, Raio-X, .DOCX, RAG Soberano e Conformidade PT/UE.
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <div className="rounded-xl border border-amber-300/25 bg-white/10 px-3 py-1.5 backdrop-blur-sm">
                <div className="flex items-center gap-2 text-xs font-medium text-white">
                  <GraduationCap className="size-4 text-amber-300" aria-hidden="true" />
                  <span>
                    Progresso: {completedCount}/{COURSE_LESSONS.length} ({progressPercent}%)
                  </span>
                </div>
                <div className="mt-1.5 h-1.5 w-36 overflow-hidden rounded-full bg-white/15">
                  <div
                    className="h-full rounded-full bg-emerald-400 transition-all duration-300"
                    style={{ width: `${progressPercent}%` }}
                  />
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <Button
                  asChild
                  variant="outline"
                  size="sm"
                  className="border-white/20 bg-white/10 text-white hover:bg-white/20 hover:text-white"
                >
                  <Link to="/company-documents">
                    <FolderOpen className="size-4" />
                    Documentos
                  </Link>
                </Button>
                <Button
                  asChild
                  variant="outline"
                  size="sm"
                  className="border-white/20 bg-white/10 text-white hover:bg-white/20 hover:text-white"
                >
                  <Link to="/c/new">
                    <MessageSquare className="size-4" />
                    Abrir Chat
                  </Link>
                </Button>
              </div>
            </div>
          </div>
        </header>

        <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
          <nav
            aria-label="Módulos do curso"
            className="border-border-light bg-surface-primary flex w-full shrink-0 flex-col gap-2 rounded-2xl border p-3 shadow-xs lg:sticky lg:top-5 lg:w-72"
          >
            <div className="flex items-center justify-between px-2 py-1">
              <span className="text-text-secondary text-[10px] font-semibold uppercase tracking-[0.14em]">
                Plano de Estudos
              </span>
              <span className="text-text-secondary text-[11px] font-medium">
                {COURSE_LESSONS.length} módulos
              </span>
            </div>

            <div className="flex flex-wrap gap-1 px-1 pb-1" role="group" aria-label="Filtrar módulos por nível">
              {LEVEL_FILTERS.map((level) => {
                const selected = levelFilter === level;
                return (
                  <button
                    key={level}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => setLevelFilter(level)}
                    className={cn(
                      'rounded-lg border px-2 py-0.5 text-[11px] font-medium transition-colors',
                      selected
                        ? 'border-amber-500/45 bg-amber-500/15 text-amber-900 dark:text-amber-300'
                        : 'border-border-light bg-surface-secondary/60 text-text-secondary hover:bg-surface-hover',
                    )}
                  >
                    {level}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-col gap-1.5">
              {visibleLessons.map(({ item, idx }) => {
                const isActive = idx === activeIndex;
                const done = completedSet.has(item.id);
                return (
                  <button
                    key={item.id}
                    type="button"
                    aria-current={isActive ? 'step' : undefined}
                    onClick={() => setActiveIndex(idx)}
                    className={cn(
                      'flex w-full items-start gap-2.5 rounded-xl border px-3 py-2.5 text-left transition-colors',
                      isActive
                        ? 'border-amber-500/45 bg-amber-500/10 text-text-primary shadow-xs'
                        : 'border-transparent hover:bg-surface-hover text-text-primary',
                    )}
                  >
                    <span
                      className={cn(
                        'mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-lg text-xs font-semibold',
                        done
                          ? 'bg-emerald-500/15 text-emerald-700 dark:text-emerald-400'
                          : isActive
                            ? 'bg-[#0F244D] text-amber-300'
                            : 'bg-surface-tertiary text-text-secondary',
                      )}
                    >
                      {done ? <Check className="size-3.5" aria-hidden="true" /> : item.number}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-sm font-medium">{item.shortTitle}</div>
                      <div className="text-text-secondary mt-0.5 flex items-center gap-2 text-[11px]">
                        <span>{item.duration}</span>
                        <span>·</span>
                        <span>{item.level}</span>
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </nav>

          <section className="flex min-w-0 flex-1 flex-col gap-4" aria-live="polite">
            <div className="border-border-light bg-surface-primary flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-l-4 border-l-amber-500 bg-gradient-to-r from-amber-50/75 to-transparent px-5 py-3.5 shadow-xs dark:from-amber-500/10 dark:to-transparent">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="text-text-secondary font-semibold uppercase tracking-wider">
                    Módulo {lesson.number}
                  </span>
                  <span
                    className={cn(
                      'rounded-full border px-2 py-0.5 text-[11px] font-medium',
                      LEVEL_BADGE_CLASSES[lesson.level],
                    )}
                  >
                    {lesson.level}
                  </span>
                  <span className="text-text-secondary inline-flex items-center gap-1">
                    <Clock3 className="size-3.5" aria-hidden="true" />
                    {lesson.duration}
                  </span>
                  <span className="text-text-secondary">· Público: {lesson.audience}</span>
                </div>
                <p className="text-text-secondary mt-1.5 text-sm">
                  <strong className="text-text-primary font-medium">Objetivo:</strong>{' '}
                  {lesson.objective}
                </p>
              </div>
              <Button
                type="button"
                variant={isLessonDone ? 'outline' : 'default'}
                size="sm"
                onClick={() => toggleLessonDone(lesson.id)}
              >
                <CheckCircle2 className="size-4" />
                {isLessonDone ? 'Concluído' : 'Marcar concluído'}
              </Button>
            </div>

            <article className="border-border-light bg-surface-primary rounded-2xl border p-5 shadow-xs md:p-7">
              {loading && !cachedMarkdown ? (
                <div className="text-text-secondary flex items-center justify-center gap-2 py-12 text-sm">
                  <Spinner className="size-5" />
                  <span>A carregar módulo em Markdown...</span>
                </div>
              ) : error && !cachedMarkdown ? (
                <div className="flex flex-col items-start gap-3 py-6">
                  <p className="text-sm text-red-600 dark:text-red-400">{error}</p>
                  <Button type="button" size="sm" onClick={() => void fetchLesson(lesson)}>
                    Tentar novamente
                  </Button>
                </div>
              ) : (
                <div className="text-text-primary space-y-4">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      h1: ({ children }) => (
                        <h1 className="text-text-primary flex items-center gap-2.5 text-2xl font-bold tracking-tight">
                          <BookOpen className="size-5 shrink-0 text-amber-600 dark:text-amber-400" />
                          <span>{children}</span>
                        </h1>
                      ),
                      h2: ({ children }) => (
                        <h2 className="border-border-light text-text-primary mt-7 border-b pb-2 text-lg font-semibold tracking-tight">
                          {children}
                        </h2>
                      ),
                      h3: ({ children }) => (
                        <h3 className="text-text-primary mt-5 text-base font-semibold">
                          {children}
                        </h3>
                      ),
                      h4: ({ children }) => (
                        <h4 className="text-text-primary mt-4 text-sm font-semibold">{children}</h4>
                      ),
                      p: ({ children }) => (
                        <p className="text-text-primary text-sm leading-7">{children}</p>
                      ),
                      ul: ({ children }) => (
                        <ul className="text-text-primary my-2 list-disc space-y-1.5 pl-5 text-sm leading-6">
                          {children}
                        </ul>
                      ),
                      ol: ({ children }) => (
                        <ol className="text-text-primary my-2 list-decimal space-y-1.5 pl-5 text-sm leading-6">
                          {children}
                        </ol>
                      ),
                      li: ({ children }) => <li className="text-sm leading-6">{children}</li>,
                      hr: () => <hr className="border-border-light my-5" />,
                      blockquote: ({ children }) => (
                        <blockquote className="my-4 rounded-r-xl border-l-4 border-amber-500 bg-amber-50/80 px-4 py-3 text-sm dark:bg-amber-500/10">
                          {children}
                        </blockquote>
                      ),
                      table: ({ children }) => (
                        <div className="border-border-light my-4 overflow-x-auto rounded-xl border">
                          <table className="w-full border-collapse text-left text-sm">
                            {children}
                          </table>
                        </div>
                      ),
                      thead: ({ children }) => (
                        <thead className="bg-[#0B1736]/[0.06] text-text-primary text-xs font-semibold uppercase tracking-wide dark:bg-white/10">
                          {children}
                        </thead>
                      ),
                      th: ({ children }) => (
                        <th className="border-border-light border-b px-3.5 py-2.5">{children}</th>
                      ),
                      td: ({ children }) => (
                        <td className="border-border-light border-b px-3.5 py-2.5 align-top leading-6">
                          {children}
                        </td>
                      ),
                      pre: ({ children }) => <CopyablePromptBlock>{children}</CopyablePromptBlock>,
                      code: ({ children, className }) => {
                        if (className) {
                          return <code className={className}>{children}</code>;
                        }
                        return (
                          <code className="bg-surface-secondary text-text-primary rounded px-1.5 py-0.5 text-xs font-medium">
                            {children}
                          </code>
                        );
                      },
                    }}
                  >
                    {cachedMarkdown ?? ''}
                  </ReactMarkdown>
                </div>
              )}
            </article>

            <footer className="border-border-light bg-surface-primary flex flex-wrap items-center justify-between gap-3 rounded-2xl border px-5 py-3.5 shadow-xs">
              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={activeIndex === 0}
                onClick={() => setActiveIndex((idx) => Math.max(0, idx - 1))}
              >
                <ArrowLeft className="size-4" />
                Anterior
              </Button>

              <Button
                type="button"
                variant={isLessonDone ? 'outline' : 'default'}
                size="sm"
                onClick={() => toggleLessonDone(lesson.id)}
              >
                <CheckCircle2 className="size-4" />
                {isLessonDone ? 'Módulo concluído' : 'Marcar módulo como concluído'}
              </Button>

              <Button
                type="button"
                variant="outline"
                size="sm"
                disabled={activeIndex >= COURSE_LESSONS.length - 1}
                onClick={() =>
                  setActiveIndex((idx) => Math.min(COURSE_LESSONS.length - 1, idx + 1))
                }
              >
                Próximo módulo
                <ArrowRight className="size-4" />
              </Button>
            </footer>
          </section>
        </div>
      </div>
    </main>
  );
}
