import { useState, useEffect } from 'react';
import { browserLocale } from '../lib/locale';
import { dateRegions, formatRegionExample } from '../lib/dateFormat';
import { Mail, Globe, KeyRound, Check, CheckCheck, ChevronRight, Smartphone, Trash2, Copy, PenLine, Settings, Highlighter } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'wouter';
import {
  useAccount, useMe, useConfirmNewEmail, useUpdateProfile, useChangePassword,
  useCreateAppPassword, useRevokeAppPassword,
  useKoboTwoWayAnnotations, useUpdateKoboTwoWayAnnotations, useSetKoboTwoWayBook,
  useUpdateLibraryMode,
  useUpdateNamedPreferences,
} from '../lib/queries';
import type { Device } from '../components/DeviceInventory';
import { Avatar } from '../components/Avatar';
import { Button } from '../components/Button';
import { SpinnerCentered } from '../components/Spinner';
import { EmptyState } from '../components/EmptyState';
import { PasswordInput } from '../components/PasswordInput';
import { PasswordPolicyHint } from '../components/PasswordPolicyHint';
import { passwordRequirementsText } from '../lib/passwordPolicy';
import { ApiError } from '../lib/api';
import { apiGet, apiUrl } from '../lib/api';
import { relativeWhen } from '../lib/relativeTime';
import { UI_BODY_FONTS, UI_DISPLAY_FONTS } from '../lib/fonts';
import { THEMES, resolveTheme } from '../lib/themes';
import { HardcoverKeyCard } from '../components/HardcoverKeyCard';
import { useT } from '../lib/i18n';
import { authorityLabel, authorityTone, opaqueLabel } from '../lib/koboTwoWay';
import { shelfMarkAudience } from '../lib/ereaderWording';
import { SPA_ROUTES } from '../lib/routes';
import { NewBooksChoice } from '../components/NewBooksChoice';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import styles from './Account.module.css';
import { useAnnouncer } from '../lib/a11y/announcer';

const ROLE_LABELS: Record<string, string> = {
  admin: 'Admin', upload: 'Upload', edit: 'Edit metadata', download: 'Download',
  delete_books: 'Delete books', edit_shelfs: 'Edit public shelves', viewer: 'Viewer',
  passwd: 'Change password',
};

/* Static tone → class map (CSS-module friendly; a computed key would defeat
 * grep-ability and dead-class checks). */
const STATE_TONE_CLASS: Record<string, string> = {
  muted: styles.stateMuted,
  info: styles.stateInfo,
  ok: styles.stateOk,
  warn: styles.stateWarn,
};

export function Account() {
  const t = useT();
  const announce = useAnnouncer();
  const { data: account, isLoading, error } = useAccount();
  const me = useMe().data;
  const avatar = me?.avatar;
  const updateProfile = useUpdateProfile();
  const confirmNewEmail = useConfirmNewEmail();
  const changePassword = useChangePassword();
  const createAppPw = useCreateAppPassword();
  const revokeAppPw = useRevokeAppPassword();
  const devices = useQuery<{ devices: Device[] }>({
    queryKey: ['annotation-devices'], queryFn: () => apiGet('/api/annotations/devices?active=true'),
  });
  const updateLibraryMode = useUpdateLibraryMode();
  const updateNamedPreferences = useUpdateNamedPreferences();
  const [libraryModeError, setLibraryModeError] = useState('');

  // Kobo two-way annotation sync (Stage 0 — a preference surface over a
  // feature that is still inert; nothing here makes a book sync).
  const twoWay = useKoboTwoWayAnnotations({
    enabled: !!me && !me.role?.anonymous && !!me.features?.kobo_two_way_annotations,
  });
  const updateTwoWay = useUpdateKoboTwoWayAnnotations();
  const setTwoWayBook = useSetKoboTwoWayBook();
  const [twoWayMsg, setTwoWayMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [twoWayBookMsg, setTwoWayBookMsg] = useState<{ ok: boolean; text: string } | null>(null);

  // Profile form
  const [email, setEmail] = useState('');
  const [emailCode, setEmailCode] = useState('');
  const [emailCodeMsg, setEmailCodeMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [kindleMail, setKindleMail] = useState('');
  const [kindleSubject, setKindleSubject] = useState('');
  const [mailBody, setMailBody] = useState('');
  const [koboSync, setKoboSync] = useState(false);
  const [opdsSync, setOpdsSync] = useState(false);
  const [opdsNewestFirst, setOpdsNewestFirst] = useState(false);
  const [locale, setLocale] = useState('');
  const [defaultLanguage, setDefaultLanguage] = useState('');
  const [uiFontBody, setUiFontBody] = useState('');
  const [uiFontDisplay, setUiFontDisplay] = useState('');
  const [dateRegion, setDateRegion] = useState('');
  const [theme, setTheme] = useState('dark');
  const [profileMsg, setProfileMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [themeMsg, setThemeMsg] = useState<{ ok: boolean; text: string } | null>(null);

  // App passwords
  const [appPwLabel, setAppPwLabel] = useState('');
  const [newToken, setNewToken] = useState<{ label: string; token: string } | null>(null);
  const [appPwMsg, setAppPwMsg] = useState<{ ok: boolean; text: string } | null>(null);

  // Password form
  const [currentPw, setCurrentPw] = useState('');
  const [newPw, setNewPw] = useState('');
  const [confirmPw, setConfirmPw] = useState('');
  const [pwMsg, setPwMsg] = useState<{ ok: boolean; text: string } | null>(null);

  // Seed the profile form once the account loads.
  useEffect(() => {
    if (!account) return;
    setEmail(account.email);
    setKindleMail(account.kindle_mail);
    setKindleSubject(account.kindle_mail_subject);
    setMailBody(account.mail_body_text ?? '');
    setKoboSync(account.kobo_only_shelves_sync);
    setOpdsSync(account.opds_only_shelves_sync);
    setOpdsNewestFirst(account.opds_shelves_newest_first);
    setLocale(account.locale);
    setDefaultLanguage(account.default_language);
    setTheme(account.theme || 'dark');
    setUiFontBody(account.ui_font_body || '');
    setUiFontDisplay(account.ui_font_display || '');
    setDateRegion(account.date_region || '');
  }, [account]);

  // The browser's own jump to #password comes before the form is there.
  const loaded = !!account;
  useEffect(() => {
    if (!loaded || window.location.hash !== '#password') return undefined;
    const frame = requestAnimationFrame(() => {
      document.getElementById('password')?.scrollIntoView();
      document.getElementById('acc-cur')?.focus({ preventScroll: true });
    });
    return () => cancelAnimationFrame(frame);
  }, [loaded]);

  // Intl names the countries in the interface language, so they need no translation strings.
  const regions = dateRegions(document.documentElement.lang);
  const regionNames = new Intl.DisplayNames([browserLocale(document.documentElement.lang) ?? 'en'], { type: 'region' });

  const layout = { width: 'text', title: t('Account'), icon: PAGE_ICONS.account } as const;
  if (isLoading) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;
  if (error || !account) {
    return (
      <PageLayout {...layout}>
        <EmptyState message={error instanceof Error ? error.message : t('Could not load your account.')} />
      </PageLayout>
    );
  }

  const onSaveProfile = (e: React.FormEvent) => {
    e.preventDefault();
    setProfileMsg(null);
    updateProfile.mutate(
      {
        email, kindle_mail: kindleMail, kindle_mail_subject: kindleSubject,
        ...(account.mail_body_text !== null ? { mail_body_text: mailBody } : {}),
        kobo_only_shelves_sync: koboSync, opds_only_shelves_sync: opdsSync,
        opds_shelves_newest_first: opdsNewestFirst,
        locale, default_language: defaultLanguage,
        ui_font_body: uiFontBody, ui_font_display: uiFontDisplay,
        date_region: dateRegion,
      },
      {
        onSuccess: (saved) => {
          setEmailCode('');
          setEmailCodeMsg(null);
          // A new address waits for its code: go to the field that explains it.
          if (saved.email_to_confirm && email !== saved.email) {
            requestAnimationFrame(() => document.getElementById('acc-email-code')?.focus());
          } else {
            setProfileMsg({ ok: true, text: t('Profile saved.') });
          }
        },
        onError: (err) =>
          setProfileMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') }),
      },
    );
  };

  const onConfirmEmail = () => {
    if (!emailCode.trim() || confirmNewEmail.isPending) return;
    setEmailCodeMsg(null);
    confirmNewEmail.mutate(emailCode, {
      onSuccess: () => {
        setEmailCode('');
        setProfileMsg(null);
        setEmailCodeMsg({ ok: true, text: t('Your new email address is confirmed.') });
      },
      onError: (err) =>
        setEmailCodeMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') }),
    });
  };

  const onThemeChange = (slug: string) => {
    const previousTheme = theme;
    setThemeMsg(null);
    setTheme(slug);
    document.documentElement.setAttribute('data-theme', resolveTheme(slug));
    localStorage.setItem('cwng.theme', slug);
    updateProfile.mutate(
      { theme: slug },
      {
        onSuccess: () => setThemeMsg({ ok: true, text: t('Theme saved.') }),
        onError: () => {
          // The server-side User.theme value is the source of truth. Keep the
          // live preview optimistic, but never leave an unsaved palette active.
          setTheme(previousTheme);
          document.documentElement.setAttribute('data-theme', resolveTheme(previousTheme));
          localStorage.setItem('cwng.theme', previousTheme);
          setThemeMsg({ ok: false, text: t('Could not save theme.') });
        },
      },
    );
  };

  const onCreateAppPw = (e: React.FormEvent) => {
    e.preventDefault();
    setAppPwMsg(null);
    setNewToken(null);
    createAppPw.mutate(appPwLabel.trim(), {
      onSuccess: (r) => { setNewToken({ label: r.label, token: r.token }); setAppPwLabel(''); },
      onError: (err) =>
        setAppPwMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not create.') }),
    });
  };

  const onChangePassword = (e: React.FormEvent) => {
    e.preventDefault();
    setPwMsg(null);
    if (newPw !== confirmPw) {
      setPwMsg({ ok: false, text: t('New passwords do not match.') });
      return;
    }
    changePassword.mutate(
      { current_password: currentPw, new_password: newPw },
      {
        onSuccess: () => {
          setPwMsg({ ok: true, text: t('Password changed.') });
          setCurrentPw('');
          setNewPw('');
          setConfirmPw('');
        },
        onError: (err) =>
          setPwMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not change password.') }),
      },
    );
  };

  const activeRoles = Object.entries(account.role).filter(([, v]) => v);
  const hasPassword = account.has_password !== false;
  const selectedTheme = THEMES.find((o) => o.slug === theme);
  const showOriginalFilename = me?.preferences?.show_original_filename !== false;

  /* Non-optimistic on purpose: this preference guards a feature that can
   * destroy device-side annotations once it goes live, so the control shows
   * the SERVER state and snaps back on failure rather than pretending. */
  const onTwoWaySave = (patch: { enabled?: boolean; scope?: 'all' | 'selected' }) => {
    setTwoWayMsg(null);
    updateTwoWay.mutate(patch, {
      onSuccess: () => setTwoWayMsg({ ok: true, text: t('Highlight restore setting saved.') }),
      onError: (err) =>
        setTwoWayMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') }),
    });
  };

  const onTwoWayBookToggle = (bookId: number, enabled: boolean) => {
    setTwoWayBookMsg(null);
    setTwoWayBook.mutate({ book_id: bookId, enabled }, {
      onError: (err) =>
        setTwoWayBookMsg({ ok: false, text: err instanceof ApiError ? err.message : t('Could not save.') }),
    });
  };

  const chooseAutoAdd = (enabled: boolean) => {
    setLibraryModeError('');
    updateLibraryMode.mutate({ auto_add_new_books: enabled }, {
      onSuccess: () => announce(enabled
        ? t('New books will be added to your library.') : t('New books are no longer added to your library.')),
      onError: (err) => setLibraryModeError(err instanceof ApiError ? err.message : t('Could not save.')),
    });
  };

  const chooseLibraryMode = (mode: 'monolibrary' | 'personal_library') => {
    if (mode === account.library_mode || updateLibraryMode.isPending) return;
    const confirmText = mode === 'monolibrary'
      ? t('Show the global library again? Your selection is kept exactly as you left it — switch back any time and it is still there. At its next update, your e-reader syncs the global library.')
      : account.my_library_seeded
        ? t('Switch back to My Library? Your library goes back to the books you had chosen — nothing was lost while you saw everything. At its next update, your e-reader returns to your selection.')
        : t('Start My Library? It begins as everything you can see now, so nothing changes until you remove books yourself. Your e-reader keeps the same books at its next update.');
    if (!window.confirm(confirmText)) return;
    setLibraryModeError('');
    updateLibraryMode.mutate({ mode }, {
      onSuccess: () => announce(t(mode === 'monolibrary'
        ? 'You now see the global library.' : 'Your library now shows your selection.')),
      onError: (err) => setLibraryModeError(err instanceof ApiError ? err.message : t('Could not save.')),
    });
  };

  return (
    <PageLayout {...layout}>
      {/* Identity */}
      <section className={styles.card}>
        <div className={styles.identity}>
          <Avatar src={avatar} size={48} className={styles.avatar} />
          <div>
            <p className={styles.name}>{account.name}</p>
            <div className={styles.roles}>
              {activeRoles.map(([key]) => (
                <span key={key} className={styles.roleBadge}>{t(ROLE_LABELS[key] ?? key)}</span>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* Profile */}
      <form className={styles.card} onSubmit={onSaveProfile}>
        <h2 className={styles.cardTitle}><Mail size={16} aria-hidden="true" focusable={false} /> {t('Profile')}</h2>

        <div className={styles.field}>
          <label className={styles.label} htmlFor="acc-email">{t('Email')}</label>
          <input id="acc-email" type="email" className={styles.input}
            value={email} onChange={(e) => setEmail(e.target.value)} />
          {account.email_to_confirm && (
            <>
              <p id="acc-email-code-hint" className={styles.emailCodeHint}>
                {t('We sent a code to {email}. Enter it here to change your email address.', { email: account.email_to_confirm })}
              </p>
              {/* Inside the profile form, so Enter must not save the profile. */}
              <div className={styles.emailCodeRow}>
                <input id="acc-email-code" type="text" inputMode="numeric" autoComplete="one-time-code"
                  className={styles.input} maxLength={20} value={emailCode}
                  aria-label={t('Confirmation code')} aria-describedby="acc-email-code-hint"
                  placeholder={t('Confirmation code')}
                  onChange={(e) => setEmailCode(e.target.value)}
                  onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); onConfirmEmail(); } }} />
                <Button type="button" onClick={onConfirmEmail}
                  disabled={confirmNewEmail.isPending || !emailCode.trim()}>{t('Confirm address')}</Button>
              </div>
            </>
          )}
          <span className={emailCodeMsg ? (emailCodeMsg.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">
            {emailCodeMsg?.text}
          </span>
        </div>

        <div className={styles.row}>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-kindle">{t('Send-to-eReader email')}</label>
            <input id="acc-kindle" type="text" className={styles.input}
              value={kindleMail} onChange={(e) => setKindleMail(e.target.value)}
              placeholder="kindle@kindle.com" />
          </div>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-ksubj">{t('eReader email subject')}</label>
            <input id="acc-ksubj" type="text" className={styles.input}
              value={kindleSubject} onChange={(e) => setKindleSubject(e.target.value)}
              placeholder="(default)" />
          </div>
        </div>

        {account.mail_body_text !== null && (
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-mail-body">{t('Email Message Body')}</label>
            <textarea
              id="acc-mail-body"
              className={styles.input}
              rows={4}
              maxLength={1000}
              value={mailBody}
              onChange={(e) => setMailBody(e.target.value)}
              placeholder={t('This Email has been sent via Calibre-Web NextGen.')}
            />
          </div>
        )}

        <div className={styles.field}>
          <label className={styles.toggle}>
            <input type="checkbox" aria-describedby="acc-kobo-sync-help" checked={koboSync} onChange={(e) => setKoboSync(e.target.checked)} />
            {shelfMarkAudience(me?.features) === 'ereader'
              ? t('Sync only selected shelves to e-readers (Kobo and KOReader)')
              : t('Sync only selected shelves to Kobo')}
          </label>
          <p id="acc-kobo-sync-help" className={styles.hint}>
            {t('New accounts sync only selected shelves. If no books arrive, add books to a shelf and enable its e-reader sync mark. Uncheck this to sync your whole library.')}
          </p>
          <label className={styles.toggle}>
            <input type="checkbox" checked={opdsSync} onChange={(e) => setOpdsSync(e.target.checked)} />
            {t('Expose only selected shelves over OPDS')}
          </label>
          <label className={styles.toggle}>
            <input type="checkbox" aria-describedby="acc-opds-sort-help" checked={opdsNewestFirst} onChange={(e) => setOpdsNewestFirst(e.target.checked)} />
            {t('List the newest books first in OPDS shelves')}
          </label>
          <p id="acc-opds-sort-help" className={styles.hint}>{t('This helps KOReader’s OPDS sync find new books.')}</p>
        </div>

        <div className={styles.row}>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-locale"><Globe size={13} aria-hidden="true" focusable={false} /> {t('Interface language')}</label>
            <select id="acc-locale" className={styles.input}
              value={locale} onChange={(e) => setLocale(e.target.value)}>
              {account.locales.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </div>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-lang">{t('Show books in language')}</label>
            <select id="acc-lang" className={styles.input}
              value={defaultLanguage} onChange={(e) => setDefaultLanguage(e.target.value)}>
              {account.languages.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
            </select>
          </div>
        </div>

        {regions.length > 0 && <div className={styles.field}>
          <label className={styles.label} htmlFor="acc-date-region">{t('Date and time region')}</label>
          <select id="acc-date-region" className={styles.input}
            value={dateRegion} onChange={(e) => setDateRegion(e.target.value)}>
            <option value="">{`${t('Automatic')} (${formatRegionExample('')})`}</option>
            {regions.map((code) => <option key={code} value={code}>{`${regionNames.of(code)} (${formatRegionExample(code)})`}</option>)}
          </select>
        </div>}

        <div className={styles.field}>
          <label className={styles.label} htmlFor="acc-theme">{t('Theme')}</label>
          <select id="acc-theme" className={styles.input}
            disabled={updateProfile.isPending}
            value={theme} onChange={(e) => onThemeChange(e.target.value)}>
            {THEMES.map((o) => <option key={o.slug} value={o.slug}>{t(o.label)}</option>)}
          </select>
          {selectedTheme?.hint && (
            <p className={styles.hint}>{t(selectedTheme.hint)}</p>
          )}
          <span
            id="acc-theme-msg"
            className={themeMsg ? (themeMsg.ok ? styles.msgOk : styles.msgErr) : undefined}
            role="status"
          >
            {themeMsg?.text}
          </span>
        </div>

        {/* #701 — per-user UI fonts. Each option previews in its own family
            (honoured by Firefox/Safari; Chrome shows the label plainly). */}
        <div className={styles.row}>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-font-body">{t('UI body font')}</label>
            <select id="acc-font-body" className={styles.input}
              style={{ fontFamily: uiFontBody ? UI_BODY_FONTS.find((f) => f.key === uiFontBody)?.stack : undefined }}
              value={uiFontBody} onChange={(e) => setUiFontBody(e.target.value)}>
              {UI_BODY_FONTS.map((f) => (
                <option key={f.key || 'default'} value={f.key}
                  style={{ fontFamily: f.stack || undefined }}>{t(f.label)}</option>
              ))}
            </select>
          </div>
          <div className={styles.field}>
            <label className={styles.label} htmlFor="acc-font-display">{t('UI display font')}</label>
            <select id="acc-font-display" className={styles.input}
              style={{ fontFamily: uiFontDisplay ? UI_DISPLAY_FONTS.find((f) => f.key === uiFontDisplay)?.stack : undefined }}
              value={uiFontDisplay} onChange={(e) => setUiFontDisplay(e.target.value)}>
              {UI_DISPLAY_FONTS.map((f) => (
                <option key={f.key || 'default'} value={f.key}
                  style={{ fontFamily: f.stack || undefined }}>{t(f.label)}</option>
              ))}
            </select>
          </div>
        </div>

        <div className={styles.actions}>
          <Button type="submit" disabled={updateProfile.isPending}>
            <Check size={16} aria-hidden="true" focusable={false} /> {t('Save profile')}
          </Button>
          {/* Persistent live region so the save result is announced (SC 4.1.3). */}
          <span
            className={profileMsg ? (profileMsg.ok ? styles.msgOk : styles.msgErr) : undefined}
            role="status"
          >
            {profileMsg?.text}
          </span>
        </div>
      </form>

      <section className={styles.card} aria-labelledby="account-ereaders-title">
        <h2 id="account-ereaders-title" className={styles.cardTitle}><Smartphone size={16} aria-hidden="true" focusable={false} /> {t('Devices and browsers')}</h2>
        {devices.isLoading ? (
          <p className={styles.muted} role="status">{t('Loading devices and browsers…')}</p>
        ) : devices.isError ? (
          <>
            <p className={styles.muted} role="alert">{t('Could not load devices and browsers.')}</p>
            <button type="button" className={styles.retryButton} disabled={devices.isFetching}
              onClick={() => void devices.refetch()}>{t('Try again')}</button>
          </>
        ) : devices.data?.devices.length ? (
          <ul className={styles.sourceList} role="list">
            {devices.data!.devices.map((device) => (
              <li key={device.public_id} className={styles.sourceRow}>
                {device.type === 'webreader'
                  ? <Globe size={18} aria-hidden="true" focusable={false} className={styles.sourceIcon} />
                  : <Smartphone size={18} aria-hidden="true" focusable={false} className={styles.sourceIcon} />}
                <p className={styles.sourceLine}>
                  <Link className={styles.sourceLink} href={`/account/devices/${device.public_id}`}>
                    {device.type === 'webreader' && device.label === 'Browser' ? t('Browser') : device.label}</Link>
                  <span>{t('Last seen {when}', { when: relativeWhen(device.last_seen) })}</span>
                </p>
                <ChevronRight size={18} aria-hidden="true" focusable={false} className={styles.sourceMore} />
              </li>
            ))}
          </ul>
        ) : (
          <>
            <p className={styles.muted}>{t('No devices or browser reading data yet.')}</p>
            <p className={styles.hint}>{t('Devices appear after their first sync. Browser appears after saving reading progress or annotations.')}</p>
          </>
        )}
        <div className={styles.deviceActions}>
          <Link href="/account/devices" className={styles.manageLink}>
            {t('Manage devices and browsers')}
            <ChevronRight size={16} aria-hidden="true" focusable={false} />
          </Link>
          <Link href="/account/devices#kobo-pairing" className={styles.pairLink}>
            {t('Pair a Kobo or KOReader')}
          </Link>
        </div>
      </section>

      {(me?.role?.admin || me?.features?.reader_notifications) && (
        <section className={styles.card} aria-labelledby="notifications-title">
          <h2 id="notifications-title" className={styles.cardTitle}>
            <PAGE_ICONS.notifications size={16} aria-hidden="true" focusable={false} /> {t('Notifications')}
          </h2>
          <p className={styles.hint}>{t('Hear from your library when something happens, on your phone or in another program.')}</p>
          <div className={styles.deviceActions}>
            <Link href={SPA_ROUTES.notifications} className={styles.pairLink}>{t('Set up notifications')}</Link>
          </div>
        </section>
      )}

      <section className={styles.card} aria-labelledby="library-contents-title">
        <fieldset className={styles.scopeGroup}>
          <legend id="library-contents-title" className={styles.cardTitle}>{t('Library contents')}</legend>
          {account.can_switch_library_mode ? (
            <>
              <label className={styles.scopeOption}>
                <input type="radio" name="library-mode" value="monolibrary"
                  checked={account.library_mode === 'monolibrary'} disabled={updateLibraryMode.isPending}
                  onChange={() => chooseLibraryMode('monolibrary')} />
                <span className={styles.scopeText}><strong>{t('The global library')}</strong>
                  <small>{t('Everything on the server, including every new book added to it.')}</small></span>
              </label>
              <label className={styles.scopeOption}>
                <input type="radio" name="library-mode" value="personal_library"
                  checked={account.library_mode === 'personal_library'} disabled={updateLibraryMode.isPending}
                  onChange={() => chooseLibraryMode('personal_library')} />
                <span className={styles.scopeText}><strong>{t('My Library')}</strong>
                  <small>{t('Only the books you choose. Add them from the global library; remove them any time.')}</small></span>
              </label>
              {account.library_mode === 'personal_library' && (
                <NewBooksChoice autoAdd={account.auto_add_new_books} rule={account.library_rule}
                  rulePage={SPA_ROUTES.libraryRule} disabled={updateLibraryMode.isPending} onChoose={chooseAutoAdd}
                  everyBookHint={t('Each book added to the server from now on joins your library too. Books you remove stay removed.')} />
              )}
            </>
          ) : <p className={styles.muted}>{t('Your library contents are managed by an administrator.')}</p>}
        </fieldset>
        <span className={libraryModeError ? styles.msgErr : undefined} role="alert">{libraryModeError}</span>
      </section>

      <section className={styles.card} aria-labelledby="book-details-title">
        <fieldset className={styles.scopeGroup}>
          <legend id="book-details-title" className={styles.cardTitle}>{t('Book details')}</legend>
          <label className={styles.scopeOption}>
            <input type="checkbox" checked={showOriginalFilename}
              disabled={updateNamedPreferences.isPending}
              onChange={(event) => updateNamedPreferences.mutate({
                show_original_filename: event.currentTarget.checked,
              })} />
            <span className={styles.scopeText}><strong>{t('Show original filename')}</strong>
              <small>{t('Keep the imported file name visible on book detail pages.')}</small></span>
          </label>
          {updateNamedPreferences.isError && (
            <p className={styles.msgErr} role="alert">{t('Could not save.')}</p>
          )}
          <label className={styles.scopeOption}>
            <input type="checkbox" checked={me?.preferences?.show_library_rating !== false}
              disabled={updateNamedPreferences.isPending}
              onChange={event => updateNamedPreferences.mutate({ show_library_rating: event.currentTarget.checked })} />
            <span className={styles.scopeText}><strong>{t('Show library rating')}</strong>
              <small>{t('Show the score stored in Calibre.')}</small></span>
          </label>
          <label className={styles.scopeOption}>
            <input type="checkbox" checked={me?.preferences?.show_personal_rating_and_review !== false}
              disabled={updateNamedPreferences.isPending}
              onChange={event => updateNamedPreferences.mutate({ show_personal_rating_and_review: event.currentTarget.checked })} />
            <span className={styles.scopeText}><strong>{t('Show my rating and review on book pages')}</strong>
              <small>{t('Hiding these sections keeps your saved ratings, reviews and sharing settings intact.')}</small></span>
          </label>
          <label className={styles.scopeOption}>
            <input type="checkbox" checked={me?.preferences?.share_book_ratings === true}
              disabled={updateNamedPreferences.isPending}
              onChange={event => updateNamedPreferences.mutate({ share_book_ratings: event.currentTarget.checked })} />
            <span className={styles.scopeText}><strong>{t('Share my ratings in the household average')}</strong>
              <small>{t('Off by default. Only opted-in ratings count, and names are never shown. If you are the only person sharing a rating for a book, the average is your score.')}</small></span>
          </label>
        </fieldset>
      </section>

      {/* Kobo two-way annotation sync — Stage 0 (BETA). Both server gates stay
          off; this card reads/writes the user's preference and shows observed
          per-book state. It never starts a sync. */}
      {twoWay.data && (
        <section className={styles.card} aria-labelledby="kobo-two-way-title">
          <h2 id="kobo-two-way-title" className={styles.cardTitle}>
            <PenLine size={16} aria-hidden="true" focusable={false} /> {t('Kobo highlight restore')}
            <span className={styles.betaPill}>{t('Beta')}</span>
          </h2>

          {!twoWay.data.kobo_available ? (
            <p className={styles.hint}>
              {t('Set up Kobo sync first — then this preference becomes available.')}
            </p>
          ) : (
            <>
              <label className={styles.toggle}>
                <input
                  type="checkbox"
                  checked={twoWay.data.enabled}
                  disabled={updateTwoWay.isPending}
                  onChange={(e) => onTwoWaySave({ enabled: e.target.checked })}
                />
                {t('Give each Kobo its own highlights back')}
              </label>
              <p className={styles.hint}>
                {t('Off by default. When this is on, a Kobo that loses a book’s highlights, for example because you downloaded the book again, gets them back. Each Kobo only gets the highlights made on it. You see the highlights from all your devices together on the book’s highlights page and in the web reader.')}
              </p>
              {!twoWay.data.instance_enabled && (
                <p className={styles.hint}>
                  {t('This is still off for the whole server. An administrator can allow it in the classic server settings.')}
                </p>
              )}
              {twoWay.data.emergency_disabled && (
                <p className={styles.hint}>
                  {t('This feature is currently disabled at server level.')}
                </p>
              )}

              <fieldset className={styles.scopeGroup}>
                <legend className={styles.label}>{t('Which books sync?')}</legend>
                {/* The two options must be distinguishable by SYMBOL, not by
                    wording alone: multi-check = every book, single check =
                    picked books. */}
                <label className={styles.scopeOption}>
                  <input
                    type="radio"
                    name="kobo-two-way-scope"
                    checked={twoWay.data.scope === 'all'}
                    disabled={updateTwoWay.isPending}
                    onChange={() => onTwoWaySave({ scope: 'all' })}
                  />
                  <CheckCheck size={18} aria-hidden="true" focusable={false} className={styles.scopeIcon} />
                  <span className={styles.scopeText}>
                    <strong>{t('All books')}</strong>
                    <small>{t('Every book syncs as it becomes ready. You can exclude individual books below.')}</small>
                  </span>
                </label>
                <label className={styles.scopeOption}>
                  <input
                    type="radio"
                    name="kobo-two-way-scope"
                    checked={twoWay.data.scope === 'selected'}
                    disabled={updateTwoWay.isPending}
                    onChange={() => onTwoWaySave({ scope: 'selected' })}
                  />
                  <Check size={18} aria-hidden="true" focusable={false} className={styles.scopeIcon} />
                  <span className={styles.scopeText}>
                    <strong>{t('Selected books')}</strong>
                    <small>{t('Only the books you pick below sync. Switching here starts from none picked — you choose each book yourself.')}</small>
                  </span>
                </label>
              </fieldset>
              <span
                className={twoWayMsg ? (twoWayMsg.ok ? styles.msgOk : styles.msgErr) : undefined}
                role="status"
              >
                {twoWayMsg?.text}
              </span>

              <p className={styles.hint}>
                {t('Opting in does not sync a book straight away. Each book is set up and checked first — its real state is shown here.')}
              </p>
              {twoWay.data.books.length > 0 ? (
                <ul className={styles.twoWayBooks} role="list">
                  {twoWay.data.books.map((b) => (
                    <li key={b.book_id} className={styles.twoWayBook}>
                      <div className={styles.twoWayBookMain}>
                        <Link href={`/book/${b.book_id}/annotations`} className={styles.twoWayBookTitle}>
                          {b.title ?? t('Book {id}', { id: b.book_id })}
                        </Link>
                        <span className={STATE_TONE_CLASS[authorityTone(b)]}>
                          {authorityLabel(t, b, twoWay.data.scope)}
                        </span>
                        {opaqueLabel(t, b) && (
                          <span className={styles.stateWarn}>{opaqueLabel(t, b)}</span>
                        )}
                        {b.authority_status === 'quarantined' && b.quarantine_reason && (
                          <span className={styles.twoWayReason}>{b.quarantine_reason}</span>
                        )}
                      </div>
                      {b.can_toggle && (
                        <label className={styles.toggle}>
                          <input
                            type="checkbox"
                            checked={b.enabled}
                            disabled={setTwoWayBook.isPending}
                            onChange={(e) => onTwoWayBookToggle(b.book_id, e.target.checked)}
                          />
                          {twoWay.data.scope === 'selected' ? t('Picked') : t('Included')}
                        </label>
                      )}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className={styles.muted}>{t('No books are ready yet — they appear here as they become ready.')}</p>
              )}
              <span
                className={twoWayBookMsg ? (twoWayBookMsg.ok ? styles.msgOk : styles.msgErr) : undefined}
                role="status"
              >
                {twoWayBookMsg?.text}
              </span>
            </>
          )}
        </section>
      )}

      {/* Password */}
      {account.can_change_password && (
        <form id="password" className={styles.card} onSubmit={onChangePassword}>
          <h2 className={styles.cardTitle}><KeyRound size={16} aria-hidden="true" focusable={false} /> {t('Change password')}</h2>

          {/* An account created by reverse-proxy login has no password to
            * confirm yet (#2572); it sets its first one here. */}
          {hasPassword ? (
            <div className={styles.field}>
              <label className={styles.label} htmlFor="acc-cur">{t('Current password')}</label>
              <PasswordInput id="acc-cur" autoComplete="current-password" className={styles.input}
                value={currentPw} onChange={(e) => setCurrentPw(e.target.value)} />
            </div>
          ) : (
            <p className={styles.hint}>{t('Your account has no password yet. Set one to sign in from e-reader apps and OPDS clients.')}</p>
          )}
          <div className={styles.row}>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="acc-new">{t('New password')}</label>
              <PasswordInput id="acc-new" autoComplete="new-password" className={styles.input}
                value={newPw} onChange={(e) => setNewPw(e.target.value)}
                aria-invalid={pwMsg && !pwMsg.ok ? true : undefined}
                aria-describedby={[
                  passwordRequirementsText(account.password_policy, t) ? 'acc-pw-rules' : '',
                  pwMsg && !pwMsg.ok ? 'acc-pw-msg' : '',
                ].filter(Boolean).join(' ') || undefined} />
              <PasswordPolicyHint policy={account.password_policy} id="acc-pw-rules" />
            </div>
            <div className={styles.field}>
              <label className={styles.label} htmlFor="acc-confirm">{t('Confirm new password')}</label>
              <PasswordInput id="acc-confirm" autoComplete="new-password" className={styles.input}
                value={confirmPw} onChange={(e) => setConfirmPw(e.target.value)}
                aria-invalid={pwMsg && !pwMsg.ok ? true : undefined}
                aria-describedby={pwMsg && !pwMsg.ok ? 'acc-pw-msg' : undefined} />
            </div>
          </div>

          <div className={styles.actions}>
            <Button type="submit" variant="ghost"
              disabled={changePassword.isPending || (hasPassword && !currentPw) || !newPw}>
              <KeyRound size={15} aria-hidden="true" focusable={false} /> {t('Update password')}
            </Button>
            <span
              id="acc-pw-msg"
              className={pwMsg ? (pwMsg.ok ? styles.msgOk : styles.msgErr) : undefined}
              role="status"
            >
              {pwMsg?.text}
            </span>
          </div>
        </form>
      )}

      {account.hardcover && <HardcoverKeyCard state={account.hardcover} />}

      <section className={styles.card} aria-labelledby="highlights-export-title">
        <h2 id="highlights-export-title" className={styles.cardTitle}>
          <Highlighter size={16} aria-hidden="true" focusable={false} /> {t('Highlights and notes')}
        </h2>
        <p className={styles.hint}>{t('Bring in what you marked on a Kindle or a Kobo.')}</p>
        <div className={styles.deviceActions}>
          <Link href={SPA_ROUTES.importHighlights} className={styles.pairLink}>{t('Import highlights and notes')}</Link>
        </div>
        <p className={styles.hint}>
          {t('Download your highlights and notes from all your books in one file.')}
        </p>
        <div className={styles.deviceActions}>
          <a href={apiUrl('/api/v1/annotations?format=markdown&download=1')} download className={styles.pairLink}>{t('Download Markdown')}</a>
          <a href={apiUrl('/api/v1/annotations?download=1')} download className={styles.pairLink}>{t('Download JSON')}</a>
          <a href="https://github.com/new-usemame/Calibre-Web-NextGen/blob/main/docs/highlights-export.md"
            target="_blank" rel="noreferrer" className={styles.pairLink}>{t('Fetch them from a script')}</a>
        </div>
      </section>

      {/* App passwords (for OPDS readers / KOReader sync over HTTP Basic) */}
      <section className={styles.card}>
        <h2 className={styles.cardTitle}><Smartphone size={16} aria-hidden="true" focusable={false} /> {t('App passwords')}</h2>
        <p className={styles.hint}>
          {t('Use these to connect OPDS readers or KOReader sync without your main password.')}
        </p>

        {newToken && (
          <div className={styles.tokenBox} role="status">
            <p className={styles.tokenLabel}>
              {t('New password for “{label}” — copy it now, it won’t be shown again:', { label: newToken.label })}
            </p>
            <div className={styles.tokenRow}>
              <code className={styles.token}>{newToken.token}</code>
              <button type="button" className={styles.copyBtn}
                onClick={() => navigator.clipboard?.writeText(newToken.token)}>
                <Copy size={14} aria-hidden="true" focusable={false} /> {t('Copy')}
              </button>
            </div>
          </div>
        )}

        {account.app_passwords.length > 0 && (
          <ul className={styles.appPwList}>
            {account.app_passwords.map((ap) => (
              <li key={ap.id} className={styles.appPwItem}>
                <span className={styles.appPwName}>{ap.label}</span>
                {/* Same class as #1496: destructive, irreversible, and unguarded.
                    Revoking cuts off whatever device still holds the password, the
                    value can never be shown again, and these render as a list of
                    identical trash buttons — so a misclick lands on the wrong row
                    and the only recovery is generating a new one and reconfiguring
                    the device. */}
                <button type="button" className={styles.revokeBtn}
                  disabled={revokeAppPw.isPending}
                  onClick={() => {
                    if (revokeAppPw.isPending) return;
                    if (!window.confirm(
                      t('Revoke the app password "{label}"? Any device still using it loses access immediately, and the password cannot be recovered.', { label: ap.label })
                    )) return;
                    revokeAppPw.mutate(ap.id);
                  }}
                  aria-label={t('Revoke {label}', { label: ap.label })}>
                  <Trash2 size={14} aria-hidden="true" focusable={false} />
                </button>
              </li>
            ))}
          </ul>
        )}

        <form className={styles.appPwForm} onSubmit={onCreateAppPw}>
          <input type="text" className={styles.input} value={appPwLabel}
            onChange={(e) => setAppPwLabel(e.target.value)}
            aria-label={t('App password label')}
            placeholder={t('Label (e.g. KOReader on phone)')} maxLength={64} />
          <Button type="submit" variant="ghost" disabled={createAppPw.isPending || !appPwLabel.trim()}>
            <KeyRound size={15} aria-hidden="true" focusable={false} /> {t('Generate')}
          </Button>
        </form>
        <span className={appPwMsg ? (appPwMsg.ok ? styles.msgOk : styles.msgErr) : undefined} role="status">
          {appPwMsg?.text}
        </span>
      </section>

      <section className={styles.card} aria-labelledby="more-settings-title">
        <h2 id="more-settings-title" className={styles.cardTitle}>
          <Settings size={16} aria-hidden="true" focusable={false} /> {t('More settings')}
        </h2>
        <p className={styles.hint}>
          {t('Some of your settings are still on the classic profile page, such as sending new books to your e-reader automatically, linked sign-ins and the order of the OPDS menu.')}
        </p>
        <div className={styles.deviceActions}>
          <a href={apiUrl('/me')} className={styles.pairLink}>{t('Open the classic profile page')}</a>
        </div>
      </section>
    </PageLayout>
  );
}
