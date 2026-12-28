import { useState, memo, useRef } from 'react';
import { useSetAtom } from 'jotai';
import { useSetRecoilState } from 'recoil';
import { useNavigate } from 'react-router-dom';
import * as Menu from '@ariakit/react/menu';
import { GearIcon, Avatar } from '@librechat/client';
import {
  Archive,
  ChevronRight,
  CircleHelp,
  Files,
  GraduationCap,
  Keyboard,
  LogOut,
  Scale,
  ShieldCheck,
} from 'lucide-react';
import { ArchivedChatsModal } from '~/components/Nav/SettingsTabs/General/ArchivedChatsModal';
import { filesDialogTriggerAtom, showFilesDialogAtom } from '~/store/filesDialog';
import useDirection, { inlineSide } from '~/hooks/Nav/useDirection';
import { useGetStartupConfig } from '~/data-provider';
import { useAuthContext } from '~/hooks/AuthContext';
import { openInNewTab, policyUrls } from '~/utils';
import { settingsOpenAtom } from './Settings';
import { useLocalize } from '~/hooks';
import store from '~/store';

function HelpSubmenu({
  termsOfServiceURL,
  privacyPolicyURL,
  onShowShortcuts,
}: {
  termsOfServiceURL?: string;
  privacyPolicyURL?: string;
  onShowShortcuts: () => void;
}) {
  const localize = useLocalize();
  const navigate = useNavigate();
  const hasTos = !!termsOfServiceURL;
  const hasPrivacy = !!privacyPolicyURL;
  const submenuSide = inlineSide(useDirection(), 'end');

  return (
    <Menu.MenuProvider placement={`${submenuSide}-start`}>
      <Menu.MenuItem
        hideOnClick={false}
        render={
          <Menu.MenuButton className="select-item flex w-full cursor-pointer items-center gap-2.5 text-sm" />
        }
      >
        <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-amber-500/15 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300">
          <CircleHelp className="h-3.5 w-3.5" strokeWidth={2.1} aria-hidden="true" />
        </span>
        <span className="flex-1 text-start">{localize('com_nav_help')}</span>
        <ChevronRight className="text-text-secondary h-4 w-4 rtl:-scale-x-100" aria-hidden="true" />
      </Menu.MenuItem>
      <Menu.Menu
        portal
        gutter={12}
        className="popover-ui popover-from-left z-[126] w-[min(16rem,90vw)]"
      >
        <Menu.MenuItem
          onClick={() => navigate('/curso')}
          className="select-item flex items-center gap-2.5 text-sm"
          data-testid="nav-help-course"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-amber-500/15 text-amber-700 dark:bg-amber-500/20 dark:text-amber-300">
            <GraduationCap className="h-3.5 w-3.5" strokeWidth={2.1} aria-hidden="true" />
          </span>
          <span className="font-medium">Curso &amp; Ajuda AegisBox</span>
        </Menu.MenuItem>
        <Menu.MenuItem
          onClick={onShowShortcuts}
          className="select-item flex items-center gap-2.5 text-sm"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-slate-500/12 text-slate-700 dark:bg-slate-400/15 dark:text-slate-300">
            <Keyboard className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
          </span>
          <span>{localize('com_shortcut_keyboard_shortcuts')}</span>
        </Menu.MenuItem>
        {(hasTos || hasPrivacy) && (
          <Menu.MenuSeparator className="bg-surface-hover -mx-1 my-1 h-px border-0" />
        )}
        {hasTos && (
          <Menu.MenuItem
            onClick={() => openInNewTab(termsOfServiceURL)}
            className="select-item flex items-center gap-2.5 text-sm"
          >
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-blue-500/12 text-blue-700 dark:bg-blue-500/20 dark:text-blue-300">
              <Scale className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
            </span>
            <span>{localize('com_ui_terms_of_service')}</span>
          </Menu.MenuItem>
        )}
        {hasPrivacy && (
          <Menu.MenuItem
            onClick={() => openInNewTab(privacyPolicyURL)}
            className="select-item flex items-center gap-2.5 text-sm"
          >
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-teal-500/12 text-teal-700 dark:bg-teal-500/20 dark:text-teal-300">
              <ShieldCheck className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
            </span>
            <span>{localize('com_ui_privacy_policy')}</span>
          </Menu.MenuItem>
        )}
      </Menu.Menu>
    </Menu.MenuProvider>
  );
}

function AccountSettings({ collapsed = false }: { collapsed?: boolean }) {
  const localize = useLocalize();
  const { user, logout } = useAuthContext();
  const { data: startupConfig } = useGetStartupConfig();
  const { privacyPolicyUrl, termsOfServiceUrl } = policyUrls(startupConfig);
  const setShowSettings = useSetAtom(settingsOpenAtom);
  const setShowFiles = useSetAtom(showFilesDialogAtom);
  const setFilesDialogTrigger = useSetAtom(filesDialogTriggerAtom);
  const setShowShortcutsDialog = useSetRecoilState(store.showShortcutsDialog);
  const [showArchived, setShowArchived] = useState(false);
  const accountSettingsButtonRef = useRef<HTMLButtonElement>(null);
  /** The collapsed rail opens the menu beside it, toward the content. */
  const railSide = inlineSide(useDirection(), 'end');

  return (
    <Menu.MenuProvider placement={collapsed ? `${railSide}-end` : undefined}>
      <Menu.MenuButton
        ref={accountSettingsButtonRef}
        aria-label={localize('com_nav_account_settings')}
        data-testid="nav-user"
        className={
          collapsed
            ? 'hover:bg-surface-nav-hover aria-[expanded=true]:bg-surface-nav-selected flex h-9 w-9 items-center justify-center rounded-xl transition-all duration-150 hover:scale-[1.04]'
            : 'hover:bg-surface-nav-hover aria-[expanded=true]:bg-surface-nav-selected flex h-auto w-full items-center gap-2 rounded-xl p-2 text-sm transition-all duration-200 ease-in-out'
        }
      >
        <div className={collapsed ? 'size-7 shrink-0' : 'h-8 w-8 shrink-0'}>
          <div className="relative flex">
            <Avatar user={user} size={collapsed ? 28 : 32} />
          </div>
        </div>
        {!collapsed && (
          <div className="text-text-primary grow overflow-hidden text-start text-ellipsis whitespace-nowrap">
            {user?.name ?? user?.username ?? localize('com_nav_user')}
          </div>
        )}
      </Menu.MenuButton>
      <Menu.Menu
        portal
        className="popover-ui z-[125] w-[min(19.0625rem,90vw)] md:w-[min(15.75rem,90vw)]"
        style={{
          transformOrigin: collapsed
            ? `${railSide === 'right' ? 'left' : 'right'} bottom`
            : 'bottom',
          translate: collapsed ? `${railSide === 'right' ? 4 : -4}px 0` : '0 -4px',
        }}
      >
        <div className="text-text-secondary ms-3 me-2 py-2 text-sm" role="note">
          {user?.email ?? localize('com_nav_user')}
        </div>
        <Menu.MenuSeparator className="bg-surface-hover -mx-1 my-1 h-px border-0" />
        <HelpSubmenu
          termsOfServiceURL={termsOfServiceUrl}
          privacyPolicyURL={privacyPolicyUrl}
          onShowShortcuts={() => setShowShortcutsDialog(true)}
        />
        <Menu.MenuItem
          onClick={() => setShowArchived(true)}
          className="select-item flex items-center gap-2.5 text-sm"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-sky-500/12 text-sky-700 dark:bg-sky-500/20 dark:text-sky-300">
            <Archive className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
          </span>
          <span>{localize('com_nav_archived_chats')}</span>
        </Menu.MenuItem>

        <Menu.MenuItem
          onClick={() => {
            /** The menu is gone by the time the dialog captures focus, so the
             *  account button has to be named here or focus returns to the
             *  document body when the dialog closes. */
            setFilesDialogTrigger(accountSettingsButtonRef);
            setShowFiles(true);
          }}
          className="select-item flex items-center gap-2.5 text-sm"
          data-testid="nav-files"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-blue-500/12 text-blue-700 dark:bg-blue-500/20 dark:text-blue-300">
            <Files className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
          </span>
          <span>{localize('com_nav_my_files')}</span>
        </Menu.MenuItem>
        <Menu.MenuItem
          onClick={() => setShowSettings(true)}
          className="select-item flex items-center gap-2.5 text-sm"
          data-testid="nav-settings"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-teal-500/12 text-teal-700 dark:bg-teal-500/20 dark:text-teal-300">
            <GearIcon className="h-3.5 w-3.5" aria-hidden="true" />
          </span>
          <span>{localize('com_nav_settings')}</span>
        </Menu.MenuItem>
        <Menu.MenuSeparator className="bg-surface-hover -mx-1 my-1 h-px border-0" />
        <Menu.MenuItem
          onClick={() => logout()}
          className="select-item flex items-center gap-2.5 text-sm"
        >
          <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-rose-500/12 text-rose-700 dark:bg-rose-500/20 dark:text-rose-300">
            <LogOut className="h-3.5 w-3.5" strokeWidth={2} aria-hidden="true" />
          </span>
          <span>{localize('com_nav_log_out')}</span>
        </Menu.MenuItem>
      </Menu.Menu>
      {showArchived && (
        <ArchivedChatsModal
          open={showArchived}
          onOpenChange={setShowArchived}
          triggerRef={accountSettingsButtonRef}
        />
      )}
    </Menu.MenuProvider>
  );
}

export default memo(AccountSettings);
