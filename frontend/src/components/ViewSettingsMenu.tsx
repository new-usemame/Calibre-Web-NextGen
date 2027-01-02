import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Settings } from 'lucide-react';
import { BookListExport, type BookExportSource } from './BookListExport';
import { useShelfDrag } from './ShelfDrag';
import type { CatalogDensity } from '../lib/catalogDensity';
import type { CatalogPaging } from '../lib/catalogPaging';
import { useT } from '../lib/i18n';
import type { CardDisplay } from '../lib/useCardDisplay';
import { useTouchInput } from '../lib/useMediaQuery';
import { useMe, useUpdateNamedPreferences } from '../lib/queries';
import { useAnnouncer } from '../lib/a11y/announcer';
import styles from '../pages/Catalog.module.css';

/** The gear on every page with a book grid (#2475): what the cards show, the
 *  book-list export, then whatever else the page can change. */
export function ViewSettingsMenu({ toggles, exportSource, exportDisabled, triggerClassName, children }: {
  toggles: ReactNode;
  /** Omit where the list can't be exported, such as a random sample. */
  exportSource?: BookExportSource;
  exportDisabled?: boolean;
  /** Match a toolbar of labelled buttons: the gear then carries its name. */
  triggerClassName?: string;
  children?: ReactNode;
}) {
  const t = useT();
  const { data: me } = useMe();
  const [open, setOpen] = useState(false);
  // An export started from the menu is cancelled if the menu unmounts it.
  const exportPending = useRef(false);
  const setExportPending = useCallback((pending: boolean) => { exportPending.current = pending; }, []);
  const wrapRef = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  // Close the settings menu on outside-click / Escape.
  useEffect(() => {
    if (!open) return;
    const onDoc = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        if (exportPending.current) return;
        const focused = document.activeElement;
        if (focused instanceof HTMLElement && menuRef.current?.contains(focused)) focused.blur();
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !exportPending.current) {
        const focusInside = menuRef.current?.contains(document.activeElement);
        setOpen(false);
        if (focusInside) triggerRef.current?.focus();
      }
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  // The toolbar can wrap to very different heights across desktop and mobile.
  // Measure the space below the actual anchor so adding a preference never
  // strands the last controls beyond the viewport; native focus then scrolls
  // the menu itself to the selected option.
  useLayoutEffect(() => {
    if (!open) return;
    let active = true;
    const constrainMenu = () => {
      if (!active) return;
      const menu = menuRef.current;
      if (!menu) return;
      // The toolbar can wrap at desktop widths too. A gear on the left
      // cannot right-align a wider menu without putting its inputs offscreen.
      // The mobile containing block is the toolbar; respect either anchor.
      const parent = menu.offsetParent;
      if (parent instanceof HTMLElement) {
        const right = parent.getBoundingClientRect().right;
        // The stuck toolbar lies below the sidebar, so the menu may not reach
        // past the page's own edge.
        const edge = Math.max(8, menu.closest('main')?.getBoundingClientRect().left ?? 0);
        const left = Math.max(edge, Math.min(right - menu.offsetWidth,
          window.innerWidth - menu.offsetWidth - 8));
        menu.style.right = `${right - left - menu.offsetWidth}px`;
      }
      const available = window.innerHeight - menu.getBoundingClientRect().top - 12;
      const maxHeight = `${Math.max(60, available)}px`;
      if (menu.style.maxHeight === maxHeight) return;
      menu.style.maxHeight = maxHeight;
      // Focus can move the toolbar, and so this menu, after it was scrolled to
      // the focused option. Keep that option above the new bottom edge.
      const focused = document.activeElement;
      if (focused && focused !== menu && menu.contains(focused)) {
        const hidden = focused.getBoundingClientRect().bottom + 8 - menu.getBoundingClientRect().bottom;
        if (hidden > 0) menu.scrollTop += hidden;
      }
    };
    constrainMenu();
    // An observer delivery must not resize what it observes. Clamping the
    // height can add a classic scrollbar that widens the max-content menu, and
    // WebKit on Linux/Windows then reports a ResizeObserver loop (#2475 CI).
    // The synchronous call above still positions the first paint.
    let frame = 0;
    const scheduleConstrain = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => { frame = 0; constrainMenu(); });
    };
    const toolbar = wrapRef.current?.parentElement;
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(scheduleConstrain);
    const observedItems = new Set<Element>();
    const observeItems = () => {
      if (!toolbar || !active) return;
      for (const item of observedItems) {
        if (item.parentElement !== toolbar) {
          observer?.unobserve(item);
          observedItems.delete(item);
        }
      }
      for (const item of toolbar.children) {
        if (!observedItems.has(item)) {
          observer?.observe(item);
          observedItems.add(item);
        }
      }
      constrainMenu();
    };
    if (menuRef.current) observer?.observe(menuRef.current);
    if (toolbar) observer?.observe(toolbar);
    observeItems();
    // Select mode inserts a control after the menu has opened. Its later
    // loading-label size changes must be observed too, without a resize.
    const mutations = typeof MutationObserver === 'undefined' ? null : new MutationObserver(observeItems);
    if (toolbar) mutations?.observe(toolbar, { childList: true });
    void document.fonts?.ready.then(constrainMenu);
    document.fonts?.addEventListener('loadingdone', constrainMenu);
    window.addEventListener('resize', constrainMenu);
    // Native focus can scroll the page while this panel stays open. Its
    // available viewport space must follow the moved anchor too.
    window.addEventListener('scroll', constrainMenu, { passive: true });
    return () => {
      active = false;
      cancelAnimationFrame(frame);
      observer?.disconnect();
      mutations?.disconnect();
      document.fonts?.removeEventListener('loadingdone', constrainMenu);
      window.removeEventListener('resize', constrainMenu);
      window.removeEventListener('scroll', constrainMenu);
    };
  }, [open]);

  return (
    <div className={styles.settingsWrap} ref={wrapRef}>
      <button
        type="button"
        data-testid="catalog-view-settings"
        ref={triggerRef}
        className={triggerClassName ?? (open ? styles.gearBtnActive : styles.gearBtn)}
        onClick={() => setOpen((o) => (o && exportPending.current) || !o)}
        aria-expanded={open}
        title={t('View settings')}
        aria-label={t('View settings')}
      >
        <Settings size={15} aria-hidden="true" focusable={false} />
        {triggerClassName && t('View settings')}
      </button>
      {open && (
        <div ref={menuRef} className={styles.settingsMenu} data-testid="catalog-view-settings-menu">
          <p className={styles.settingsHead}>{t('View settings')}</p>
          {toggles}
          {exportSource && !me?.role?.anonymous && <div className={styles.settingsExport}>
            <BookListExport onPendingChange={setExportPending} disabled={exportDisabled} source={exportSource} />
          </div>}
          {children}
        </div>
      )}
    </div>
  );
}

/** The card options every book grid shares. */
export function CardDisplayToggles({ display }: { display: CardDisplay }) {
  const t = useT();
  // #2475: the grip on each card, for people who drag the card itself.
  const touchInput = useTouchInput();
  const shelfDragAvailable = !!useShelfDrag()?.available;
  return <>
    <Toggle testId="show-card-actions" label={t('Show Read now and edit buttons')}
      hidden={display.actionsHidden} setHidden={display.setActionsHidden} saving={display.actionsSaving} />
    <Toggle testId="show-reading-tags" label={t('Show Reading tags')}
      hidden={display.readingTagsHidden} setHidden={display.setReadingTagsHidden} saving={display.readingTagsSaving} />
    <Toggle testId="show-shelf-tags" label={t('Show shelf tags')}
      hidden={display.shelfTagsHidden} setHidden={display.setShelfTagsHidden} saving={display.shelfTagsSaving} />
    <AccountCardToggles />
    {shelfDragAvailable && !touchInput && (
      <Toggle testId="show-shelf-drag-handles" label={t('Show shelf drag handles')}
        hidden={display.dragHandlesHidden} setHidden={display.setDragHandlesHidden} saving={display.dragHandlesSaving} />
    )}
  </>;
}

/** What belongs to the account and not to one browser, so a guest doesn't get them (#657, #3490). */
function AccountCardToggles() {
  const t = useT();
  const announce = useAnnouncer();
  const { data: me } = useMe();
  const update = useUpdateNamedPreferences();
  if (!me || me.role.anonymous) return null;
  const save = (preferences: Record<string, boolean>) => update.mutate(preferences, {
    onError: () => announce(t('Could not save.'), { assertive: true }),
  });
  return <>
    <Toggle testId="covers-same-size" label={t('Show every cover at the same size')} saving={update.isPending}
      hidden={me.preferences?.covers_same_size !== true}
      setHidden={(hidden) => save({ covers_same_size: !hidden })} />
    <Toggle testId="show-series" label={t('Show series')} saving={update.isPending}
      hidden={me.preferences?.series_on_cards_hidden === true}
      setHidden={(hidden) => save({ series_on_cards_hidden: hidden })} />
    <Toggle testId="show-library-rating" label={t('Show library rating')} saving={update.isPending}
      hidden={me.preferences?.show_library_rating === false}
      setHidden={(hidden) => save({ show_library_rating: !hidden })} />
    {me.preferences?.show_personal_rating_and_review !== false && (
      <Toggle testId="show-own-rating" label={t('Show my rating')} saving={update.isPending}
        hidden={me.preferences?.own_rating_in_lists_hidden === true}
        setHidden={(hidden) => save({ own_rating_in_lists_hidden: hidden })} />
    )}
  </>;
}

function Toggle({ testId, label, hidden, setHidden, saving }: {
  testId: string; label: string; hidden: boolean; setHidden: (hidden: boolean) => void; saving: boolean;
}) {
  return (
    <label className={styles.settingsItem}>
      <input type="checkbox" data-testid={testId} className={styles.settingsCheck}
        checked={!hidden} disabled={saving} onChange={(e) => setHidden(!e.target.checked)} />
      <span>{label}</span>
    </label>
  );
}

const DENSITY_OPTIONS = [
  { value: 'comfortable', label: 'Comfortable' },
  { value: 'compact', label: 'Compact' },
  { value: 'dense', label: 'Dense' },
] as const;

export function PagingChoice({ paging, onChange, booksPerPage }: {
  paging: CatalogPaging; onChange: (paging: CatalogPaging) => void; booksPerPage: number;
}) {
  const t = useT();
  return (
    <fieldset className={styles.densityField}>
      <legend>{t('Long lists')}</legend>
      {([['scroll', t('Load more as you scroll')],
        ['pages', t('Pages of {count} books', { count: booksPerPage })]] as const).map(([value, label]) => (
        <label key={value} className={styles.settingsItem}>
          <input type="radio" name="catalog-paging" value={value} className={styles.settingsCheck}
            checked={paging === value} onChange={() => onChange(value)} />
          <span>{label}</span>
        </label>
      ))}
      {paging === 'pages' && <p className={styles.settingsNote}>
        {t('“Books per page” in the server settings decides how many.')}
      </p>}
    </fieldset>
  );
}

export function DensityChoice({ density, onChange }: {
  density: CatalogDensity; onChange: (density: CatalogDensity) => void;
}) {
  const t = useT();
  return (
    <fieldset className={styles.densityField}>
      <legend>{t('Book density')}</legend>
      {DENSITY_OPTIONS.map((option) => (
        <label key={option.value} className={styles.settingsItem}>
          <input type="radio" name="book-density" value={option.value} className={styles.settingsCheck}
            checked={density === option.value} onChange={() => onChange(option.value)} />
          <span>{t(option.label)}</span>
        </label>
      ))}
    </fieldset>
  );
}
