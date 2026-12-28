import { memo, useCallback, Suspense } from 'react';
import {
  Bookmark,
  MessageSquarePlus,
  MessagesSquare,
  PanelLeftClose,
  PanelLeftOpen,
  Sparkles,
} from 'lucide-react';
import { useLocation } from 'react-router-dom';
import { EModelEndpoint } from 'librechat-data-provider';
import { Skeleton, TooltipAnchor } from '@librechat/client';
import type { LucideIcon } from 'lucide-react';
import type { NavLink } from '~/common';
import { useGetEndpointsQuery } from '~/data-provider';
import { useShortcutAriaKey, useShortcutHint } from '~/hooks/useKeyboardShortcuts';
import { useActivePanel, resolveActivePanel, DEFAULT_PANEL } from '~/Providers';
import AgentMarketplaceButton from '~/components/Nav/AgentMarketplaceButton';
import { CLOSE_SIDEBAR_ID } from '~/components/Chat/Menus/OpenSidebar';
import CompanyDocumentsEntry from '~/components/CompanyDocuments/Entry';
import ControlCenterEntry from '~/components/ControlCenter/Entry';
import CourseEntry from '~/components/Course/Entry';
import HomeEntry from './HomeEntry';
import useDirection, { inlineSide } from '~/hooks/Nav/useDirection';
import useNewChat from '~/hooks/Conversations/useNewChat';
import { lazyWithRecovery } from '~/lib/assets/lazy';
import { useLocalize } from '~/hooks';

const AccountSettings = lazyWithRecovery(() => import('~/components/Nav/AccountSettings'));

interface RailPanelStyle {
  icon: LucideIcon;
  idle: string;
  active: string;
}

const RAIL_PANEL_STYLES: Record<string, RailPanelStyle> = {
  conversations: {
    icon: MessagesSquare,
    idle: 'bg-sky-600/12 text-sky-700 ring-1 ring-sky-600/15 hover:bg-sky-600/20 dark:bg-sky-500/15 dark:text-sky-300 dark:ring-sky-400/20',
    active: 'bg-gradient-to-br from-sky-500 to-blue-600 text-white shadow-sm ring-1 ring-blue-700/25',
  },
  prompts: {
    icon: Sparkles,
    idle: 'bg-violet-600/12 text-violet-700 ring-1 ring-violet-600/15 hover:bg-violet-600/20 dark:bg-violet-500/15 dark:text-violet-300 dark:ring-violet-400/20',
    active: 'bg-gradient-to-br from-violet-600 to-purple-600 text-white shadow-sm ring-1 ring-violet-700/25',
  },
  bookmarks: {
    icon: Bookmark,
    idle: 'bg-rose-500/12 text-rose-700 ring-1 ring-rose-500/15 hover:bg-rose-500/20 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-400/20',
    active: 'bg-gradient-to-br from-rose-500 to-pink-600 text-white shadow-sm ring-1 ring-rose-700/25',
  },
};

const DEFAULT_RAIL_STYLE: Omit<RailPanelStyle, 'icon'> = {
  idle: 'bg-slate-500/10 text-slate-700 ring-1 ring-slate-500/15 hover:bg-slate-500/18 dark:text-slate-300 dark:ring-white/10',
  active: 'bg-gradient-to-br from-[#0B1736] to-[#1D3B73] text-amber-300 shadow-sm ring-1 ring-[#0B1736]/30',
};

const NewChatButton = memo(function NewChatButton({
  setActive,
  switchToHistory,
}: {
  setActive: (id: string) => void;
  switchToHistory: boolean;
}) {
  const localize = useLocalize();
  const tooltipSide = inlineSide(useDirection(), 'end');
  const tooltipDescription = useShortcutHint('newChat', localize('com_ui_new_chat'));
  const ariaKey = useShortcutAriaKey('newChat');

  const handlePanelSwitch = useCallback(() => {
    if (switchToHistory) {
      setActive(DEFAULT_PANEL);
    }
  }, [switchToHistory, setActive]);

  const { handleNewChatClick } = useNewChat({ onNewChat: handlePanelSwitch });

  return (
    <TooltipAnchor
      side={tooltipSide}
      description={tooltipDescription}
      render={
        <a
          href="/c/new"
          data-testid="new-chat-button"
          aria-label={localize('com_ui_new_chat')}
          aria-keyshortcuts={ariaKey}
          className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-[#0F766E] via-teal-600 to-emerald-600 text-white shadow-sm ring-1 ring-teal-900/15 transition-all duration-150 hover:scale-[1.04] hover:brightness-110 active:scale-[0.97]"
          onClick={handleNewChatClick}
        >
          <MessageSquarePlus className="h-[18px] w-[18px]" strokeWidth={2.2} aria-hidden="true" />
        </a>
      }
    />
  );
});

const NavIconButton = memo(function NavIconButton({
  link,
  isActive,
  expanded,
  setActive,
  onExpand,
  onCollapse,
  onNavigate,
  onLeaveInsights,
}: {
  link: NavLink;
  isActive: boolean;
  expanded: boolean;
  setActive: (id: string) => void;
  onExpand?: () => void;
  onCollapse?: () => void;
  onNavigate?: () => void;
  onLeaveInsights?: () => void;
}) {
  const localize = useLocalize();
  const tooltipSide = inlineSide(useDirection(), 'end');

  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLButtonElement>) => {
      if (link.onClick) {
        link.onClick(e);
        onNavigate?.();
        return;
      }
      if (isActive && expanded) {
        onCollapse?.();
        return;
      }
      if (!isActive) {
        setActive(link.id);
      }
      if (!expanded) {
        onExpand?.();
      } else {
        onLeaveInsights?.();
      }
    },
    [link, isActive, setActive, expanded, onExpand, onCollapse, onNavigate, onLeaveInsights],
  );

  const mappedStyle = RAIL_PANEL_STYLES[link.id];
  const Icon = mappedStyle?.icon ?? link.icon;
  const tileStyle = isActive
    ? (mappedStyle?.active ?? DEFAULT_RAIL_STYLE.active)
    : (mappedStyle?.idle ?? DEFAULT_RAIL_STYLE.idle);

  return (
    <TooltipAnchor
      description={localize(link.title)}
      side={tooltipSide}
      render={
        <button
          type="button"
          aria-label={localize(link.title)}
          aria-pressed={isActive}
          disabled={link.disabled}
          data-testid={`nav-panel-${link.id}`}
          className={[
            'flex h-9 w-9 items-center justify-center rounded-xl transition-all duration-150 hover:scale-[1.04] active:scale-[0.97] disabled:pointer-events-none disabled:opacity-40',
            tileStyle,
          ].join(' ')}
          onClick={handleClick}
        >
          <Icon className="h-[18px] w-[18px]" strokeWidth={2.1} aria-hidden="true" />
        </button>
      }
    />
  );
});

function ExpandedPanel({
  links,
  expanded = true,
  onCollapse,
  onExpand,
  onNavigate,
  onLeaveInsights,
  switchToHistory,
}: {
  links: NavLink[];
  expanded?: boolean;
  onCollapse?: () => void;
  onExpand?: () => void;
  onNavigate?: () => void;
  onLeaveInsights?: () => void;
  switchToHistory: boolean;
}) {
  const localize = useLocalize();
  const tooltipSide = inlineSide(useDirection(), 'end');
  const location = useLocation();
  const { active, setActive } = useActivePanel();
  const { data: endpointsConfig } = useGetEndpointsQuery();
  const agentsEndpointEnabled = Boolean(endpointsConfig?.[EModelEndpoint.agents]);
  const effectiveActive = resolveActivePanel(active, links);
  const isInsightsRoute = location.pathname.startsWith('/insights');

  const toggleLabel = expanded ? 'com_nav_close_sidebar' : 'com_nav_open_sidebar';
  const toggleClick = expanded ? onCollapse : onExpand;
  const toggleSidebarHint = useShortcutHint('toggleSidebar', localize(toggleLabel));
  const toggleSidebarAriaKey = useShortcutAriaKey('toggleSidebar');
  const ToggleIcon = expanded ? PanelLeftClose : PanelLeftOpen;

  return (
    <div className="border-border-light bg-surface-sidebar flex h-full shrink-0 flex-col gap-2 border-e px-2 py-2.5">
      <TooltipAnchor
        side={tooltipSide}
        description={toggleSidebarHint}
        render={
          <button
            type="button"
            id={expanded ? CLOSE_SIDEBAR_ID : undefined}
            data-testid={expanded ? 'close-sidebar-button' : 'open-sidebar-button'}
            aria-label={localize(toggleLabel)}
            aria-expanded={expanded}
            aria-keyshortcuts={toggleSidebarAriaKey}
            className="flex h-9 w-9 items-center justify-center rounded-xl bg-white/85 text-[#0B1736] shadow-2xs ring-1 ring-black/8 transition-all duration-150 hover:scale-[1.04] hover:bg-white hover:shadow-xs active:scale-[0.97] dark:bg-white/10 dark:text-slate-100 dark:ring-white/10 dark:hover:bg-white/15"
            onClick={() => toggleClick?.()}
          >
            <ToggleIcon
              aria-hidden="true"
              className="h-[18px] w-[18px] rtl:-scale-x-100"
              strokeWidth={2}
            />
          </button>
        }
      />
      <NewChatButton setActive={setActive} switchToHistory={switchToHistory} />
      {agentsEndpointEnabled && <AgentMarketplaceButton />}
      <HomeEntry layout="icon" onNavigate={onNavigate} />
      <CompanyDocumentsEntry layout="icon" onNavigate={onNavigate} />
      <ControlCenterEntry layout="icon" onNavigate={onNavigate} />
      <CourseEntry layout="icon" onNavigate={onNavigate} />
      <div className="border-border-light mx-1.5 my-0.5 border-b" />
      <div className="flex flex-col gap-1.5 overflow-y-auto p-0.5">
        {links.map((link) => (
          <NavIconButton
            key={link.id}
            link={link}
            isActive={
              link.id === 'insights'
                ? isInsightsRoute
                : !isInsightsRoute && link.id === effectiveActive
            }
            expanded={expanded ?? true}
            setActive={setActive}
            onExpand={onExpand}
            onCollapse={onCollapse}
            onNavigate={onNavigate}
            onLeaveInsights={isInsightsRoute ? onLeaveInsights : undefined}
          />
        ))}
      </div>

      <div className="mt-auto">
        <Suspense fallback={<Skeleton className="h-9 w-9 rounded-xl" />}>
          <AccountSettings collapsed />
        </Suspense>
      </div>
    </div>
  );
}

export default memo(ExpandedPanel);
