import { useState, useRef, useEffect, useCallback, type MouseEvent, type ReactNode } from 'react';
import { BookMarked, CircleAlert, BookPlus, KeyRound, LogIn, LogOut, Menu, Search, ChevronDown, User, Bug, BookOpen, Shield, LifeBuoy, FileArchive } from 'lucide-react';
import { PAGE_ICONS } from '../lib/pageIcons';
import { Link, useLocation, useSearch } from 'wouter';
import { GithubMark, DiscordMark } from './BrandIcons';
import { KofiMark, SUPPORT_URL } from './KofiMark';
import { BrandName } from './BrandName';
import { Avatar } from './Avatar';
import { Spinner } from './Spinner';
import { useSearchSuggestions } from '../lib/useSearchSuggestions';
import { useMe } from '../lib/queries';
import { AUTH_ROUTES, SPA_ROUTES } from '../lib/routes';
import { useT } from '../lib/i18n';
import { collectContext, reportTarget } from '../lib/reportBuilder';
import { useWhatsNewUnread } from '../lib/whatsNew';
import styles from './TopBar.module.css';
import { canDownloadSupportPack, canUploadBooks, showsProjectSupport, SUPPORT_PACK_URL } from '../lib/permissions';
import { usePackDownload, type PackStatus } from '../lib/usePackDownload';
import { apiUrl } from '../lib/api';
import { useKeptBooks } from '../lib/keptBooks';
import { useReproduceMode } from '../lib/useReproduceMode';
import { useAnnouncer } from '../lib/a11y/announcer';

interface TopBarProps {
  userName: string;
  instanceName?: string;
  onLogout: () => void;
  onMenu?: () => void;
}

/** Project support channels surfaced in the Help menu — the fork's own GitHub
 *  tracker + Discord (already shipped in the legacy admin page) + README. */
const HELP_LINKS = {
  // /issues/new/choose lands on the template picker (Bug report / Feature
  // request) instead of a blank issue — the chooser lists the forms in
  // .github/ISSUE_TEMPLATE/ (#799, adopts @chloeroform's #800).
  issue: 'https://github.com/new-usemame/Calibre-Web-NextGen/issues/new/choose',
  discord: 'https://discord.gg/B8NXZmcp32',
  docs: 'https://github.com/new-usemame/Calibre-Web-NextGen#readme',
};

/** Shared open/close behaviour for the top-bar menus: opens on hover (desktop)
 *  AND on click/tap (so it works on touch devices with no hover), pins open once
 *  clicked, and closes on outside-click, Escape, or pointer-leave (when not
 *  pinned). Returns the props to spread on the wrapper + trigger. */
function useMenu() {
  const [open, setOpen] = useState(false);
  const pinnedRef = useRef(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const closeTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const ref = useRef<HTMLDivElement>(null);

  const close = useCallback(() => {
    pinnedRef.current = false;
    setOpen(false);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onDocPointer = (e: PointerEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      close();
      triggerRef.current?.focus();
    };
    document.addEventListener('pointerdown', onDocPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onDocPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [open, close]);

  const clearClose = () => { if (closeTimer.current) clearTimeout(closeTimer.current); };
  const onMouseEnter = () => { clearClose(); setOpen(true); };
  const onMouseLeave = () => {
    if (pinnedRef.current) return;
    clearClose();
    closeTimer.current = setTimeout(() => setOpen(false), 140);
  };
  const onTriggerClick = () => {
    clearClose();
    const next = !pinnedRef.current;
    pinnedRef.current = next;
    setOpen(next);
  };

  return {
    open,
    close,
    ref,
    triggerRef,
    wrapperProps: { ref, onMouseEnter, onMouseLeave },
    onTriggerClick,
  };
}

/** A primary glyph with a small brand sub-badge pinned bottom-right — used for the
 *  "Report Issue on …" items (a bug + the GitHub/Discord mark it routes to). */
function IconWithBadge({ base, badge }: { base: ReactNode; badge: ReactNode }) {
  return (
    <span className={styles.iconBadgeWrap}>
      {base}
      <span className={styles.iconBadge}>{badge}</span>
    </span>
  );
}

interface MenuItemProps {
  icon: ReactNode;
  label: string;
  /** Internal SPA route (wouter, relative to the /app base) — client-side nav. */
  to?: string;
  /** Document URL outside the SPA. Opens in a new tab by default. */
  href?: string;
  sameTab?: boolean;
  /** With `href`: a same-origin file download. Saves in place instead of opening a tab. */
  download?: boolean;
  /** With `download`: take over a plain click (for progress feedback). The menu stays
   *  open so the progress is visible; modified clicks keep the browser's behaviour. */
  onDownload?: () => void;
  busy?: boolean;
  danger?: boolean;
  /** Optional trailing element (e.g. an unread dot), pinned to the right. */
  trailing?: ReactNode;
  onClick?: () => void;
  onSelect: () => void;
}

function MenuItem({ icon, label, to, href, sameTab, download, onDownload, busy, danger, trailing, onClick, onSelect }: MenuItemProps) {
  const cls = danger ? `${styles.menuItem} ${styles.menuItemDanger}` : styles.menuItem;
  const handle = () => { onClick?.(); onSelect(); };
  // Disclosure pattern (not an ARIA menu): plain links/buttons, icons decorative.
  const inner = (
    <>
      <span className={styles.menuItemIcon} aria-hidden="true">{icon}</span>
      <span className={styles.menuItemLabel}>{label}</span>
      {trailing}
    </>
  );
  if (to) {
    // Internal: wouter Link keeps it client-side (no full reload) and respects the base.
    return (
      <Link href={to} className={cls} onClick={onSelect}>
        {inner}
      </Link>
    );
  }
  if (href && download) {
    // File download from this server (the classic /admin/... endpoint): the
    // browser saves it, so no new tab and no SPA navigation.
    const activate = (event: MouseEvent<HTMLAnchorElement>) => {
      if (busy) {
        event.preventDefault();
        return;
      }
      const modified = event.defaultPrevented || event.button > 0
        || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey;
      if (!onDownload || modified) {
        onSelect();
        return;
      }
      event.preventDefault(); // the hook runs the download and reports its progress
      onDownload();
    };
    return (
      <a className={cls} href={busy ? undefined : href} download
        role={busy ? 'link' : undefined} tabIndex={busy ? 0 : undefined}
        aria-busy={busy || undefined} aria-disabled={busy || undefined} onClick={activate}>
        {inner}
      </a>
    );
  }
  if (href) {
    return (
      <a className={sameTab ? `${cls} ${styles.menuItemSameTab}` : cls} href={href}
        target={sameTab ? undefined : "_blank"}
        rel={sameTab ? undefined : "noopener noreferrer"} onClick={onSelect}>
        {inner}
      </a>
    );
  }
  return (
    <button type="button" className={cls} onClick={handle}>
      {inner}
    </button>
  );
}

/** What to tell the person about a support pack download, in their language. */
function packStatusMessage(status: PackStatus, t: (key: string) => string): string | null {
  switch (status) {
    case 'preparing': return t("Preparing the pack… this can take a little while. Please don't click again.");
    case 'started': return t('Your download has started.');
    case 'busy': return t('A pack is already being prepared. Please wait a few seconds, then try again.');
    case 'failed': return t('The pack could not be created. Please try again, or check the logs.');
    case 'timeout': return t('This is taking longer than expected. If nothing downloads, wait a minute and try again.');
    default: return null;
  }
}

function HelpMenu() {
  const t = useT();
  const me = useMe().data;
  const showProjectLinks = showsProjectSupport(me);
  const hostSupport = !showProjectLinks && me?.support?.url;
  const { open, close, triggerRef, wrapperProps, onTriggerClick } = useMenu();
  const unread = useWhatsNewUnread();
  const pack = usePackDownload(apiUrl(SUPPORT_PACK_URL));
  const packMessage = packStatusMessage(pack.status, t);
  const announce = useAnnouncer();
  useEffect(() => {
    if (packMessage) announce(packMessage);
  }, [announce, packMessage]);
  const packStatusStyle = pack.status === 'started' || pack.preparing ? styles.menuStatus : styles.menuStatusError;
  // Prefill the issue with the version, the route SHAPE and a coarse browser,
  // instead of handing over a blank form and asking the reporter to look all
  // that up, which is what the .github/ISSUE_TEMPLATE/bug_report.yml form does.
  // Composed on open (so the route is the one the user is actually on) and
  // never sent: the user reviews and edits it in GitHub's own form.
  const reportHref = open
    ? reportTarget('bug', collectContext(), '').url
    : HELP_LINKS.issue;
  return (
    <>
      <div className={styles.menu} {...wrapperProps}>
        <button
          ref={triggerRef}
          type="button"
          className={styles.triggerSquare}
          aria-haspopup="true"
          aria-expanded={open}
          aria-label={unread ? t('Help — new updates available') : t('Help')}
          onClick={onTriggerClick}
        >
          <span className={styles.qmark} aria-hidden="true">?</span>
          {unread && <span className={styles.triggerDot} aria-hidden="true" />}
        </button>
        {open && (
          <div className={`${styles.panel} ${styles.panelHelp}`}>
            <p className={styles.panelHead}>{t('Help & support')}</p>
            <MenuItem
              icon={<PAGE_ICONS.whatsNew size={15} />}
              label={t("What's new")}
              to="/whats-new"
              trailing={unread ? <span className={styles.itemDot} aria-hidden="true" /> : undefined}
              onSelect={close} />
            <MenuItem
              icon={<BookOpen size={15} />}
              label={t('Switch to Classic')}
              href={apiUrl('/root/stored/')}
              sameTab
              onSelect={close}
            />
            {showProjectLinks && <MenuItem
              icon={<IconWithBadge base={<Bug size={16} />} badge={<GithubMark />} />}
              label={t('Report Issue on GitHub')} href={reportHref} onSelect={close} />}
            {showProjectLinks && <MenuItem
              icon={<IconWithBadge base={<Bug size={16} />} badge={<DiscordMark />} />}
              label={t('Report Issue on Discord')} href={HELP_LINKS.discord} onSelect={close} />}
            {showProjectLinks && <MenuItem icon={<DiscordMark size={15} />} label={t('Ask in Discord')} href={HELP_LINKS.discord} onSelect={close} />}
            {hostSupport && <MenuItem icon={<LifeBuoy size={15} />} label={me.support?.label || t('Contact support')} href={hostSupport} onSelect={close} />}
            {canDownloadSupportPack(me) && <MenuItem
              icon={<FileArchive size={15} />}
              label={t('Get Support Pack')} href={apiUrl(SUPPORT_PACK_URL)} download
              onDownload={pack.start} busy={pack.preparing}
              trailing={pack.preparing ? <span aria-hidden="true"><Spinner size={14} /></span> : undefined}
              onSelect={close} />}
            {canDownloadSupportPack(me) && packMessage && (
              <p className={packStatusStyle}>
                {packMessage}
              </p>
            )}
            <MenuItem icon={<BookOpen size={15} />} label={t('Documentation')} href={HELP_LINKS.docs} onSelect={close} />
            {showProjectLinks && <MenuItem icon={<KofiMark size={16} />} label={t('Support Calibre-Web NextGen')} href={SUPPORT_URL} onSelect={close} />}
          </div>
        )}
      </div>
      {!open && canDownloadSupportPack(me) && packMessage && !pack.preparing && (
        <div className={styles.packNotice}>
          <p className={packStatusStyle}>{packMessage}</p>
          {pack.status !== 'started' && (
            <button type="button" onClick={() => { pack.dismiss(); triggerRef.current?.focus(); }}>
              {t('Dismiss')}
            </button>
          )}
        </div>
      )}
    </>
  );
}

function UserMenu({ userName, onLogout }: { userName: string; onLogout: () => void }) {
  const t = useT();
  const { open, close, triggerRef, wrapperProps, onTriggerClick } = useMenu();
  const me = useMe().data;
  const avatar = me?.avatar;
  // #659/#720: admins looked for the Admin/Settings entry in the account menu (the
  // conventional place) and only found it buried in the sidebar rail, so several
  // switched back to the classic UI. Surface it here too, role-gated, pointing at
  // the SPA's own /admin route (same target as the sidebar link).
  const isAdmin = !!me?.role?.admin;
  // #1023: with anonymous browsing on, /me now answers for the Guest row, so a
  // visitor who has NOT signed in still reaches this menu. "My account" 401s for
  // them and "Sign out" has no session to end -- offer the one action that makes
  // sense instead. `me` being non-null no longer implies "signed in"; role
  // .anonymous is the discriminator.
  const isGuest = !!me?.role?.anonymous;
  // #1288: same shape, same cause as #659/#720 above. Upload lives in the
  // Library toolbar, so a user standing anywhere else — a book page, a shelf,
  // the table view — had no upload affordance at all, and at least one person
  // switched back to classic (which keeps Upload in the global navbar) over it.
  // Gated on the role AND the admin's "Enable Uploads" switch, exactly as
  // layout.html gates the classic button.
  const canUpload = canUploadBooks(me);
  // People's book requests stand still until an administrator decides, so say so here.
  const requestsWaiting = me?.book_requests_waiting ?? 0;
  const requestsLabel = t('Book requests to approve: {count}', { count: requestsWaiting });
  const keptBooks = useKeptBooks().length;
  return (
    <div className={styles.menu} {...wrapperProps}>
      <button
        ref={triggerRef}
        type="button"
        className={`${styles.trigger} ${open ? styles.triggerOpen : ''}`}
        aria-haspopup="true"
        aria-expanded={open}
        // The visible userName label is display:none <420px; keep a stable name.
        aria-label={requestsWaiting
          ? `${t('Account: {name}', { name: userName })}. ${requestsLabel}`
          : t('Account: {name}', { name: userName })}
        onClick={onTriggerClick}
      >
        <Avatar src={avatar} size={20} className={styles.triggerLeadIcon} />
        <span className={styles.triggerLabel}>{userName}</span>
        <ChevronDown size={15} className={`${styles.chevron} ${open ? styles.chevronOpen : ''}`} aria-hidden="true" focusable={false} />
        {requestsWaiting > 0 && <span className={styles.triggerDot} aria-hidden="true" />}
      </button>
      {open && (
        <div className={styles.panel}>
          {requestsWaiting > 0 && (
            <MenuItem icon={<BookPlus size={15} />} label={requestsLabel} to="/admin/acquisition"
              trailing={<span className={styles.itemDot} aria-hidden="true" />} onSelect={close} />
          )}
          {!isGuest && (
            <MenuItem icon={<PAGE_ICONS.account size={15} />} label={t('My account')} to="/account" onSelect={close} />
          )}
          {!isGuest && (
            <MenuItem icon={<PAGE_ICONS.readingYear size={15} />} label={t('Your year in books')} to={SPA_ROUTES.readingYear} onSelect={close} />
          )}
          {keptBooks > 0 && (
            <MenuItem icon={<PAGE_ICONS.keptBooks size={15} />} label={t('Books on this device')} to={SPA_ROUTES.keptBooks} onSelect={close} />
          )}
          {canUpload && (
            <MenuItem icon={<PAGE_ICONS.upload size={15} />} label={t('Upload books')} to="/upload" onSelect={close} />
          )}
          {isAdmin && (
            <MenuItem icon={<Shield size={15} />} label={t('Admin')} to="/admin" onSelect={close} />
          )}
          {isGuest ? (
            <MenuItem icon={<LogIn size={15} />} label={t('Sign in')} to={AUTH_ROUTES.login} onSelect={close} />
          ) : (<>
            {/* The proxy signs every request in, so Sign out alone never reaches the form (#3289). */}
            {me?.can_choose_local_sign_in && (
              <MenuItem icon={<KeyRound size={15} />} label={t('Sign in with a password')}
                href={apiUrl('/login?local=1')} sameTab onSelect={close} />
            )}
            <MenuItem icon={<LogOut size={15} />} label={t('Sign out')} danger onClick={onLogout} onSelect={close} />
          </>)}
        </div>
      )}
    </div>
  );
}

/** Shown to administrators on every page while reproduce mode is on. */
function ReproduceNotice() {
  const t = useT();
  const active = useReproduceMode(!!useMe().data?.role?.admin)?.active;
  if (!active) return null;
  return (
    <Link href="/admin/tools" className={styles.reproduce} title={t('Reproduce mode enabled')}
      aria-label={t('Reproduce mode enabled')}>
      <CircleAlert size={15} aria-hidden="true" focusable={false} />
      <span className={styles.reproduceLong}>{t('Reproduce mode enabled')}</span>
      <span className={styles.reproduceShort} aria-hidden="true">DEBUG</span>
    </Link>
  );
}

export function TopBar({ userName, instanceName, onLogout, onMenu }: TopBarProps) {
  const t = useT();
  const [location, setLocation] = useLocation();
  const rawSearch = useSearch();
  const urlQ = new URLSearchParams(rawSearch).get('q') || '';
  const [q, setQ] = useState(urlQ);
  useEffect(() => setQ(urlQ), [urlQ]);
  // The search bar is hidden on narrow screens; a toggle button reveals it as an
  // overlay row so mobile users can still search (Tier-3 gap).
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const searchToggleRef = useRef<HTMLButtonElement>(null);
  const listId = 'library-search-suggestions';
  const [suggesting, setSuggesting] = useState(false);
  const suggestions = useSearchSuggestions(suggesting ? q : '');
  // A new result set (including library changes) starts unselected.
  const [choice, setChoice] = useState<(typeof suggestions)[number]>();
  const active = choice ? suggestions.indexOf(choice) : -1;
  const selected = suggestions[active];
  const dismiss = () => {
    setSuggesting(false);
    setChoice(undefined);
  };
  const search = (term: string) => {
    dismiss();
    setQ(term);
    setLocation(term ? `/?q=${encodeURIComponent(term)}` : '/');
    setMobileSearchOpen(false);
  };
  const onSearch = (e: React.FormEvent) => {
    e.preventDefault();
    search(selected?.label ?? q.trim());
  };
  const onSearchKey = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === 'Escape') {
      e.preventDefault();
      if (e.repeat) return;
      if (!suggestions.length && q) {
        setQ('');
      } else if (!suggestions.length && mobileSearchOpen) {
        setMobileSearchOpen(false);
        searchToggleRef.current?.focus();
      }
      dismiss();
    } else if (suggestions.length && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault();
      const last = suggestions.length - 1;
      const next = e.key === 'ArrowDown'
        ? (active === last ? -1 : active + 1)
        : (active < 0 ? last : active - 1);
      setChoice(suggestions[next]);
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' });
    }
  };
  const toggleMobileSearch = () => {
    dismiss();
    setMobileSearchOpen((open) => {
      const next = !open;
      if (next) setTimeout(() => searchInputRef.current?.focus(), 0);
      return next;
    });
  };
  return (
    <header className={`${styles.bar} cwng-app-top-bar`}>
      <div className={styles.left}>
        {onMenu && (
          <button className={styles.menuBtn} onClick={onMenu} aria-label={t('Open navigation')}>
            <Menu size={20} aria-hidden="true" focusable={false} />
          </button>
        )}
        <Link href="/" className={styles.brand}>
          <BookMarked size={22} className={styles.brandIcon} aria-hidden="true" focusable={false} />
          <span className={`${styles.brandText} ${styles.brandMain}`}>
            <BrandName name={instanceName} accentClassName={styles.brandAccent} />
          </span>
        </Link>
      </div>
      <form
        className={`${styles.search} ${mobileSearchOpen ? styles.searchMobileOpen : ''}`}
        onSubmit={onSearch}
        role="search"
      >
        <Search size={16} className={styles.searchIcon} aria-hidden="true" focusable={false} />
        {suggestions.length > 0 && (
          <ul className={styles.suggestions} id={listId} role="listbox" aria-label={t('Search the library')}>
            {suggestions.map(({ label, kind }, index) => (
              <li
                key={label}
                id={`${listId}-${index}`}
                role="option"
                aria-selected={active === index}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => search(label)}
              >
                {kind === 'author' ? <User size={16} aria-hidden /> : <BookOpen size={16} aria-hidden />}
                <span>{label}</span>
              </li>
            ))}
          </ul>
        )}
        <input
          ref={searchInputRef}
          type="search"
          enterKeyHint="search"
          autoComplete="off"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={suggestions.length > 0}
          aria-controls={suggestions.length ? listId : undefined}
          aria-activedescendant={selected ? `${listId}-${active}` : undefined}
          className={styles.searchInput}
          placeholder={t('Search title, author…')}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setChoice(undefined);
            setSuggesting(true);
          }}
          onBlur={dismiss}
          onKeyDown={onSearchKey}
          aria-label={t('Search the library')}
        />
        {/* Global Library already has a shortcut scoped to its current filter. */}
        {location !== SPA_ROUTES.global && (
          <Link href="/search" className={styles.advancedLink} onClick={() => setMobileSearchOpen(false)}
            title={t('Advanced search')} aria-label={t('Advanced search')}>
            <PAGE_ICONS.search size={18} aria-hidden="true" />
          </Link>
        )}
      </form>
      <div className={styles.right}>
        <button
          type="button"
          ref={searchToggleRef}
          className={styles.mobileSearchBtn}
          onClick={toggleMobileSearch}
          aria-label={t('Search the library')}
          aria-expanded={mobileSearchOpen}
        >
          <Search size={20} aria-hidden="true" focusable={false} />
        </button>
        <ReproduceNotice />
        <HelpMenu />
        <UserMenu userName={userName} onLogout={onLogout} />
      </div>
    </header>
  );
}
