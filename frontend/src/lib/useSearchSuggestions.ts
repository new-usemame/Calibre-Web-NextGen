import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { apiGet, type BooksPage } from './api';
import { useLibraryRevision } from './libraryRevision';
import { useMe } from './queries';

// The server answers one search at a time, and other requests wait for it. On a
// very large library a lookup takes most of a second, so leave the server free
// for twice as long as the last one took. Ordinary libraries keep MIN_PAUSE_MS.
const MIN_PAUSE_MS = 250;
let lastLookupMs = 0;

type Suggestion = { label: string; kind: 'author' | 'title' };

function normalize(text: string) {
  return text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
}

function matchingLabels({ items }: BooksPage, term: string): Suggestion[] {
  const needle = normalize(term);
  const labels = new Map<string, Suggestion>();
  function add(text: string, kind: Suggestion['kind']) {
    const label = text.trim();
    const key = normalize(label);
    if (key.includes(needle) && !labels.has(key)) labels.set(key, { label, kind });
  }
  for (const book of items) {
    for (const author of book.authors) add(author, 'author');
    add(book.title, 'title');
  }
  return [...labels.values()].slice(0, 5);
}

export function useSearchSuggestions(input: string) {
  const me = useMe().data;
  const revision = useLibraryRevision();
  const term = input.trim();
  const [debounced, setDebounced] = useState('');
  useEffect(() => {
    if (term.length < 2) return;
    const timer = setTimeout(() => setDebounced(term), Math.max(MIN_PAUSE_MS, 2 * lastLookupMs));
    return () => {
      clearTimeout(timer);
      setDebounced('');
    };
  }, [term]);

  // Search the current library, even when the navbar sits over a global
  // catalog or shelf. Never reuse the previous term's or viewer's results.
  const search = term === debounced && me ? term : '';
  const query = useQuery({
    queryKey: ['search-suggestions', me?.id, me?.library_mode, revision, search],
    enabled: !!search,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const params = new URLSearchParams({ page: '1', per_page: '12', sort: 'new', search });
      const started = performance.now();
      try {
        const page = await apiGet<BooksPage>(`/api/v1/books?${params}`, { signal });
        lastLookupMs = performance.now() - started;
        return matchingLabels(page, search);
      } catch (error) {
        // A lookup cancelled by more typing took at least this long.
        lastLookupMs = Math.max(lastLookupMs, performance.now() - started);
        throw error;
      }
    },
  });
  return search && query.isSuccess && !query.isFetching ? query.data : [];
}
