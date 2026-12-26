import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Megaphone } from 'lucide-react';
import { Link } from 'wouter';
import { Button } from '../components/Button';
import { PageLayout } from '../components/PageLayout';
import { SectionError } from '../components/SectionError';
import { SpinnerCentered } from '../components/Spinner';
import { apiGet, apiPost, ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import styles from './AdminWrite.module.css';

interface Letterbox { recipients: { id: number; name: string; email: string }[]; mail: boolean; own_address: boolean; announcement: string }
const ADDRESS = '/api/v1/admin/broadcast';

/** An email to everybody who has an account here, or to some of them. */
export function AdminWrite() {
  const t = useT();
  const { data, error, refetch } = useQuery({ queryKey: ['admin-broadcast'], queryFn: () => apiGet<Letterbox>(ADDRESS), staleTime: 0 });
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [some, setSome] = useState(false);
  const [chosen, setChosen] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ ok: boolean; text: string } | null>(null);

  const layout = { title: t('Email your users'), icon: Megaphone, width: 'text', back: { href: '/admin', label: t('Admin') } } as const;
  if (error && !data) {
    return <PageLayout {...layout}><SectionError message={error instanceof ApiError ? error.message : t('Could not load the accounts.')}
      onRetry={() => { void refetch(); }} /></PageLayout>;
  }
  if (!data) return <PageLayout {...layout}><SpinnerCentered size={40} /></PageLayout>;

  const count = some ? chosen.length : data.recipients.length;
  const send = async (to: 'me' | 'all' | number[]) => {
    if (to !== 'me' && !window.confirm(count === 1 ? t('Send this email to one person?') : t('Send this email to {count} people?', { count }))) return;
    setBusy(true);
    setSaid(null);
    try {
      await apiPost(ADDRESS, { subject, body, to });
      setSaid({ ok: true, text: to === 'me' ? t('Sent to you. Look at how it arrived before you send it to everyone.') : t('The email is on its way.') });
      if (to !== 'me') { setSubject(''); setBody(''); }
    } catch (reason) {
      setSaid({ ok: false, text: reason instanceof ApiError ? reason.message : t('That did not work. Try again.') });
    } finally { setBusy(false); }
  };

  return (
    <PageLayout {...layout}>
      {!data.mail && (
        <p className={styles.warning}>{t('This server cannot send email yet.')}{' '}
          <Link href="/admin#email-settings">{t('Set up the mail server')}</Link></p>
      )}
      <form className={styles.form} onSubmit={(event) => { event.preventDefault(); void send(some ? chosen : 'all'); }}>
        <label className={styles.field}>{t('Subject')}
          <input value={subject} maxLength={255} required onChange={(event) => setSubject(event.target.value)} />
        </label>
        <div className={styles.field}>
          <label htmlFor="write-body">{t('Text of the email')}</label>
          <textarea id="write-body" rows={9} value={body} required aria-describedby="write-help" onChange={(event) => setBody(event.target.value)} />
          <small id="write-help">{t('Write it as you would any email. HTML works too, for links and bold text.')}</small>
          {data.announcement && !body && (
            <button type="button" className={styles.link} onClick={() => setBody(data.announcement)}>{t('Use current announcement banner text')}</button>
          )}
        </div>
        <fieldset className={styles.to}>
          <legend>{t('Recipients')}</legend>
          <label><input type="radio" name="to" checked={!some} onChange={() => setSome(false)} />
            {t('Everyone with an email address ({count})', { count: data.recipients.length })}</label>
          <label><input type="radio" name="to" checked={some} onChange={() => setSome(true)} /> {t('Only some of them')}</label>
          {some && (
            <ul>
              {data.recipients.map((person) => (
                <li key={person.id}><label>
                  <input type="checkbox" checked={chosen.includes(person.id)}
                    onChange={(event) => setChosen(event.target.checked ? [...chosen, person.id] : chosen.filter((id) => id !== person.id))} />
                  <span>{person.name} <small>{person.email}</small></span>
                </label></li>
              ))}
            </ul>
          )}
        </fieldset>
        <div className={styles.buttons}>
          <Button type="submit" disabled={busy || !data.mail || !count}>{t('Send')}</Button>
          <Button type="button" variant="ghost" disabled={busy || !data.mail || !data.own_address || !subject.trim() || !body.trim()}
            onClick={() => { void send('me'); }}>{t('Send a test to me')}</Button>
        </div>
      </form>
      <p role="status" className={said ? (said.ok ? styles.good : styles.bad) : styles.empty}>
        {said?.text}{said?.ok && <>{' '}<Link href="/tasks">{t('See the tasks')}</Link></>}
      </p>
    </PageLayout>
  );
}
