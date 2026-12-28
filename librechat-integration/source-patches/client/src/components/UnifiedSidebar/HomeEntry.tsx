import { useLocation } from 'react-router-dom';
import { Home } from 'lucide-react';
import { Button, TooltipAnchor } from '@librechat/client';
import { useAuthContext } from '~/hooks';
import useNewChat from '~/hooks/Conversations/useNewChat';

/**
 * Entrada principal (Home) da AegisBox Europe no menu lateral.
 * Reinicia para /c/new a partir de qualquer secção ou conversa anterior.
 */
export default function HomeEntry({
  layout = 'row',
  onNavigate,
}: {
  layout?: 'row' | 'icon';
  onNavigate?: () => void;
}) {
  const { isAuthenticated } = useAuthContext();
  const { pathname } = useLocation();
  const { handleNewChatClick } = useNewChat({ onNewChat: onNavigate });

  if (!isAuthenticated) {
    return null;
  }

  const selected = pathname === '/' || pathname === '/c/new';
  const row = layout === 'row';
  const label = 'Início';
  const tileClasses = selected
    ? 'bg-gradient-to-br from-[#0B1736] to-[#1E3A6E] text-amber-300 shadow-sm ring-1 ring-[#0B1736]/30'
    : 'bg-[#0B1736]/10 text-[#0B1736] ring-1 ring-[#0B1736]/15 hover:bg-[#0B1736]/18 dark:bg-blue-400/15 dark:text-blue-200 dark:ring-blue-400/20';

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
      <a
        href="/c/new"
        aria-label={row ? undefined : label}
        aria-current={selected ? 'page' : undefined}
        data-testid={`nav-home-${layout}`}
        onClick={handleNewChatClick}
      >
        <span
          className={[
            'flex shrink-0 items-center justify-center transition-all duration-150',
            row ? 'h-7 w-7 rounded-lg' : 'h-9 w-9 rounded-xl hover:scale-[1.04] active:scale-[0.97]',
            tileClasses,
          ].join(' ')}
        >
          <Home
            aria-hidden="true"
            className={row ? 'h-4 w-4 shrink-0' : 'h-[18px] w-[18px] shrink-0'}
            strokeWidth={2.1}
          />
        </span>
        {row && (
          <span className="text-text-primary min-w-0 truncate text-sm font-medium">{label}</span>
        )}
      </a>
    </Button>
  );

  return (
    <div className={row && selected ? 'bg-surface-nav-selected rounded-lg' : 'rounded-xl'}>
      {row ? button : <TooltipAnchor side="right" description={label} render={button} />}
    </div>
  );
}
