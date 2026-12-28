import { Link, useLocation } from 'react-router-dom';
import { FolderOpen } from 'lucide-react';
import { Button, TooltipAnchor } from '@librechat/client';
import { libraryCopy } from './presentation';

/**
 * Destino do router do LibreChat, não um iframe nem uma ligação a outro serviço.
 * O mesmo componente serve o rail recolhido e as linhas do painel/drawer: mantém
 * o foco, o tema e a identificação da página atual iguais nos três contextos.
 */
export default function CompanyDocumentsEntry({
  layout = 'row',
  onNavigate,
}: {
  layout?: 'row' | 'icon';
  onNavigate?: () => void;
}) {
  const { pathname } = useLocation();
  const selected = pathname === '/company-documents';
  const row = layout === 'row';
  const label = libraryCopy.title;
  const tileClasses = selected
    ? 'bg-gradient-to-br from-blue-600 to-indigo-600 text-white shadow-sm ring-1 ring-blue-700/30'
    : 'bg-blue-600/12 text-blue-700 ring-1 ring-blue-600/15 hover:bg-blue-600/20 dark:bg-blue-500/15 dark:text-blue-300 dark:ring-blue-400/20';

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
        to="/company-documents"
        aria-label={row ? undefined : label}
        aria-current={selected ? 'page' : undefined}
        data-testid={`nav-company-documents-${layout}`}
        onClick={(event) => {
          // Só a navegação na aba atual fecha o drawer. Preservar as convenções
          // nativas do Link para cliques com modificadores e navegação por teclado.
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
          <FolderOpen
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
  // aria-current identifica um destino; aria-pressed seria inválido num Link.
  // O contêiner realça a página com a mesma superfície sem restilizar o Button.
  return (
    <div className={row && selected ? 'bg-surface-nav-selected rounded-lg' : 'rounded-xl'}>
      {row ? button : <TooltipAnchor side="right" description={label} render={button} />}
    </div>
  );
}
