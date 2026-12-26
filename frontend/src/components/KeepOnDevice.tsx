import { useState } from 'react';
import { Link } from 'wouter';
import { HardDriveDownload, Trash2 } from 'lucide-react';
import { canKeepBooks, keepBook, removeBook, useKeptBooks } from '../lib/keptBooks';
import { useMe } from '../lib/queries';
import { useT } from '../lib/i18n';
import { SPA_ROUTES } from '../lib/routes';
import { useAnnouncer } from '../lib/a11y/announcer';

/** Keep a book on this device to read it without a connection, or take it off
 *  again. Null for a guest, and where the browser doesn't allow it. */
export function useKeepOnDevice(id: number) {
  const t = useT();
  const announce = useAnnouncer();
  const me = useMe().data;
  const here = useKeptBooks().some((book) => book.id === id);
  const [busy, setBusy] = useState(false);
  if (!me || me.role?.anonymous || !canKeepBooks()) return null;
  const change = async () => {
    setBusy(true);
    try {
      if (here) await removeBook(id); else await keepBook(id, me);
      announce(here ? t('Removed from this device.') : t('You can now read this book here without a connection.'), { show: true });
    } catch {
      announce(t('The book could not be kept on this device.'), { assertive: true, show: true });
    } finally { setBusy(false); }
  };
  return {
    here, busy, change,
    label: busy ? t('Please wait…') : here ? t('Remove from this device') : t('Keep on this device'),
    icon: here ? <Trash2 size={14} aria-hidden="true" focusable={false} />
      : <HardDriveDownload size={14} aria-hidden="true" focusable={false} />,
  };
}

export function KeepOnDevice({ keep, className }: { keep: ReturnType<typeof useKeepOnDevice>; className: string }) {
  const t = useT();
  return keep && (
    <button type="button" className={className} disabled={keep.busy} onClick={() => { void keep.change(); }}
      title={keep.here ? undefined : t('Read it in this browser without a connection.')} data-testid="keep-on-device">
      {keep.icon}
      {keep.label}
    </button>
  );
}

/** Under the files, once the book is here. */
export function KeptNote({ id, className }: { id: number; className: string }) {
  const t = useT();
  if (!useKeptBooks().some((book) => book.id === id)) return null;
  return (
    <p className={className}>
      {t('This book is on this device. You can read it here without a connection.')}{' '}
      <Link href={SPA_ROUTES.keptBooks}>{t('Books on this device')}</Link>
    </p>
  );
}
