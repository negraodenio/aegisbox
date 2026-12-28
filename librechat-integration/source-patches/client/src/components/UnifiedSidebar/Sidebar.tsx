import { memo } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight } from 'lucide-react';
import type { NavLink } from '~/common';
import { isRtlElement } from '~/hooks/Nav/useDirection';
import SidePanelNav from '~/components/SidePanel/Nav';
import CompanyDocumentsEntry from '~/components/CompanyDocuments/Entry';
import ControlCenterEntry from '~/components/ControlCenter/Entry';
import CourseEntry from '~/components/Course/Entry';
import useNewChat from '~/hooks/Conversations/useNewChat';
import ExpandedPanel from './ExpandedPanel';
import HomeEntry from './HomeEntry';
import { cn } from '~/utils';

function Sidebar({
  links,
  expanded,
  width,
  minWidth,
  maxWidth,
  onCollapse,
  onExpand,
  onLeaveInsights,
  switchToHistory,
  onResizeStart,
  onResizeKeyboard,
}: {
  links: NavLink[];
  expanded: boolean;
  width: number;
  minWidth: number;
  maxWidth: number;
  onCollapse: () => void;
  onExpand: () => void;
  onLeaveInsights: () => void;
  switchToHistory: boolean;
  onResizeStart: (e: React.MouseEvent<HTMLElement>) => void;
  onResizeKeyboard: (direction: 'shrink' | 'grow') => void;
}) {
  const { handleNewChatClick } = useNewChat();

  return (
    <>
      <div className="flex h-full w-full overflow-hidden">
        <ExpandedPanel
          links={links}
          expanded={expanded}
          onCollapse={onCollapse}
          onExpand={onExpand}
          onLeaveInsights={onLeaveInsights}
          switchToHistory={switchToHistory}
        />
        <nav
          className={cn(
            /** The resize separator at the inline end is transparent until hovered, so
             *  the edge is drawn here. The panel and the content beside it now sit
             *  on the same surface, so the fill no longer separates them on its
             *  own and the boundary has to be a line in every theme. */
            'border-border-light bg-surface-sidebar flex min-h-0 flex-1 flex-col overflow-hidden border-e',
            expanded ? 'opacity-100' : 'pointer-events-none opacity-0',
          )}
          style={{ transition: expanded ? 'opacity 200ms ease 80ms' : 'opacity 150ms ease' }}
          aria-hidden={!expanded}
          inert={!expanded ? '' : undefined}
        >
          <div className="shrink-0 px-3 pt-2.5">
            <div className="mb-2.5 flex items-center gap-2.5 rounded-xl border border-[#1E3A6E]/60 bg-gradient-to-br from-[#0B1736] via-[#12254E] to-[#0E313D] px-2.5 py-2.5 text-white shadow-sm">
              <a
                href="/c/new"
                onClick={handleNewChatClick}
                title="Voltar ao Início (Home)"
                aria-label="AegisBox Europe — Voltar ao Início"
                className="flex min-w-0 flex-1 items-center gap-2.5 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-amber-300/70"
              >
                <img
                  src="/assets/aegisbox/aegisbox-emblem.png"
                  alt="AegisBox Europe"
                  className="h-9 w-9 shrink-0 rounded-xl object-cover ring-1 ring-amber-300/40"
                />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-xs font-semibold tracking-tight text-white">
                    AegisBox Europe
                  </div>
                  <div className="truncate text-[11px] font-medium text-amber-300/90">
                    Soberania UE · On-Premise
                  </div>
                </div>
              </a>
              <Link
                to="/lp"
                title="Ver página de apresentação"
                aria-label="Ver página de apresentação AegisBox"
                className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg border border-white/20 bg-white/10 text-slate-100 transition-colors hover:bg-white/20 hover:text-white"
              >
                <ArrowUpRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
            <div className="space-y-1">
              <HomeEntry />
              <CompanyDocumentsEntry />
              <ControlCenterEntry />
              <CourseEntry />
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden">
            <SidePanelNav links={links} />
          </div>
        </nav>
      </div>
      <div
        role="separator"
        aria-orientation="vertical"
        aria-label="Resize sidebar"
        aria-valuenow={Math.round(width)}
        aria-valuemin={Math.round(minWidth)}
        aria-valuemax={Math.round(maxWidth)}
        tabIndex={expanded ? 0 : -1}
        className={cn(
          'hover:bg-border-medium active:bg-border-heavy absolute inset-e-0 top-0 z-10 h-full w-1 cursor-col-resize transition-colors',
          expanded ? 'opacity-100' : 'pointer-events-none opacity-0',
        )}
        style={{ transition: expanded ? 'opacity 200ms ease 80ms' : 'opacity 150ms ease' }}
        onMouseDown={onResizeStart}
        onKeyDown={(e) => {
          if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') {
            return;
          }
          /** The handle sits on the inline-end edge, so the arrow pointing away from the
           *  sidebar grows it: right in LTR, left in RTL. */
          const towardEnd = (e.key === 'ArrowRight') !== isRtlElement(e.currentTarget);
          onResizeKeyboard(towardEnd ? 'grow' : 'shrink');
        }}
      />
    </>
  );
}

export default memo(Sidebar);
