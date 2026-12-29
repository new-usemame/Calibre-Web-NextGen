import { useRef, useState } from 'react';
import { Globe, KeyRound, ShieldCheck } from 'lucide-react';
import { Link } from 'wouter';
import type { SignIn, UserNotice } from '../lib/api';
import { useAccount, useDismissNotice, useEndSignIn, useRevokeAppPassword, useSignIns } from '../lib/queries';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useT, type TFunction } from '../lib/i18n';
import { formatDay, relativeWhen } from '../lib/relativeTime';
import notices from './UserNotices.module.css';
import styles from './SignIns.module.css';

function browserName({ browser, system }: { browser?: unknown; system?: unknown }, t: TFunction) {
  if (typeof browser === 'string' && typeof system === 'string') return t('{browser} on {system}', { browser, system });
  if (typeof system === 'string') return t('Browser on {system}', { system });
  return typeof browser === 'string' ? browser : t('Unknown browser');
}

function howItGotIn({ way, created_at }: SignIn, t: TFunction) {
  const date = formatDay(created_at);
  if (!date) return null;
  if (way === 'link') return t('Signed in with a magic link on {date}', { date });
  if (way === 'sso') return t('Signed in with single sign-on on {date}', { date });
  return t('Signed in with a password on {date}', { date });
}

/** Where the account is signed in: browsers and app passwords, each with its own way out. */
export function SignIns() {
  const t = useT();
  const announce = useAnnouncer();
  const heading = useRef<HTMLHeadingElement>(null);
  const account = useAccount().data;
  const { data, isError, refetch } = useSignIns();
  const end = useEndSignIn();
  const revoke = useRevokeAppPassword();
  const [failed, setFailed] = useState(false);
  const [all, setAll] = useState(false);

  const done = (message: string) => ({
    onSuccess: () => { setFailed(false); announce(message); heading.current?.focus(); },
    onError: () => setFailed(true),
  });
  const browsers = data?.sign_ins ?? [];
  // A server someone signs in to every week collects dozens of these.
  const shown = all || browsers.length <= 6 ? browsers : browsers.slice(0, 5);
  const appPasswords = account?.app_passwords ?? [];
  const others = browsers.filter(({ current }) => !current).length;

  return (
    <section id="signed-in" className={styles.section} aria-labelledby="signed-in-title">
      <h2 id="signed-in-title" ref={heading} tabIndex={-1} className={styles.title}>
        <ShieldCheck size={18} aria-hidden="true" focusable={false} /> {t("Where you're signed in")}
      </h2>
      {isError ? (
        <p role="alert">{t('Could not load where you are signed in.')}{' '}
          <button type="button" className={styles.link} onClick={() => void refetch()}>{t('Try again')}</button></p>
      ) : (
        <ul className={styles.list} role="list">
          {shown.map((row) => {
            const name = browserName(row, t);
            return (
              <li key={row.id} className={styles.row}>
                <Globe size={18} aria-hidden="true" focusable={false} className={styles.icon} />
                <div className={styles.what}>
                  <p className={styles.name}>{name}{row.current && <span className={styles.badge}>{t('This browser')}</span>}</p>
                  <p className={styles.meta}>
                    {[row.current ? null : t('Last used {when}', { when: relativeWhen(row.last_used_at) }), howItGotIn(row, t)]
                      .filter(Boolean).map((part) => <span key={part}>{part}</span>)}
                  </p>
                </div>
                {!row.current && (
                  <button type="button" className={styles.end} disabled={end.isPending}
                    aria-label={t('Sign out {name}', { name })}
                    onClick={() => end.mutate(row.id, done(t('{name} is signed out.', { name })))}>{t('Sign it out')}</button>
                )}
              </li>
            );
          })}
          {shown.length < browsers.length && <li className={styles.more}>
            <button type="button" className={styles.link} onClick={() => setAll(true)}>{t('Show all {n}', { n: browsers.length })}</button>
          </li>}
          {appPasswords.map((row) => (
            <li key={`app-${row.id}`} className={styles.row}>
              <KeyRound size={18} aria-hidden="true" focusable={false} className={styles.icon} />
              <div className={styles.what}>
                <p className={styles.name}>{row.label}</p>
                <p className={styles.meta}>
                  <span>{row.last_used_at ? t('Last used {when}', { when: relativeWhen(row.last_used_at) }) : t('Never used')}</span>
                  <span>{t('App password')}</span>
                </p>
              </div>
              <button type="button" className={styles.end} disabled={revoke.isPending}
                aria-label={t('Revoke {label}', { label: row.label })}
                onClick={() => {
                  if (!window.confirm(t('Revoke the app password "{label}"? Any device still using it loses access immediately, and the password cannot be recovered.', { label: row.label }))) return;
                  revoke.mutate(row.id, done(t('{name} is signed out.', { name: row.label })));
                }}>{t('Revoke')}</button>
            </li>
          ))}
        </ul>
      )}
      <p role="alert" className={failed ? styles.error : undefined}>{failed ? t('Could not sign it out. Try again.') : ''}</p>
      {others > 1 && (
        <button type="button" className={styles.end} disabled={end.isPending}
          onClick={() => end.mutate('others', done(t('All other browsers are signed out.')))}>{t('Sign out all other browsers')}</button>
      )}
      <p className={styles.note}>
        {t('Apps that use your account password, such as OPDS readers, are not listed.')}
        {account?.can_change_password && <>{' '}
          {t('A new password stops them, and signs out every other browser.')}{' '}
          <Link href="/account#password">{t('Change password')}</Link></>}
      </p>
    </section>
  );
}

/** Shown once in the browsers the account was already signed in with. */
export function NewSignInNotice({ notice }: { notice: UserNotice }) {
  const t = useT();
  const announce = useAnnouncer();
  const dismiss = useDismissNotice();
  const end = useEndSignIn();
  const name = browserName(notice.payload, t);
  const pending = dismiss.isPending || end.isPending;
  const leave = () => document.getElementById('main')?.focus();
  return (
    <section className={notices.banner} aria-labelledby="new-sign-in-title">
      <ShieldCheck size={18} aria-hidden="true" focusable={false} />
      <div className={notices.content}>
        <strong id="new-sign-in-title">{t('New device: {name}', { name })}</strong>
        <p>{t('A magic link let it into your account {when}.', { when: relativeWhen(notice.occurred_at) })}</p>
        <p className={end.isError || dismiss.isError ? notices.error : undefined} role="alert">
          {end.isError || dismiss.isError ? t('That did not work. Try again.') : ''}
        </p>
        <div className={styles.answers}>
          <button type="button" className={notices.dismiss} disabled={pending}
            onClick={() => dismiss.mutate(notice.id, { onSuccess: leave })}>{t("It's mine")}</button>
          <button type="button" className={`${notices.dismiss} ${styles.danger}`} disabled={pending}
            onClick={() => end.mutate(Number(notice.payload.sign_in_id), {
              onSuccess: () => { announce(t('{name} is signed out.', { name })); leave(); },
            })}>{t('Sign it out')}</button>
        </div>
      </div>
    </section>
  );
}
