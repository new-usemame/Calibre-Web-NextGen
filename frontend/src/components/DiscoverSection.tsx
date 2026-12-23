import { useEffect, useId, useRef, useState } from 'react';
import { Settings2, Sparkles, Shuffle, X } from 'lucide-react';
import { DiscoverSource } from './DiscoverSource';
import { BookCard } from './BookCard';
import { Spinner } from './Spinner';
import { useDiscover, useDiscoverSource, useMe } from '../lib/queries';
import { useT } from '../lib/i18n';
import { useAnnouncer } from '../lib/a11y/announcer';
import styles from './DiscoverSection.module.css';
import { canReadBooks } from '../lib/permissions';
import type { CatalogDensity } from '../lib/catalogDensity';

const STRIP_COUNT = 12;

/** A boxed, visually-distinct strip of random book picks at the top of the
 *  library. Reshuffle for a fresh set, or dismiss with the × (the parent
 *  persists the hidden state and offers a "Show Discover section" toggle). */
export function DiscoverSection({ onClose, density, closeDisabled = false, hideActions = false, hideReadingTags = false, hideShelfTags = false, actionsDisabled = false }:
  { onClose: () => void; density: CatalogDensity; closeDisabled?: boolean; hideActions?: boolean; hideReadingTags?: boolean; hideShelfTags?: boolean; actionsDisabled?: boolean }) {
  const t = useT();
  const announce = useAnnouncer();
  const [nonce, setNonce] = useState(0);
  const shuffled = useRef(false);
  const me = useMe().data;
  const configuredCount = me?.display?.random_books;
  const count = configuredCount && configuredCount > 0 ? configuredCount : STRIP_COUNT;
  const { data, isLoading, isFetching, error, refetch } = useDiscover(count, nonce);
  const books = data?.items ?? [];
  // The source is a set-once preference, so its picker stays behind the gear
  // (#2531) unless the saved source is gone or failed to load and needs attention.
  const source = useDiscoverSource();
  const sourceNeedsChoice = source.data?.available === false || !!source.error;
  const [sourceOpen, setSourceOpen] = useState(false);
  const showSource = sourceOpen || sourceNeedsChoice;
  const sourcePanelId = useId();
  const sourceButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (shuffled.current && !isFetching) {
      announce(t('Discover picks updated.'));
      shuffled.current = false;
    }
  }, [announce, isFetching, t]);

  // A signed-in reader must be able to recover from an empty or removed source.
  if (me?.role.anonymous && !isLoading && !error && books.length === 0) return null;

  return (
    <section className={styles.box} aria-label={t('Discover')} data-testid="discover-section">
      <div className={styles.head}>
        <div className={styles.titleWrap}>
          <span className={styles.sparkle}><Sparkles size={18} aria-hidden="true" focusable={false} /></span>
          <div className={styles.titleText}>
            <h2 className={styles.title}>{t('Discover')}</h2>
            <p className={styles.sub}>{t('A few random picks from your Discover source')}</p>
          </div>
        </div>
        <div className={styles.actions}>
          {me && !me.role.anonymous && <button
            ref={sourceButton}
            type="button"
            className={styles.iconBtn}
            onClick={() => setSourceOpen(open => !open)}
            aria-expanded={showSource}
            aria-controls={showSource ? sourcePanelId : undefined}
            title={t('Change Discover source')}
            aria-label={t('Change Discover source')}
          >
            <Settings2 size={16} aria-hidden="true" focusable={false} />
          </button>}
          <button
            type="button"
            className={styles.iconBtn}
            onClick={() => {
              shuffled.current = true;
              announce(t('Loading new Discover picks.'));
              setNonce((n) => n + 1);
            }}
            disabled={isFetching}
            title={t('Shuffle picks')}
            aria-label={t('Shuffle picks')}
          >
            <span className={isFetching ? styles.spin : undefined}>
              <Shuffle size={16} aria-hidden="true" focusable={false} />
            </span>
          </button>
          <button
            type="button"
            className={styles.iconBtn}
            onClick={onClose}
            disabled={closeDisabled}
            title={t('Hide Discover section')}
            aria-label={t('Hide Discover section')}
          >
            <X size={16} aria-hidden="true" focusable={false} />
          </button>
        </div>
      </div>

      {showSource && <div id={sourcePanelId}>
        <DiscoverSource onSaved={() => {
          setSourceOpen(false);
          announce(t('Discover source saved.'));
          sourceButton.current?.focus();
        }} />
      </div>}

      {error ? <div className={styles.message}><p role="alert">{t('Failed to load books.')}</p><button type="button" onClick={() => void refetch()}>{t('Retry')}</button></div> : isLoading ? (
        <div className={styles.loading}><Spinner size={22} /></div>
      ) : books.length === 0 ? <p className={styles.message}>{t('No unread books in this Discover source.')}</p> : (
        <div className={`${styles.strip} ${styles[`density_${density}`]}`}>
          {books.map((b) => (
            <div className={styles.item} key={b.id}>
              <BookCard book={b} selectionDisabled={actionsDisabled} hideActions={hideActions} hideReadingTags={hideReadingTags}
                hideShelfTags={hideShelfTags}
                canRead={canReadBooks(me)} />
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
