import { useRef, useState } from 'react';
import { ListChecks } from 'lucide-react';
import { ApiError, type Book } from '../lib/api';
import { useAnnouncer } from '../lib/a11y/announcer';
import { useT } from '../lib/i18n';
import { useMe } from '../lib/queries';
import { useRangeSelection } from '../lib/useRangeSelection';
import { BulkBar } from './BulkBar';
import styles from '../pages/Catalog.module.css';

/** Multi-select for a page of book cards: the mode, the chosen ids, and
 *  "select all", which asks the server for every id behind the current view. */
export function useBookSelection(
  books: readonly Book[],
  loadAllIds: () => Promise<number[]>,
  /** For a page that is only there to choose books: there is no mode to leave. */
  always = false,
) {
  const t = useT();
  const announce = useAnnouncer();
  const [mode, setSelecting] = useState(false);
  const selecting = always || mode;
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [loadingAll, setLoadingAll] = useState(false);
  const [error, setError] = useState('');
  const request = useRef(0);
  const toggle = useRangeSelection(setSelected, books.map((book) => book.id), selecting);

  /** Forget the choice, and any select-all still on its way for the old view. */
  const clear = () => {
    request.current += 1;
    setLoadingAll(false);
    setError('');
    setSelected(new Set());
  };
  const setMode = (on: boolean) => { clear(); setSelecting(on); };

  const selectAll = async () => {
    const id = ++request.current;
    setLoadingAll(true);
    setError('');
    announce(t('Selecting all books in this view…'));
    try {
      const ids = await loadAllIds();
      if (id !== request.current) return;
      setSelected(new Set(ids));
      announce(t('Selected all {count} books in this view.', { count: ids.length }));
    } catch (reason) {
      if (id !== request.current) return;
      const detail = reason instanceof ApiError ? reason.detail : undefined;
      const message = detail?.code === 'selection_too_large'
        ? t('Select all is limited to {max} books. Narrow the current view and try again.', {
          max: typeof detail.max_items === 'number' ? detail.max_items : 100000,
        })
        : t('Could not select all books. Try again.');
      setError(message);
      announce(message, { assertive: true });
    } finally {
      if (id === request.current) setLoadingAll(false);
    }
  };

  return {
    always, selecting, selected, setSelected, busy, setBusy, loadingAll, error, toggle, clear, setMode, selectAll,
    active: selecting && selected.size > 0,
    locked: busy || loadingAll,
  };
}

export type BookSelection = ReturnType<typeof useBookSelection>;

/** The "Select" button, and "Select all" once selecting. */
export function SelectControls({ selection, total, disabled = false }: {
  selection: BookSelection; total: number; disabled?: boolean;
}) {
  const t = useT();
  const { selecting, busy, loadingAll, locked } = selection;
  return (
    <>
      {!selection.always && <button type="button" className={selecting ? styles.selectBtnActive : styles.selectBtn}
        aria-pressed={selecting} disabled={busy} title={t('Select multiple')}
        onClick={() => selection.setMode(!selecting)}>
        <ListChecks size={16} aria-hidden="true" focusable={false} />
        <span className={selecting ? undefined : styles.selectLabel}>{selecting ? t('Done') : t('Select')}</span>
      </button>}
      {selecting && (
        <button type="button" className={styles.selectAllBtn} aria-busy={loadingAll}
          disabled={disabled || locked || total === 0} onClick={() => { void selection.selectAll(); }}>
          {loadingAll ? t('Selecting…') : t('Select all {count} books', { count: total })}
        </button>
      )}
    </>
  );
}

/** The bulk action bar for a selection; nothing until a book is chosen. */
export function SelectionBar({ selection, books, onChanged }: {
  selection: BookSelection; books: readonly Book[]; onChanged: () => void;
}) {
  const me = useMe().data;
  if (!selection.active) return null;
  return (
    <BulkBar ids={[...selection.selected]} books={books}
      personalLibrary={me?.library_mode === 'personal_library'}
      onClear={() => selection.setMode(false)}
      onRetryable={(failedIds) => selection.setSelected(new Set(failedIds))}
      onChanged={(changedIds) => {
        const changed = new Set(changedIds);
        selection.setSelected((previous) => new Set([...previous].filter((id) => !changed.has(id))));
        onChanged();
      }}
      onBusyChange={selection.setBusy} actionsDisabled={selection.loadingAll} />
  );
}
