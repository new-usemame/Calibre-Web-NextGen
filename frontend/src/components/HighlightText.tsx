import { Bookmark, StickyNote } from 'lucide-react';
import { useT } from '../lib/i18n';
import styles from './HighlightText.module.css';

/* The API normalises the stored wire hex to a display name (F-5769c9), so this
 * keys on names and must cover the WHOLE Kobo palette — pink and grey included.
 * Every organic highlight from a greyscale device (Clara BW) is grey; without a
 * grey entry they all fall through to yellow, which is the bug the per-book page
 * was showing. `red` has no Kobo equivalent and is web-reader only. */
const COLOR_HEX: Record<string, string> = {
  yellow: '#e6c34a', red: '#d9534f', green: '#5cb85c', blue: '#5b9bd5',
  pink: '#e8afcf', grey: '#a0a0a0',
};

/** One highlight or note as something to read: the passage beside its colour, the
 *  reader's own words under it. A note about the whole book has no passage and no
 *  colour, so neither is drawn; a page bookmarked on an e-reader says what it is. */
export function HighlightText({ text, note, color, positionType, bookmark = false, clamp = false }: {
  text: string | null; note: string | null; color: string | null; positionType?: string | null;
  bookmark?: boolean; clamp?: boolean;
}) {
  const t = useT();
  const names: Record<string, string> = {
    yellow: t('Yellow'), red: t('Red'), green: t('Green'), blue: t('Blue'), pink: t('Pink'), grey: t('Grey'),
  };
  return (
    <div className={clamp ? `${styles.text} ${styles.clamp}` : styles.text}>
      {bookmark && (
        <p className={styles.bookmark}>
          <Bookmark size={16} aria-hidden="true" focusable={false} /><span>{t('Bookmark')}</span>
        </p>
      )}
      {bookmark && text && <blockquote className={styles.quote} dir="auto">{text}</blockquote>}
      {!bookmark && positionType !== 'unanchored' && (
        <div className={styles.passage}>
          {/* A colour we cannot name is announced as unknown and painted neutral. Telling a
              screen reader "Yellow", or painting it, would be a guess. */}
          <span className={styles.bar} role="img" aria-label={(color && names[color]) || t('Unknown color')}
            style={{ background: (color && COLOR_HEX[color]) || 'var(--border-strong)' }} />
          <blockquote className={styles.quote} dir="auto">{text}</blockquote>
        </div>
      )}
      {note && (
        <p className={styles.note} dir="auto">
          <StickyNote size={14} aria-hidden="true" focusable={false} /><span>{note}</span>
        </p>
      )}
    </div>
  );
}
