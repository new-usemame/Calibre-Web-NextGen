import { useRef } from 'react';
import { X } from 'lucide-react';
import { useFocusTrap } from '../lib/a11y/useFocusTrap';
import { useT } from '../lib/i18n';
import { useDictionary } from '../lib/queries';
import styles from './WordLookup.module.css';

/** What the selected word means, over the page (#325). */
export function WordLookup({ word, language, onClose }: {
  word: string; language: string; onClose: () => void;
}) {
  const t = useT();
  const ref = useRef<HTMLDivElement>(null);
  useFocusTrap(ref, { onClose, active: true });
  const { data, isLoading, isFetching, isError, refetch } = useDictionary(word, language);
  return (
    <div ref={ref} className={styles.card} role="dialog" aria-modal="true" aria-label={t('Look up')} tabIndex={-1}>
      <div className={styles.head}>
        <h2 className={styles.word}>{data?.word || word}</h2>
        <button type="button" className={styles.close} onClick={onClose} aria-label={t('Close')}>
          <X size={16} aria-hidden="true" focusable={false} />
        </button>
      </div>
      <div className={styles.body} aria-live="polite">
        {isLoading && <p className={styles.quiet}>{t('Looking it up…')}</p>}
        {isError && (
          <p className={styles.quiet}>
            {t('The dictionary could not be reached.')}{' '}
            <button type="button" className={styles.again} disabled={isFetching}
              onClick={() => { void refetch(); }}>{t('Try again')}</button>
          </p>
        )}
        {data && !data.entries.length && <p className={styles.quiet}>{t('No definition found.')}</p>}
        {data?.entries.map((entry, i) => (
          <section key={i}>
            {entry.word !== data.word && entry.word !== data.entries[i - 1]?.word
              && <h3 className={styles.base}>{entry.word}</h3>}
            <p className={styles.kind}>{[entry.part_of_speech, entry.language].filter(Boolean).join(' · ')}</p>
            <ol className={styles.meanings}>
              {entry.meanings.map((meaning, n) => <li key={n}>{meaning}</li>)}
            </ol>
          </section>
        ))}
      </div>
      {data?.url && (
        <a className={styles.source} href={data.url} target="_blank" rel="noreferrer">
          {t('From Wiktionary')}
        </a>
      )}
    </div>
  );
}
