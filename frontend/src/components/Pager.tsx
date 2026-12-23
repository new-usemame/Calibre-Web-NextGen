import { useEffect, useState } from 'react';
import { ChevronFirst, ChevronLast, ChevronLeft, ChevronRight } from 'lucide-react';
import { useT } from '../lib/i18n';
import { Spinner } from './Spinner';
import styles from './Pager.module.css';

/** Page controls under a book grid. The number is a box, so page 300 of 600 is
 *  one step away. */
export function Pager({ page, pages, busy, onPage }: {
  page: number; pages: number; busy?: boolean; onPage: (page: number) => void;
}) {
  const t = useT();
  const [draft, setDraft] = useState(String(page));
  useEffect(() => setDraft(String(page)), [page]);
  if (pages <= 1) return null;

  const go = (next: number) => {
    const target = Math.min(pages, Math.max(1, next));
    setDraft(String(target));
    if (target !== page) onPage(target);
  };
  const submit = () => {
    const wanted = Number.parseInt(draft, 10);
    go(Number.isNaN(wanted) ? page : wanted);
  };
  // aria-disabled, not disabled: reaching the last page must not drop the focus.
  const step = (label: string, target: number, off: boolean, icon: React.ReactNode) => (
    <button type="button" className={styles.step} aria-label={label} title={label}
      aria-disabled={off} onClick={() => { if (!off) go(target); }}>{icon}</button>
  );
  const icon = { size: 18, 'aria-hidden': true, focusable: false } as const;

  return (
    <nav className={styles.pager} aria-label={t('Pages')} data-testid="book-pager">
      {step(t('First page'), 1, page <= 1, <ChevronFirst {...icon} />)}
      {step(t('Previous page'), page - 1, page <= 1, <ChevronLeft {...icon} />)}
      <form className={styles.where} onSubmit={(event) => { event.preventDefault(); submit(); }}>
        <input className={styles.number} inputMode="numeric" enterKeyHint="go" value={draft}
          aria-label={t('Go to page')} style={{ width: `${Math.max(3, String(pages).length) + 2}ch` }}
          onFocus={(event) => event.target.select()}
          onChange={(event) => setDraft(event.target.value.replace(/\D/g, ''))}
          onBlur={submit} />
        <span className={styles.total}>/ {pages}</span>
      </form>
      {step(t('Next page'), page + 1, page >= pages, <ChevronRight {...icon} />)}
      {step(t('Last page'), pages, page >= pages, <ChevronLast {...icon} />)}
      <span className={styles.busy} role="status">
        {busy && <><Spinner size={16} /><span className="sr-only">{t('Loading…')}</span></>}
      </span>
    </nav>
  );
}
