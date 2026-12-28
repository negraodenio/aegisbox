import { Link, useLocation } from 'react-router-dom';
import { ShieldCheck } from 'lucide-react';
import { Button, TooltipAnchor } from '@librechat/client';
import { useAuthContext } from '~/hooks';

/**
 * Entrada de navegação administrativa no sidebar do LibreChat.
 * Oculta automaticamente a entrada quando o utilizador não possui perfil ADMIN
 * (o backend continua a impor autorização independente em todos os pedidos).
 */
export default function ControlCenterEntry({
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

  const selected = pathname === '/control-center';
  const row = layout === 'row';
  const label = 'Centro de Controlo';
  const tileClasses = selected
    ? 'bg-gradient-to-br from-teal-600 to-emerald-600 text-white shadow-sm ring-1 ring-teal-700/30'
    : 'bg-teal-600/12 text-teal-700 ring-1 ring-teal-600/15 hover:bg-teal-600/20 dark:bg-teal-500/15 dark:text-teal-300 dark:ring-teal-400/20';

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
        to="/control-center"
        aria-label={row ? undefined : label}
        aria-current={selected ? 'page' : undefined}
        data-testid={`nav-control-center-${layout}`}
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
          <ShieldCheck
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
