import { Link, useLocation } from 'react-router-dom';
import { GraduationCap } from 'lucide-react';
import { Button, TooltipAnchor } from '@librechat/client';
import { useAuthContext } from '~/hooks';

/**
 * Entrada do menu lateral para o Curso Prático AegisBox (guias leves em Markdown).
 */
export default function CourseEntry({
  layout = 'row',
  onNavigate,
}: {
  layout?: 'row' | 'icon';
  onNavigate?: () => void;
}) {
  const { isAuthenticated } = useAuthContext();
  const { pathname } = useLocation();

  if (!isAuthenticated) {
    return null;
  }

  const selected = pathname === '/curso';
  const row = layout === 'row';
  const label = 'Curso';
  const tileClasses = selected
    ? 'bg-gradient-to-br from-amber-500 to-orange-500 text-white shadow-sm ring-1 ring-amber-600/30'
    : 'bg-amber-500/15 text-amber-700 ring-1 ring-amber-600/20 hover:bg-amber-500/25 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-400/20';

  const button = (
    <Button
      asChild
      variant="nav"
      size={row ? 'row' : 'icon'}
      className={
        row
          ? 'w-full shrink-0 justify-start'
          : 'h-9 w-9 shrink-0 rounded-xl p-0 hover:bg-transparent'
      }
    >
      <Link
        to="/curso"
        aria-label={row ? undefined : label}
        aria-current={selected ? 'page' : undefined}
        data-testid={`nav-course-${layout}`}
        onClick={(event) => {
          if (
            event.button !== 0 ||
            event.ctrlKey ||
            event.metaKey ||
            event.shiftKey ||
            event.altKey
          ) {
            return;
          }
          onNavigate?.();
        }}
      >
        <span
          className={[
            'flex shrink-0 items-center justify-center transition-all duration-150',
            row ? 'h-7 w-7 rounded-lg' : 'h-9 w-9 rounded-xl hover:scale-[1.04] active:scale-[0.97]',
            tileClasses,
          ].join(' ')}
        >
          <GraduationCap
            aria-hidden="true"
            className={row ? 'h-4 w-4 shrink-0' : 'h-[18px] w-[18px] shrink-0'}
            strokeWidth={2.1}
          />
        </span>
        {row && (
          <span className="text-text-primary min-w-0 truncate text-sm font-medium">{label}</span>
        )}
      </Link>
    </Button>
  );

  return (
    <div className={row && selected ? 'bg-surface-nav-selected rounded-lg' : 'rounded-xl'}>
      {row ? button : <TooltipAnchor side="right" description={label} render={button} />}
    </div>
  );
}
