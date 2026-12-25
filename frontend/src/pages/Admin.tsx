import { useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Trash2, Mail, UserPlus, Settings, Lock, RefreshCw, KeyRound, Info, AlertTriangle, LibraryBig } from 'lucide-react';
import { Link } from 'wouter';
import { useEffect } from 'react';
import {
  useAdminUsers, useUpdateAdminUser, useDeleteAdminUser, useCreateAdminUser, useMe,
  useResetAdminUserPassword,
  useAdminConfig, useUpdateAdminConfig, useMailConfig, useUpdateMailConfig, useSendTestMail,
  useSecurityConfig, useUpdateSecurityConfig,
  useAccount,
} from '../lib/queries';
import type { SecurityConfig, SecurityUpdate } from '../lib/queries';
import { SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { IngestFolderLabels } from '../components/IngestFolderLabels';
import { SidebarLinksField } from '../components/SidebarLinksField';
import { MyLibraryIntro } from '../components/MyLibraryIntro';
import { PasswordInput } from '../components/PasswordInput';
import { PasswordPolicyHint } from '../components/PasswordPolicyHint';
import { passwordRequirementsText } from '../lib/passwordPolicy';
import { ReaderFontsAdmin } from '../components/ReaderFontsAdmin';
import { CoverFlagRepairAdmin } from '../components/CoverFlagRepairAdmin';
import { MetadataTypeahead } from '../components/MetadataTypeahead';
import { MovedFilesAdmin } from '../components/MovedFilesAdmin';
import { ServiceTokensAdmin } from '../components/ServiceTokensAdmin';
import type { AdminUser, SidebarLink } from '../lib/api';
import { ApiError } from '../lib/api';
import { getAcquisitionSettings } from '../lib/acquisition';
import { useAcquisitionGrants, useSetAcquisitionGrant } from '../lib/useAcquisitionGrants';
import { useT } from '../lib/i18n';
import { THEMES, DEFAULT_THEME } from '../lib/themes';
import { UI_BODY_FONTS, UI_DISPLAY_FONTS } from '../lib/fonts';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Admin.module.css';

// Default-role checkboxes auto-granted to new OAuth users. Keys MUST match
// ADMIN_DEFAULT_ROLE_BITS in cps/oauth_config.py.
const OAUTH_DEFAULT_ROLE_FIELDS: { key: string; label: string }[] = [
  { key: 'download', label: 'Download' },
  { key: 'viewer', label: 'View' },
  { key: 'upload', label: 'Upload' },
  { key: 'edit', label: 'Edit metadata' },
  { key: 'delete', label: 'Delete books' },
  { key: 'passwd', label: 'Change password' },
  { key: 'edit_shelf', label: 'Edit public shelves' },
  { key: 'browse_global', label: 'Browse global library' },
];

// Order + labels for the role toggles shown per user.
const ROLE_FIELDS: { key: string; label: string }[] = [
  { key: 'admin', label: 'Admin' },
  { key: 'upload', label: 'Upload' },
  { key: 'edit', label: 'Edit metadata' },
  { key: 'download', label: 'Download' },
  { key: 'delete_books', label: 'Delete books' },
  { key: 'edit_shelfs', label: 'Edit public shelves' },
  { key: 'share_shelfs', label: 'Allow sharing your own shelves' },
  { key: 'passwd', label: 'Change password' },
  { key: 'viewer', label: 'Viewer' },
  { key: 'browse_global', label: 'Browse global library' },
];

export function Admin() {
  const t = useT();
  const { data, isLoading, error } = useAdminUsers();
  const updateUser = useUpdateAdminUser();
  const deleteUser = useDeleteAdminUser();
  const createUser = useCreateAdminUser();
  const resetPassword = useResetAdminUserPassword();
  const me = useMe().data;
  const passwordPolicy = useAccount().data?.password_policy;
  const bookSources = useQuery({ queryKey: ['acquisition', 'admin', 'settings'], queryFn: getAcquisitionSettings });
  const grants = useAcquisitionGrants(!!bookSources.data?.enabled);
  const setGrant = useSetAcquisitionGrant();
  const [banner, setBanner] = useState<{ ok: boolean; text: string } | null>(null);
  const [showNew, setShowNew] = useState(false);
  const [form, setForm] = useState({ name: '', password: '', email: '', upload: false });
  const [modeHelpOpen, setModeHelpOpen] = useState<Record<number, boolean>>({});
  const [startEmpty, setStartEmpty] = useState<Record<number, boolean>>({});

  const layout = {
    id: 'user-administration', width: 'text', title: t('User administration'), icon: PAGE_ICONS.adminUsers,
  } as const;
  if (isLoading) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  if (error || !data) {
    return (
      <PageLayout {...layout}>
        <EmptyState message={error instanceof Error ? error.message : t('Could not load users.')} />
      </PageLayout>
    );
  }

  const toggleRole = (user: AdminUser, key: string, value: boolean) => {
    setBanner(null);
    updateUser.mutate(
      { id: user.id, roles: { [key]: value } },
      {
        onError: (err) =>
          setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Update failed.') }),
      },
    );
  };

  const onCreate = (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    createUser.mutate(
      {
        name: form.name.trim(),
        password: form.password,
        email: form.email.trim() || undefined,
        roles: { download: true, viewer: true, upload: form.upload, share_shelfs: true },
      },
      {
        onSuccess: (u) => {
          setBanner({ ok: true, text: t('Created {name}.', { name: u.name }) });
          setForm({ name: '', password: '', email: '', upload: false });
          setShowNew(false);
        },
        onError: (err) =>
          setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Create failed.') }),
      },
    );
  };

  const onDelete = (user: AdminUser) => {
    if (!window.confirm(t(
      'Delete user "{name}"? Their shelves and reading data are removed too.',
      { name: user.name },
    ))) return;
    setBanner(null);
    deleteUser.mutate(user.id, {
      onSuccess: () => setBanner({ ok: true, text: t('Deleted {name}.', { name: user.name }) }),
      onError: (err) =>
        setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Delete failed.') }),
    });
  };

  const onResetPassword = (user: AdminUser) => {
    if (!window.confirm(t('Reset password for {name}? Their current password will stop working and a replacement will be emailed.', { name: user.name }))) return;
    setBanner(null);
    resetPassword.mutate(user.id, {
      onSuccess: (result) => setBanner({ ok: true, text: result.message }),
      onError: (err) => setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Could not reset password.') }),
    });
  };

  const setAutoAdd = (user: AdminUser, enabled: boolean) => {
    setBanner(null);
    updateUser.mutate({ id: user.id, auto_add_new_books: enabled }, {
      onSuccess: () => setBanner({ ok: true, text: enabled
        ? t("New books will be added to {name}'s library.", { name: user.name })
        : t("New books are no longer added to {name}'s library.", { name: user.name }) }),
      onError: (err) => setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Update failed.') }),
    });
  };

  const setLibraryMode = (user: AdminUser, mode: 'monolibrary' | 'personal_library') => {
    if (mode === user.library_mode || updateUser.isPending) return;
    const emptyStart = mode === 'personal_library' && !user.my_library_seeded
      && !!startEmpty[user.id] && user.roles.browse_global;
    const message = mode === 'monolibrary'
      ? t('Show {name} the global library again? Their selection is kept but no longer used, and their e-reader syncs the global library at the next update.', { name: user.name })
      : user.my_library_seeded
        ? t('Switch {name} back to My Library? Their chosen books are restored.', { name: user.name })
        : emptyStart
          ? t('Give {name} an empty My Library? They start with no books and add what they want from the global library.', { name: user.name })
          : t('Give {name} My Library? It starts as a copy of everything they can see now — nothing changes for them yet.', { name: user.name });
    if (!window.confirm(message)) return;
    setBanner(null);
    updateUser.mutate({ id: user.id, library_mode: mode, ...(emptyStart ? { start_empty: true } : {}) }, {
      onSuccess: () => setBanner({ ok: true, text: mode === 'monolibrary'
        ? t('{name} sees the global library again.', { name: user.name })
        : t('{name} now uses My Library.', { name: user.name }) }),
      onError: (err) => setBanner({ ok: false, text: err instanceof ApiError ? err.message : t('Update failed.') }),
    });
  };

  return (
    <PageLayout {...layout} actions={
      <button
        type="button"
        className={styles.addBtn}
        onClick={() => { setShowNew((v) => !v); setBanner(null); }}
      >
        <UserPlus size={16} aria-hidden="true" focusable={false} /> {t('New user')}
      </button>
    }>
      <p className={banner ? (banner.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">{banner?.text}</p>

      {showNew && (
        <form className={styles.newForm} onSubmit={onCreate}>
          <div className={styles.newRow}>
            <label className={styles.field}>
              <span>{t('Username')}</span>
              <input
                value={form.name} required autoFocus
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </label>
            <div className={styles.field}>
              <label htmlFor="new-user-password">{t('Password')}</label>
              <PasswordInput
                id="new-user-password"
                value={form.password} required autoComplete="new-password"
                aria-describedby={passwordRequirementsText(passwordPolicy, t) ? 'new-user-password-rules' : undefined}
                onChange={(e) => setForm({ ...form, password: e.target.value })}
              />
              <PasswordPolicyHint policy={passwordPolicy} id="new-user-password-rules" />
            </div>
            <label className={styles.field}>
              <span>{t('Email (optional)')}</span>
              <input
                type="email" value={form.email}
                onChange={(e) => setForm({ ...form, email: e.target.value })}
              />
            </label>
          </div>
          <div className={styles.newActions}>
            <label className={styles.roleToggle}>
              <input
                type="checkbox" checked={form.upload}
                onChange={(e) => setForm({ ...form, upload: e.target.checked })}
              />
              {t('Can upload books')}
            </label>
            <button type="submit" className={styles.submitBtn} disabled={createUser.isPending}>
              {createUser.isPending ? t('Creating…') : t('Create user')}
            </button>
          </div>
        </form>
      )}

      {/* Server-wide rollout card: bulk-enables My Library with a real undo.
          Its bulk action replaces the old header button entirely. */}
      <MyLibraryIntro />

      <div className={styles.users}>
        {data.items.map((user) => {
          const isSelf = me?.id === user.id;
          const sources = bookSources.data?.enabled ? grants.data?.users.find((row) => row.id === user.id) : undefined;
          return (
            <section key={user.id} className={styles.card}>
              <div className={styles.cardHead}>
                <div>
                  <p className={styles.name}>
                    {user.name}
                    {isSelf && <span className={styles.youBadge}>{t('you')}</span>}
                  </p>
                  {user.email && (
                    <p className={styles.email}><Mail size={12} aria-hidden="true" focusable={false} /> {user.email}</p>
                  )}
                </div>
                {!isSelf && !user.is_guest && (
                  <div className={styles.userActions}>
                    {me?.features?.mail_configured && user.email && (
                      <button className={styles.resetBtn} onClick={() => onResetPassword(user)}
                        disabled={resetPassword.isPending} aria-label={t('Reset password for {name}', { name: user.name })}>
                        <KeyRound size={15} aria-hidden="true" focusable={false} />
                      </button>
                    )}
                    <button className={styles.deleteBtn} onClick={() => onDelete(user)}
                      disabled={deleteUser.isPending} aria-label={t('Delete {name}', { name: user.name })}>
                      <Trash2 size={15} aria-hidden="true" focusable={false} />
                    </button>
                  </div>
                )}
              </div>

              <div className={styles.roles}>
                {ROLE_FIELDS.map(({ key, label }) => (
                  <label key={key} className={styles.roleToggle}>
                    <input
                      type="checkbox"
                      checked={!!user.roles[key]}
                      disabled={updateUser.isPending}
                      onChange={(e) => toggleRole(user, key, e.target.checked)}
                    />
                    {t(label)}
                  </label>
                ))}
              </div>
              {sources && (
                <fieldset className={styles.libraryMode}>
                  <legend className={styles.legendRow}>{t('Book sources')}</legend>
                  <div className={styles.roles}>
                    <label className={styles.roleToggle}>
                      <input type="checkbox" checked={sources.access} disabled={setGrant.isPending}
                        onChange={(e) => setGrant.mutate({ id: user.id, access: e.target.checked, auto_approve: sources.auto_approve })} />
                      {t('Can browse and request')}
                    </label>
                    <label className={styles.roleToggle}>
                      <input type="checkbox" checked={sources.auto_approve} disabled={setGrant.isPending || !sources.access}
                        onChange={(e) => setGrant.mutate({ id: user.id, access: sources.access, auto_approve: e.target.checked })} />
                      {t('No approval needed')}
                    </label>
                  </div>
                  {setGrant.isError && setGrant.variables.id === user.id && (
                    <p className={styles.modeWarning} role="alert">
                      <AlertTriangle size={13} aria-hidden="true" focusable={false} />
                      {t('That permission could not be changed. Check that book sources are still switched on, then try again.')}
                    </p>
                  )}
                </fieldset>
              )}
              {!user.is_guest && (
                <fieldset className={styles.libraryMode}
                  aria-labelledby={`library-mode-title-${user.id}`}>
                  {/* The toggle lives INSIDE the legend's flex row so it rides
                      the legend band regardless of fieldset layout quirks; the
                      fieldset's aria-labelledby keeps the group's accessible
                      name exactly "Library contents" (no button label bleed). */}
                  <legend className={styles.legendRow}>
                    <span id={`library-mode-title-${user.id}`}>{t('Library contents')}</span>
                    {/* The seed/no-data-loss explanation stays one tap away
                        behind a real toggle (aria-expanded + aria-controls) —
                        touch reveals AND activates, so no hover-only affordance. */}
                    <button type="button" className={styles.infoToggle}
                      aria-expanded={!!modeHelpOpen[user.id]}
                      aria-controls={`library-mode-howto-${user.id}`}
                      aria-label={t('How switching between the global library and My Library works')}
                      onClick={() => setModeHelpOpen((open) => ({ ...open, [user.id]: !open[user.id] }))}>
                      <Info size={14} aria-hidden="true" focusable={false} />
                    </button>
                  </legend>
                  <div className={styles.modeOptions}>
                    <label className={styles.modeOption}>
                      <input type="radio" name={`library-mode-${user.id}`}
                        checked={user.library_mode === 'monolibrary'} disabled={updateUser.isPending}
                        onChange={() => setLibraryMode(user, 'monolibrary')} />
                      <span className={styles.modeText}><strong>{t('The global library')}</strong><small>{t('Everything on the server, including every new book added to it.')}</small></span>
                    </label>
                    <label className={styles.modeOption}>
                      <input type="radio" name={`library-mode-${user.id}`}
                        checked={user.library_mode === 'personal_library'} disabled={updateUser.isPending}
                        onChange={() => setLibraryMode(user, 'personal_library')} />
                      <span className={styles.modeText}><strong>{t('My Library')}</strong><small>{t('Only the books chosen for this account.')}</small></span>
                    </label>
                  </div>
                  {user.library_mode === 'monolibrary' && !user.my_library_seeded && (
                    <label className={styles.modeOption}>
                      <input type="checkbox"
                        checked={!!startEmpty[user.id] && user.roles.browse_global}
                        disabled={updateUser.isPending || !user.roles.browse_global}
                        aria-describedby={`library-start-empty-help-${user.id}`}
                        onChange={(e) => setStartEmpty((prev) => ({ ...prev, [user.id]: e.target.checked }))} />
                      <span className={styles.modeText}>
                        <strong>{t('Start My Library empty')}</strong>
                        <small id={`library-start-empty-help-${user.id}`}>
                          {user.roles.browse_global
                            ? t('Applies when you choose My Library. The user adds books from the global library themselves. Not available once an account already syncs books to a Kobo.')
                            : t('Needs the global-browse role: without it the user could not add any books.')}
                        </small>
                      </span>
                    </label>
                  )}
                  <p id={`library-mode-howto-${user.id}`} className={styles.settingsHint}
                    hidden={!modeHelpOpen[user.id]}>{t('Switching a user to My Library first fills it with everything they can see now, so nothing changes for them until they remove books themselves. Switching back keeps the selection intact but unused.')}</p>
                  {user.library_mode === 'personal_library' && (
                    <label className={styles.modeOption}>
                      <input type="checkbox" checked={user.auto_add_new_books} disabled={updateUser.isPending}
                        onChange={(e) => setAutoAdd(user, e.target.checked)} />
                      <span className={styles.modeText}>
                        <strong>{t('Add every new book automatically')}</strong>
                        <small>{t('Each book added to the server from now on joins this library too. Books the user removes stay removed.')}</small>
                      </span>
                    </label>
                  )}
                  {user.library_mode === 'personal_library' && !user.roles.browse_global &&
                    <p className={styles.modeWarning}>
                      <AlertTriangle size={13} aria-hidden="true" focusable={false} />
                      {t("Without the global-browse role, only an administrator can add books to this user's library.")}
                    </p>}
                  {user.library_mode === 'personal_library' &&
                    <Link href={`/admin/users/${user.id}/library`} className={styles.libraryLink}
                      aria-label={t("View and change {name}'s library", { name: user.name })}>
                      <LibraryBig size={15} aria-hidden="true" focusable={false} /> {t('View and change this library')}
                    </Link>}
                </fieldset>
              )}
            </section>
          );
        })}
      </div>

      <IngestFolderLabels />
      <AdminConfigForm />
      <ReaderFontsAdmin />
      <CoverFlagRepairAdmin />
      <MovedFilesAdmin />
      <MailConfigForm />
      <SecurityConfigForm />
      <ServiceTokensAdmin />
    </PageLayout>
  );
}

/** Native UI-configuration form (books/page, default language/locale, theme,
 *  random count, title, announcement). The deep security config (LDAP/OAuth/
 *  SMTP/SSL) stays on the legacy pages linked below. */
function AdminConfigForm() {
  const t = useT();
  const { data: cfg } = useAdminConfig();
  const update = useUpdateAdminConfig();
  const [form, setForm] = useState<Record<string, string | number | boolean>>({});
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [filenameError, setFilenameError] = useState<string | null>(null);
  const [links, setLinks] = useState<SidebarLink[]>([]);
  const [linksError, setLinksError] = useState(false);
  const filenameInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!cfg) return;
    setForm({
      config_calibre_web_title: cfg.config_calibre_web_title,
      config_books_per_page: cfg.config_books_per_page,
      config_random_books: cfg.config_random_books,
      config_authors_max: cfg.config_authors_max,
      config_theme: cfg.config_theme,
      config_default_language: cfg.config_default_language,
      config_default_locale: cfg.config_default_locale,
      config_default_ui_font_body: cfg.config_default_ui_font_body,
      config_default_ui_font_display: cfg.config_default_ui_font_display,
      config_author_sort_as_written: cfg.config_author_sort_as_written,
      config_ignore_file_sort: cfg.config_ignore_file_sort,
      config_hide_own_ratings: cfg.config_hide_own_ratings,
      config_server_announcement: cfg.config_server_announcement,
      config_opds_filename_template: cfg.config_opds_filename_template,
      config_crosspoint_pictures: cfg.config_crosspoint_pictures,
      config_kindle_usb_enabled: cfg.config_kindle_usb_enabled === true,
      config_upload_user_tag: cfg.config_upload_user_tag === true,
      config_upload_tags: cfg.config_upload_tags,
      config_page_count_column: cfg.config_page_count_column,
    });
    setLinks(cfg.sidebar_links ?? []);
  }, [cfg]);

  if (!cfg) return null;
  const set = (k: string, v: string | number | boolean) => setForm((f) => ({ ...f, [k]: v }));

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    setFilenameError(null);
    setLinksError(false);
    const sidebar_links = links.filter((link) => link.name.trim() || link.url.trim());
    update.mutate({ ...form, sidebar_links }, {
      onSuccess: () => setMsg({ ok: true, text: t('Settings saved.') }),
      onError: (err) => {
        if (err instanceof ApiError && err.detail?.code === 'invalid_opds_filename_template') {
          setFilenameError(err.message);
          requestAnimationFrame(() => {
            filenameInput.current?.focus({ preventScroll: true });
            filenameInput.current?.scrollIntoView({ block: 'center' });
          });
        } else if (err instanceof ApiError && err.detail?.code === 'invalid_sidebar_links') {
          setLinksError(true);
        } else {
          setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') });
        }
      },
    });
  };

  return (
    <form id="library-settings" className={`${styles.newForm} ${styles.anchorSection}`} onSubmit={onSubmit}>
      <div className={styles.settingsHead} style={{ marginTop: 0 }}>
        <Settings size={18} className={styles.headerIcon} />
        <h2 className={styles.settingsTitle}>{t('Library settings')}</h2>
      </div>
      <div className={styles.newRow}>
        <label className={styles.field}>
          <span>{t('Site title')}</span>
          <input value={String(form.config_calibre_web_title ?? '')}
            onChange={(e) => set('config_calibre_web_title', e.target.value)} />
        </label>
        <label className={styles.field}>
          <span>{t('Books per page')}</span>
          <input type="number" min={1} value={String(form.config_books_per_page ?? '')}
            onChange={(e) => set('config_books_per_page', e.target.value)} />
        </label>
        <label className={styles.field}>
          <span>{t('Random books shown')}</span>
          <input type="number" min={0} value={String(form.config_random_books ?? '')}
            onChange={(e) => set('config_random_books', e.target.value)} />
        </label>
        <label className={styles.field}>
          <span>{t('Max authors shown')}</span>
          <input type="number" min={0} value={String(form.config_authors_max ?? '')}
            onChange={(e) => set('config_authors_max', e.target.value)} />
        </label>
      </div>
      <div className={styles.newRow}>
        <label className={styles.field}>
          <span>{t('Default theme for new accounts')}</span>
          <select value={String(form.config_theme ?? DEFAULT_THEME)}
            onChange={(e) => set('config_theme', e.target.value)}>
            {THEMES.map((o) => <option key={o.slug} value={o.slug}>{t(o.label)}</option>)}
          </select>
          <p className={styles.fieldHint}>
            {t('Applies to accounts created from now on. Everyone picks their own under Account → Theme.')}
          </p>
        </label>
        <label className={styles.field}>
          <span>{t('Default interface language')}</span>
          <select value={String(form.config_default_locale ?? 'en')}
            onChange={(e) => set('config_default_locale', e.target.value)}>
            {cfg.locales.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
        </label>
        <label className={styles.field}>
          <span>{t('Default book language')}</span>
          <select value={String(form.config_default_language ?? 'all')}
            onChange={(e) => set('config_default_language', e.target.value)}>
            {cfg.languages.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
          </select>
        </label>
        <label className={styles.field}>
          <span>{t('Default UI body font for new users')}</span>
          <select value={String(form.config_default_ui_font_body ?? '')}
            aria-describedby="default-ui-font-help"
            onChange={(e) => set('config_default_ui_font_body', e.target.value)}>
            {UI_BODY_FONTS.map((font) => <option key={font.key || 'default'} value={font.key}>{t(font.label)}</option>)}
          </select>
        </label>
        <label className={styles.field}>
          <span>{t('Default UI display font for new users')}</span>
          <select value={String(form.config_default_ui_font_display ?? '')}
            aria-describedby="default-ui-font-help"
            onChange={(e) => set('config_default_ui_font_display', e.target.value)}>
            {UI_DISPLAY_FONTS.map((font) => <option key={font.key || 'default'} value={font.key}>{t(font.label)}</option>)}
          </select>
          <p id="default-ui-font-help" className={styles.fieldHint}>
            {t('Applies to accounts created from now on. Each user can change these fonts under Account settings.')}
          </p>
        </label>
      </div>
      <div className={styles.field}>
        <label htmlFor="opds-filename-template">{t('OPDS download filename template')}</label>
        <input id="opds-filename-template" ref={filenameInput} value={String(form.config_opds_filename_template ?? '')} maxLength={1024}
          placeholder="{author_sort} - {title} ({id})"
          aria-invalid={filenameError ? true : undefined}
          aria-describedby={`opds-filename-help${filenameError ? ' opds-filename-error' : ''}`}
          onChange={(e) => { set('config_opds_filename_template', e.target.value); setFilenameError(null); }} />
        {filenameError && <p id="opds-filename-error" className={styles.fieldError} role="alert">{filenameError}</p>}
        <p id="opds-filename-help" className={styles.fieldHint}>
          {t('Leave blank to keep the current title and first-author filename. Do not include the file extension.')}
          {' '}{t('Missing metadata becomes empty text. Title and series use their sort names. Slashes become underscores, not folders.')}
        </p>
      </div>
      <details>
        <summary>{t('Filename template fields and examples')}</summary>
        <p><code>{'{author_sort}, {authors}, {id}, {isbn}, {languages}, {last_modified}, {pubdate}, {publisher}, {rating}, {series}, {series_index}, {tags}, {timestamp}, {title}, {#custom_field}'}</code></p>
        <p>{t('First character:')} <code>{'{author_sort[0]}'}</code>.{' '}
          {t('Padded series number:')} <code>{'{series_index:0>3s}'}</code>.</p>
        <p>{t('Example:')} <code>{'{series:|| - }{series_index:0>3s|| - }{title}'}</code></p>
        <p>{t('In KOReader, enable Use server filenames for the OPDS catalog.')}</p>
      </details>
      <div>
        <label className={styles.checkField}>
          <input type="checkbox" checked={form.config_crosspoint_pictures === true}
            aria-describedby="crosspoint-pictures-help"
            onChange={(e) => set('config_crosspoint_pictures', e.target.checked)} />
          <span>{t('Shrink pictures for CrossPoint readers')}</span>
        </label>
        <p id="crosspoint-pictures-help" className={styles.fieldHint}>{t('EPUBs that an Xteink or other CrossPoint reader downloads from the OPDS catalog get grayscale pictures sized for its screen. The text and the files in your library stay as they are.')}</p>
      </div>
      <div>
        <label className={styles.checkField}>
          <input type="checkbox" checked={form.config_author_sort_as_written === true}
            aria-describedby="author-sort-help"
            onChange={(e) => set('config_author_sort_as_written', e.target.checked)} />
          <span>{t('Sort authors by name as written')}</span>
        </label>
        <p id="author-sort-help" className={styles.fieldHint}>{t("Files Jane Austen under J instead of A. Applies when a book is added or edited, and moves that author's other books too.")}</p>
      </div>
      <div>
        <label className={styles.checkField}>
          <input type="checkbox" checked={form.config_ignore_file_sort === true}
            aria-describedby="file-sort-help"
            onChange={(e) => set('config_ignore_file_sort', e.target.checked)} />
          <span>{t('Ignore sort names in imported files')}</span>
        </label>
        <p id="file-sort-help" className={styles.fieldHint}>{t("New books always use this library's sorting, even if the file has its own sort title or author.")}</p>
      </div>
      <div>
        <label className={styles.checkField}>
          <input type="checkbox" checked={form.config_hide_own_ratings === true}
            aria-describedby="own-ratings-help"
            onChange={(e) => set('config_hide_own_ratings', e.target.checked)} />
          <span>{t('Hide personal ratings and reviews on book pages')}</span>
        </label>
        <p id="own-ratings-help" className={styles.fieldHint}>{t('Applies to accounts that have not chosen for themselves. Each reader can turn them back on in their account.')}</p>
      </div>
      <label className={styles.field}>
        <span>{t('Server announcement (shown to all users)')}</span>
        <input value={String(form.config_server_announcement ?? '')}
          onChange={(e) => set('config_server_announcement', e.target.value)} />
      </label>
      <SidebarLinksField links={links} error={linksError}
        onChange={(next) => { setLinks(next); setLinksError(false); }} />
      <div className={styles.field}>
        <label htmlFor="page-count-column">{t('Save fetched page counts in')}</label>
        <select id="page-count-column" value={Number(form.config_page_count_column ?? 0)}
          aria-describedby="page-count-help"
          onChange={(e) => set('config_page_count_column', Number(e.target.value))}>
          <option value={0}>{t('None')}</option>
          {(cfg.page_count_columns ?? []).map((column) => (
            <option key={column.id} value={column.id}>{column.name}</option>
          ))}
        </select>
        <p id="page-count-help" className={styles.fieldHint}>
          {t('Fetching metadata then fills this column. Only custom columns for whole numbers are listed.')}
        </p>
      </div>
      <div className={styles.field}>
        <label htmlFor="upload-tags">{t('Tags for uploaded books')}</label>
        <MetadataTypeahead id="upload-tags" field="tags" multi maxLength={1024}
          value={String(form.config_upload_tags ?? '')} aria-describedby="upload-tags-help"
          onChange={(value) => set('config_upload_tags', value)} />
        <p id="upload-tags-help" className={styles.fieldHint}>
          {t('Added to new books uploaded in the browser. Separate several with commas.')}
        </p>
      </div>
      <div>
        <label className={styles.checkField}>
          <input type="checkbox" checked={form.config_upload_user_tag === true}
            aria-describedby="upload-user-tag-help"
            onChange={(e) => set('config_upload_user_tag', e.target.checked)} />
          <span>{t("Tag uploaded books with the uploader's name")}</span>
        </label>
        <p id="upload-user-tag-help" className={styles.fieldHint}>
          {t('Books uploaded in the browser get the tag user/NAME. Books from the ingest folder do not.')}
        </p>
      </div>
      <div>
        <label className={styles.checkField}>
          <input type="checkbox" checked={form.config_kindle_usb_enabled === true}
            aria-describedby="kindle-usb-help"
            onChange={(e) => set('config_kindle_usb_enabled', e.target.checked)} />
          <span>{t('Enable Kindle USB (experimental)')}</span>
        </label>
        <p id="kindle-usb-help" className={styles.fieldHint}>
          {t('Use Chrome or Edge over HTTPS or on localhost. This lets signed-in readers with download permission manage files on a connected Kindle.')}
        </p>
      </div>
      <div className={styles.newActions}>
        <button type="submit" className={styles.submitBtn} disabled={update.isPending}>
          {update.isPending ? t('Saving…') : t('Save settings')}
        </button>
        <span className={msg ? (msg.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">{msg?.text}</span>
      </div>
    </form>
  );
}

/** Native SMTP / email server settings. Password is write-only: blank = keep
 *  the existing one. (Security-review gated before merge — writes a secret.) */
function MailConfigForm() {
  const t = useT();
  const { data: cfg } = useMailConfig();
  const update = useUpdateMailConfig();
  const sendTest = useSendTestMail();
  const [form, setForm] = useState<Record<string, string | number>>({});
  const [pw, setPw] = useState('');
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    if (!cfg) return;
    setForm({
      mail_server: cfg.mail_server, mail_port: cfg.mail_port, mail_use_ssl: cfg.mail_use_ssl,
      mail_login: cfg.mail_login, mail_from: cfg.mail_from, mail_size_mb: cfg.mail_size_mb,
      mail_filename_template: cfg.mail_filename_template,
      mail_server_type: cfg.mail_server_type,
    });
  }, [cfg]);

  if (!cfg) return null;
  const set = (k: string, v: string | number) => setForm((f) => ({ ...f, [k]: v }));
  // Gmail OAuth is authorised on the classic page only. While it is the server
  // type the SMTP fields are ignored, so say so and offer the way out (#2771).
  const usesGmail = Number(form.mail_server_type ?? 0) !== 0;
  const busy = update.isPending || sendTest.isPending;

  const save = (after?: () => void) => {
    setMsg(null);
    update.mutate({ ...form, ...(pw ? { mail_password: pw } : {}) }, {
      onSuccess: () => {
        setPw('');
        if (after) after(); else setMsg({ ok: true, text: t('Email settings saved.') });
      },
      onError: (err: unknown) => setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') }),
    });
  };
  const onSubmit = (e: React.FormEvent) => { e.preventDefault(); save(); };
  // Same as the classic page's "Save and Send Test Email": test what was just saved.
  const saveAndTest = () => save(() => sendTest.mutate(undefined, {
    onSuccess: (r) => setMsg({ ok: true, text: t('Test email queued for {email}. Check Tasks for the result.', { email: r.email }) }),
    onError: (err: unknown) => setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not send the test email.') }),
  }));

  return (
    <form id="email-settings" className={`${styles.newForm} ${styles.anchorSection}`} onSubmit={onSubmit}>
      <div className={styles.settingsHead} style={{ marginTop: 0 }}>
        <Mail size={18} className={styles.headerIcon} />
        <h2 className={styles.settingsTitle}>{t('Email (SMTP) server')}</h2>
      </div>
      <p className={cfg.mail_configured ? styles.msgOk : styles.msgErr} role="status" data-testid="mail-status">
        {cfg.mail_configured
          ? t('Mail is configured and ready to send.')
          : cfg.mail_server_type !== 0 && !cfg.gmail_authorised
            ? t('Gmail (OAuth) is selected but not authorised, so mail is switched off. Use standard SMTP below, or authorise Gmail in the classic settings.')
            : t('Mail is not configured yet. Enter an SMTP server and save.')}
      </p>
      {usesGmail ? (
        <div className={styles.fieldHint} data-testid="mail-gmail-notice">
          <p>{t('Mail currently sends through Gmail (OAuth), which is set up in the classic settings. The SMTP settings below are not used.')}</p>
          <button type="button" className={styles.submitBtn} onClick={() => set('mail_server_type', 0)}>
            {t('Use standard SMTP instead')}
          </button>
        </div>
      ) : Number(cfg.mail_server_type) !== 0 && (
        <p className={styles.fieldHint} data-testid="mail-smtp-pending">{t('Standard SMTP will be used once you save.')}</p>
      )}
      <div className={styles.newRow}>
        <label className={styles.field}>
          <span>{t('SMTP server')}</span>
          <input value={String(form.mail_server ?? '')} onChange={(e) => set('mail_server', e.target.value)} />
        </label>
        <label className={styles.field}>
          <span>{t('Port')}</span>
          <input type="number" value={String(form.mail_port ?? '')} onChange={(e) => set('mail_port', e.target.value)} />
        </label>
        <label className={styles.field}>
          <span>{t('Encryption')}</span>
          <select value={String(form.mail_use_ssl ?? 0)} onChange={(e) => set('mail_use_ssl', e.target.value)}>
            <option value="0">{t('None')}</option>
            <option value="1">{t('STARTTLS')}</option>
            <option value="2">{t('SSL/TLS')}</option>
          </select>
        </label>
      </div>
      <div className={styles.newRow}>
        <label className={styles.field}>
          <span>{t('Login')}</span>
          <input value={String(form.mail_login ?? '')} onChange={(e) => set('mail_login', e.target.value)} />
        </label>
        <div className={styles.field}>
          <label htmlFor="smtp-password">{cfg.has_password ? t('Password (leave blank to keep)') : t('Password')}</label>
          <PasswordInput id="smtp-password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="new-password" />
        </div>
        <label className={styles.field}>
          <span>{t('From address')}</span>
          <input value={String(form.mail_from ?? '')} onChange={(e) => set('mail_from', e.target.value)} />
        </label>
      </div>
      <div className={styles.newRow}>
        <div className={styles.field}>
          <label htmlFor="mail-filename-template">{t('eReader attachment filename template')}</label>
          <input id="mail-filename-template" value={String(form.mail_filename_template ?? '')} maxLength={1024}
            aria-describedby="mail-filename-help mail-filename-conditional"
            onChange={(e) => set('mail_filename_template', e.target.value)} />
          <p id="mail-filename-help" className={styles.fieldHint}>{t('Leave blank to keep the existing filename. Example: {series} #{series_index} - {title}. Fields include {title}, {authors}, {series} and {series_index}; the file extension is added automatically.')}</p>
          <p id="mail-filename-conditional" className={styles.fieldHint}>{t('Use {series:|(|) }{title} to omit the series prefix when no series is set.')}</p>
        </div>
      </div>
      <div className={styles.newActions}>
        <button type="submit" className={styles.submitBtn} disabled={busy}>
          {update.isPending ? t('Saving…') : t('Save email settings')}
        </button>
        <button type="button" className={styles.submitBtn} disabled={busy} onClick={saveAndTest}
          data-testid="mail-save-and-test">
          {sendTest.isPending ? t('Sending…') : t('Save and send test email')}
        </button>
        <span className={msg ? (msg.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">{msg?.text}</span>
      </div>
    </form>
  );
}

/** Native deep authentication / security config: login type (standard / LDAP /
 *  OAuth), full LDAP + OAuth provider settings, server SSL, reverse-proxy header
 *  login, and remote (magic-link) login. Secrets are write-only — blank keeps the
 *  existing one. Validation is enforced server-side by the shared legacy helpers,
 *  so the error messages here match the legacy form exactly. Changing the login
 *  type / LDAP / OAuth needs a server restart, surfaced as a banner on save.
 *  (Security-review gated before merge — writes auth/secret config.) */
function SecurityConfigForm() {
  const t = useT();
  const { data: cfg } = useSecurityConfig();
  const update = useUpdateSecurityConfig();
  const [f, setF] = useState<SecurityConfig | null>(null);
  const [ldapPw, setLdapPw] = useState('');
  const [oauthSecret, setOauthSecret] = useState('');
  const [providerSecrets, setProviderSecrets] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [reboot, setReboot] = useState(false);

  useEffect(() => { if (cfg) setF(cfg); }, [cfg]);
  if (!f) return null;

  const setTop = <K extends keyof SecurityConfig>(k: K, v: SecurityConfig[K]) =>
    setF((s) => (s ? { ...s, [k]: v } : s));
  const setLdap = (k: keyof SecurityConfig['ldap'], v: string | number | boolean) =>
    setF((s) => (s ? { ...s, ldap: { ...s.ldap, [k]: v } } : s));
  const setOauth = (k: keyof SecurityConfig['oauth'], v: string | boolean) =>
    setF((s) => (s ? { ...s, oauth: { ...s.oauth, [k]: v } } : s));
  const setGen = (k: keyof SecurityConfig['oauth']['generic'], v: string | boolean) =>
    setF((s) => (s ? { ...s, oauth: { ...s.oauth, generic: { ...s.oauth.generic, [k]: v } } } : s));
  const setGenRole = (roleKey: string, v: boolean) =>
    setF((s) => (s ? { ...s, oauth: { ...s.oauth, generic: { ...s.oauth.generic,
      default_roles: { ...s.oauth.generic.default_roles, [roleKey]: v } } } } : s));
  const setProviderClientId = (name: string, v: string) =>
    setF((s) => (s ? { ...s, oauth: { ...s.oauth,
      providers: s.oauth.providers.map((p) => p.name === name ? { ...p, client_id: v } : p) } } : s));
  const setSsl = (k: keyof SecurityConfig['ssl'], v: string | boolean) =>
    setF((s) => (s ? { ...s, ssl: { ...s.ssl, [k]: v } } : s));
  const setRp = (k: keyof SecurityConfig['reverse_proxy'], v: string | boolean) =>
    setF((s) => (s ? { ...s, reverse_proxy: { ...s.reverse_proxy, [k]: v } } : s));

  const onSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setMsg(null);
    const body: SecurityUpdate = {
      login_type: f.login_type,
      remote_login: f.remote_login,
      ssl: { ...f.ssl },
      reverse_proxy: { ...f.reverse_proxy },
      oauth: {
        redirect_host: f.oauth.redirect_host,
        disable_standard_login: f.oauth.disable_standard_login,
        enable_oauth_auto_forward: f.oauth.enable_oauth_auto_forward,
        enable_group_admin_management: f.oauth.enable_group_admin_management,
      },
    };
    if (f.login_type === 1) {
      const { ...ldap } = f.ldap;
      body.ldap = { ...ldap, ...(ldapPw ? { serv_password: ldapPw } : {}) };
    }
    if (f.login_type === 2) {
      body.oauth!.generic = { ...f.oauth.generic, ...(oauthSecret ? { client_secret: oauthSecret } : {}) };
      body.oauth!.providers = f.oauth.providers.map((p) => ({
        name: p.name, client_id: p.client_id,
        ...(providerSecrets[p.name] ? { client_secret: providerSecrets[p.name] } : {}),
      }));
    }
    update.mutate(body, {
      onSuccess: (data) => {
        setMsg({ ok: true, text: [t('Security settings saved.'), data.kept_from_proxy_account
          && t('Your proxy signs you in as “{name}”, who is not an admin, so this browser keeps its current sign-in. Sign out to switch.',
            { name: data.kept_from_proxy_account })].filter(Boolean).join(' ') });
        setLdapPw(''); setOauthSecret(''); setProviderSecrets({});
        setReboot(Boolean(data.reboot_required));
      },
      onError: (err: unknown) => setMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') }),
    });
  };

  return (
    <form id="security-settings" className={`${styles.newForm} ${styles.anchorSection}`} onSubmit={onSubmit}>
      <div className={styles.settingsHead} style={{ marginTop: 0 }}>
        <Lock size={18} className={styles.headerIcon} />
        <h2 className={styles.settingsTitle}>{t('Authentication & security')}</h2>
      </div>

      <div className={styles.newRow}>
        <label className={styles.field}>
          <span>{t('Login method')}</span>
          <select value={String(f.login_type)} onChange={(e) => setTop('login_type', Number(e.target.value))}>
            {f.login_types.map((o) => <option key={o.id} value={o.id}>{t(o.name)}</option>)}
          </select>
        </label>
        <label className={styles.checkField}>
          <input type="checkbox" checked={f.remote_login}
            onChange={(e) => setTop('remote_login', e.target.checked)} />
          <span>{t('Allow remote (magic-link) login')}</span>
        </label>
      </div>

      {f.login_type === 1 && (
        <fieldset className={styles.fieldset}>
          <legend>{t('LDAP')}</legend>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Server host')}</span>
              <input value={f.ldap.provider_url} onChange={(e) => setLdap('provider_url', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Port')}</span>
              <input type="number" value={String(f.ldap.port)} onChange={(e) => setLdap('port', Number(e.target.value))} /></label>
            <label className={styles.field}><span>{t('Encryption')}</span>
              <select value={String(f.ldap.encryption)} onChange={(e) => setLdap('encryption', Number(e.target.value))}>
                {f.ldap_encryption_levels.map((o) => <option key={o.id} value={o.id}>{t(o.name)}</option>)}
              </select></label>
            <label className={styles.field}><span>{t('Authentication')}</span>
              <select value={String(f.ldap.authentication)} onChange={(e) => setLdap('authentication', Number(e.target.value))}>
                {f.ldap_auth_levels.map((o) => <option key={o.id} value={o.id}>{t(o.name)}</option>)}
              </select></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Service account (DN)')}</span>
              <input value={f.ldap.serv_username} onChange={(e) => setLdap('serv_username', e.target.value)} /></label>
            <div className={styles.field}>
              <label htmlFor="ldap-password">{f.ldap.has_password ? t('Service password (leave blank to keep)') : t('Service password')}</label>
              <PasswordInput id="ldap-password" value={ldapPw} autoComplete="new-password" onChange={(e) => setLdapPw(e.target.value)} /></div>
            <label className={styles.field}><span>{t('Base DN')}</span>
              <input value={f.ldap.dn} onChange={(e) => setLdap('dn', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('User object filter')}</span>
              <input value={f.ldap.user_object} onChange={(e) => setLdap('user_object', e.target.value)} placeholder="uid=%s" /></label>
            <label className={styles.field}><span>{t('Member user filter')}</span>
              <input value={f.ldap.member_user_object} onChange={(e) => setLdap('member_user_object', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Group name')}</span>
              <input value={f.ldap.group_name} onChange={(e) => setLdap('group_name', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Group object filter')}</span>
              <input value={f.ldap.group_object_filter} onChange={(e) => setLdap('group_object_filter', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Group members field')}</span>
              <input value={f.ldap.group_members_field} onChange={(e) => setLdap('group_members_field', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('CA certificate path')}</span>
              <input value={f.ldap.cacert_path} onChange={(e) => setLdap('cacert_path', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Certificate path')}</span>
              <input value={f.ldap.cert_path} onChange={(e) => setLdap('cert_path', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Key path')}</span>
              <input value={f.ldap.key_path} onChange={(e) => setLdap('key_path', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.checkField}><input type="checkbox" checked={f.ldap.openldap}
              onChange={(e) => setLdap('openldap', e.target.checked)} /><span>{t('OpenLDAP server')}</span></label>
            <label className={styles.checkField}><input type="checkbox" checked={f.ldap.auto_create_users}
              onChange={(e) => setLdap('auto_create_users', e.target.checked)} /><span>{t('Auto-create users on first login')}</span></label>
          </div>
        </fieldset>
      )}

      {f.login_type === 2 && (
        <fieldset className={styles.fieldset}>
          <legend>{t('OAuth / OpenID Connect')}</legend>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Redirect host (full URL)')}</span>
              <input value={f.oauth.redirect_host} onChange={(e) => setOauth('redirect_host', e.target.value)} placeholder="https://books.example.com" /></label>
            <label className={styles.field}><span>{t('Login button text')}</span>
              <input value={f.oauth.generic.login_button} onChange={(e) => setGen('login_button', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Client ID')}</span>
              <input value={f.oauth.generic.client_id} onChange={(e) => setGen('client_id', e.target.value)} /></label>
            <div className={styles.field}>
              <label htmlFor="oauth-secret">{f.oauth.generic.has_secret ? t('Client secret (leave blank to keep)') : t('Client secret')}</label>
              <PasswordInput id="oauth-secret" value={oauthSecret} autoComplete="new-password" onChange={(e) => setOauthSecret(e.target.value)} /></div>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Metadata URL (OIDC auto-discovery)')}</span>
              <input value={f.oauth.generic.metadata_url} onChange={(e) => setGen('metadata_url', e.target.value)}
                placeholder="https://idp/.well-known/openid-configuration" /></label>
            <label className={styles.field}><span>{t('Issuer / base URL')}</span>
              <input value={f.oauth.generic.base_url} onChange={(e) => setGen('base_url', e.target.value)} /></label>
          </div>
          <p className={styles.settingsHint} style={{ margin: '0 0 8px' }}>
            {t('Set a metadata URL to auto-fill the endpoints below, or enter them manually.')}
          </p>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Authorize URL')}</span>
              <input value={f.oauth.generic.authorize_url} onChange={(e) => setGen('authorize_url', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Token URL')}</span>
              <input value={f.oauth.generic.token_url} onChange={(e) => setGen('token_url', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Userinfo URL')}</span>
              <input value={f.oauth.generic.userinfo_url} onChange={(e) => setGen('userinfo_url', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Scopes')}</span>
              <input value={f.oauth.generic.scope} onChange={(e) => setGen('scope', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Username claim')}</span>
              <input value={f.oauth.generic.username_mapper} onChange={(e) => setGen('username_mapper', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Email claim')}</span>
              <input value={f.oauth.generic.email_mapper} onChange={(e) => setGen('email_mapper', e.target.value)} /></label>
            <label className={styles.field}><span>{t('Admin group')}</span>
              <input value={f.oauth.generic.admin_group} onChange={(e) => setGen('admin_group', e.target.value)} /></label>
          </div>
          <div className={styles.newRow}>
            <label className={styles.field}><span>{t('Group claim')}</span>
              <input value={f.oauth.generic.group_claim} onChange={(e) => setGen('group_claim', e.target.value)} placeholder="groups" /></label>
            <label className={styles.field}><span>{t('Allowed groups (comma-separated)')}</span>
              <input value={f.oauth.generic.allowed_groups} onChange={(e) => setGen('allowed_groups', e.target.value)}
                placeholder="calibre-user, calibre-admin" /></label>
            <label className={styles.checkField}><input type="checkbox" checked={f.oauth.generic.require_group}
              onChange={(e) => setGen('require_group', e.target.checked)} /><span>{t('Require group membership')}</span></label>
          </div>
          <div className={`${styles.newRow} ${styles.oauthDefaultRoles}`} role="group"
            aria-labelledby="generic-oauth-default-roles" data-managed={f.oauth.generic.default_roles_managed}>
            <span id="generic-oauth-default-roles" className={styles.settingsHint} style={{ gridColumn: '1 / -1', margin: 0 }}>
              {f.oauth.generic.default_roles_managed
                ? t('Default roles for new OAuth users (managed by environment variables)')
                : t('Default roles for new OAuth users:')}
            </span>
            {OAUTH_DEFAULT_ROLE_FIELDS.map(({ key, label }) => (
              <label key={key} className={styles.checkField}>
                <input type="checkbox" checked={Boolean(f.oauth.generic.default_roles?.[key])}
                  disabled={f.oauth.generic.default_roles_managed}
                  onChange={(e) => setGenRole(key, e.target.checked)} /><span>{t(label)}</span>
              </label>
            ))}
          </div>
          <div className={styles.newRow}>
            <label className={styles.checkField}><input type="checkbox" checked={f.oauth.disable_standard_login}
              onChange={(e) => setOauth('disable_standard_login', e.target.checked)} /><span>{t('Disable standard password login')}</span></label>
            <label className={styles.checkField}><input type="checkbox" checked={f.oauth.enable_oauth_auto_forward}
              onChange={(e) => setOauth('enable_oauth_auto_forward', e.target.checked)} /><span>{t('Start the only OAuth provider automatically')}</span></label>
            <label className={styles.checkField}><input type="checkbox" checked={f.oauth.enable_group_admin_management}
              onChange={(e) => setOauth('enable_group_admin_management', e.target.checked)} /><span>{t('Manage admin role from OAuth group')}</span></label>
          </div>
          <p className={styles.settingsHint} style={{ margin: '4px 0 0' }}>
            {t('With automatic start on, the login page goes straight to the provider. Add ?local=1 to the login URL to reach the password form, which keeps working as long as standard password login is left enabled.')}
          </p>
          {f.oauth.providers.length > 0 && (
            <>
              <p className={styles.settingsHint} style={{ margin: '4px 0 0' }}>
                {t('Built-in providers (leave blank to disable):')}
              </p>
              {f.oauth.providers.map((p) => (
                <div className={styles.newRow} key={p.name}>
                  <label className={styles.field}><span>{p.name[0].toUpperCase() + p.name.slice(1)} {t('Client ID')}</span>
                    <input value={p.client_id} onChange={(e) => setProviderClientId(p.name, e.target.value)} /></label>
                  <div className={styles.field}>
                    <label htmlFor={`oauth-${p.name}-secret`}>{p.has_secret ? t('Client secret (leave blank to keep)') : t('Client secret')}</label>
                    <PasswordInput id={`oauth-${p.name}-secret`} autoComplete="new-password" value={providerSecrets[p.name] || ''}
                      onChange={(e) => setProviderSecrets((s) => ({ ...s, [p.name]: e.target.value }))} /></div>
                </div>
              ))}
            </>
          )}
        </fieldset>
      )}

      <fieldset className={styles.fieldset}>
        <legend>{t('Server SSL / HTTPS')}</legend>
        <div className={styles.newRow}>
          <label className={styles.checkField}><input type="checkbox" checked={f.ssl.use_https}
            onChange={(e) => setSsl('use_https', e.target.checked)} /><span>{t('Serve over HTTPS')}</span></label>
          <label className={styles.field}><span>{t('Certificate file path')}</span>
            <input value={f.ssl.certfile} onChange={(e) => setSsl('certfile', e.target.value)} /></label>
          <label className={styles.field}><span>{t('Key file path')}</span>
            <input value={f.ssl.keyfile} onChange={(e) => setSsl('keyfile', e.target.value)} /></label>
        </div>
      </fieldset>

      <fieldset className={styles.fieldset}>
        <legend>{t('Reverse-proxy header login')}</legend>
        <div className={styles.newRow}>
          <label className={styles.checkField}><input type="checkbox" checked={f.reverse_proxy.enabled}
            onChange={(e) => setRp('enabled', e.target.checked)} /><span>{t('Trust authentication header')}</span></label>
          <label className={styles.field}><span>{t('Header name')}</span>
            <input value={f.reverse_proxy.header_name} onChange={(e) => setRp('header_name', e.target.value)} placeholder="Remote-User" /></label>
          <label className={styles.checkField}><input type="checkbox" checked={f.reverse_proxy.auto_create_users}
            onChange={(e) => setRp('auto_create_users', e.target.checked)} /><span>{t('Auto-create users')}</span></label>
        </div>
        <div className={styles.newRow}>
          <label className={styles.field}><span>{t('Cloudflare Access team domain')}</span>
            <input value={f.reverse_proxy.access_team_domain} onChange={(e) => setRp('access_team_domain', e.target.value)}
              placeholder="https://yourteam.cloudflareaccess.com" autoComplete="off" /></label>
          <label className={styles.field}><span>{t('Cloudflare Access AUD tag')}</span>
            <input value={f.reverse_proxy.access_aud} onChange={(e) => setRp('access_aud', e.target.value)} autoComplete="off" /></label>
        </div>
        <p className={styles.fieldHint}>{t('Set both to check the signed Cloudflare Access token on every header login; the header must match the email in that token. Leave both empty to trust the header as before. A wrong AUD tag refuses every header login, so keep an admin account with a local password.')}</p>
      </fieldset>

      {reboot && (
        <div className={styles.rebootBanner}>
          <RefreshCw size={15} />
          <span>{t('Saved. Restart the server for the login changes to take effect.')}</span>
        </div>
      )}
      <div className={styles.newActions}>
        <button type="submit" className={styles.submitBtn} disabled={update.isPending}>
          {update.isPending ? t('Saving…') : t('Save security settings')}
        </button>
        <span className={msg ? (msg.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">{msg?.text}</span>
      </div>
    </form>
  );
}
