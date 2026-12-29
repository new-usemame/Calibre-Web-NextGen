import type { Dispatch, SetStateAction } from 'react';
import type { Book } from './api';
import { useAnnouncer } from './a11y/announcer';
import { useT } from './i18n';
import { useAddToMyLibrary } from './queries';

/** The "Add" button for a list that also holds books outside the reader's own
 *  library: the Global Library and shared shelves (#2719). The server marks
 *  those books `in_my_library: false`; every other card gets no button. */
export function useAddBookToLibrary(setBooks: Dispatch<SetStateAction<Book[]>>) {
  const t = useT();
  const announce = useAnnouncer();
  const add = useAddToMyLibrary();
  const addBook = (book: Book) => add.mutate(book.id, {
    onSuccess: () => {
      // The refetch that follows covers only the last page loaded.
      setBooks((current) => current.map((item) => item.id === book.id ? { ...item, in_my_library: true } : item));
      announce(t('Added to your library'));
    },
    onError: () => announce(t('Could not add the book. Please try again.'), { assertive: true }),
  });
  return (book: Book) => ({
    onAddToLibrary: book.in_my_library === false ? addBook : undefined,
    addPending: add.isPending && add.variables === book.id,
  });
}
