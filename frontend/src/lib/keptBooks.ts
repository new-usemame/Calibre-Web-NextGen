import { useSyncExternalStore } from 'react';
import { ApiError, BASE_PREFIX, apiPost, apiUrl, resourceUrl, type BookDetail, type Me } from './api';
import { noteUnreachable } from './connection';

/* Books kept on this device, to read without a connection.
 *
 * This fills two caches: the files of the app, and for each book what reading it
 * asks the server for. A small service worker (cps/static/js/kept-books-worker.js)
 * hands them out when the server can't be reached. It is there only while a book is
 * kept, and an answer from the server always comes first. */

const BOOKS = 'cwng-kept-books';
const APP = 'cwng-kept-app';
const SCOPE = `${BASE_PREFIX}/app`;
const LIST = 'cwng.kept-books';
const PLACES = 'cwng.kept-places';
const LITERATA = ['Regular', 'Italic', 'Bold', 'BoldItalic'].map((cut) => `/static/fonts/literata/Literata-${cut}.woff2`);

export interface KeptBook {
  id: number;
  title: string;
  authors: string[];
  size: number;
  /** The address of the EPUB, and what tells an older copy from a newer one. */
  file: string;
  version: string;
}
interface Kept { owner: number; locale: string; books: KeptBook[] }
interface Place { body: Record<string, unknown>; at: number }

function read<T>(key: string, fallback: T): T {
  try { return (JSON.parse(localStorage.getItem(key) ?? 'null') as T | null) ?? fallback; } catch { return fallback; }
}
function write(key: string, value: unknown) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage is full or off */ }
}

const listeners = new Set<() => void>();
let kept: Kept | null = read<Kept | null>(LIST, null);
const subscribe = (listener: () => void) => { listeners.add(listener); return () => { listeners.delete(listener); }; };
const tell = () => listeners.forEach((listener) => listener());
function setKept(next: Kept | null) {
  kept = next?.books.length ? next : null;
  if (kept) write(LIST, kept); else try { localStorage.removeItem(LIST); } catch { /* off */ }
  tell();
}
// Another tab kept or removed one.
if (typeof window !== 'undefined') {
  window.addEventListener('storage', (event) => {
    if (event.key === LIST || event.key === null) { kept = read<Kept | null>(LIST, null); tell(); }
  });
}

const NONE: KeptBook[] = [];
export const useKeptBooks = () => useSyncExternalStore(subscribe, () => kept?.books ?? NONE);
/** Browsers allow this over https (and on localhost) only. */
export const canKeepBooks = () =>
  typeof window !== 'undefined' && window.isSecureContext && 'serviceWorker' in navigator && 'caches' in window;

const epubOf = (book: BookDetail) => book.formats.find((file) => file.format.toLowerCase() === 'epub');
const fileOf = (id: number, format: { format: string; content_url?: string }) =>
  resourceUrl(format.content_url ?? `/show/${id}/${format.format.toLowerCase()}`);
const versionOf = (book: BookDetail) => `${epubOf(book)?.size_bytes ?? 0}|${book.last_modified ?? ''}`;
const answersOf = (id: number) => [
  `/api/v1/books/${id}`, `/api/v1/books/${id}/bookmark?format=epub`, `/api/v1/books/${id}/page-bookmarks`,
  `/api/v1/books/${id}/reading-sources`, `/annotations/${id}/data.json`,
].map(apiUrl);
const coverKey = (id: number) => apiUrl(`/cover/${id}/kept`);

/** Fetch from the server itself (`reload` goes past the worker) and keep the answer. */
async function store(cache: Cache, url: string, key = url): Promise<Response> {
  const answer = await fetch(url, { credentials: 'include', cache: 'reload' });
  if (!answer.ok || answer.redirected) throw new ApiError(answer.status, answer.statusText || 'Not available');
  await cache.put(key, answer.clone());
  return answer;
}

async function storeApp() {
  const app = await caches.open(APP);
  const { files } = await (await fetch(`${SCOPE}/kept-books-files.json`, { cache: 'reload' })).json() as { files: string[] };
  const there = new Set((await app.keys()).map((request) => new URL(request.url).pathname));
  await Promise.all(files.filter((file) => !there.has(file)).map((file) => store(app, file)));
  // The page names its files, so it goes in once they are all here, and only
  // then may the ones of an older version go.
  await store(app, `${SCOPE}/`, SCOPE);
  const current = new Set([...files, SCOPE]);
  await Promise.all([...there].filter((path) => !current.has(path)).map((path) => app.delete(path)));
}

async function storeAccount(locale: string) {
  const books = await caches.open(BOOKS);
  const [, settings, fonts] = await Promise.all([
    store(books, apiUrl('/api/v1/auth/me')),
    store(books, apiUrl('/api/v1/reader/settings')).then((answer) => answer.json() as Promise<{ reader: { font: string } }>),
    store(books, apiUrl('/api/v1/reader/fonts')).then((answer) => answer.json() as Promise<{ items: { id: string; url?: string }[] }>),
    store(books, apiUrl(`/api/v1/i18n/${encodeURIComponent(locale)}.json`)),
  ]);
  const own = fonts.items.find((font) => font.id === settings.reader.font)?.url;
  const cut = settings.reader.font === 'Literata' ? LITERATA : own ? [own] : [];
  await Promise.all(cut.map(async (font) => {
    if (!await books.match(resourceUrl(font), { ignoreVary: true })) await store(books, resourceUrl(font));
  }));
}

async function storeBook(id: number, withFile?: string): Promise<BookDetail> {
  const books = await caches.open(BOOKS);
  const [detail] = await Promise.all(answersOf(id).map((url) => store(books, url)));
  const book = await detail.json() as BookDetail;
  if (book.cover_url) await store(books, resourceUrl(book.cover_url), coverKey(id)).catch(() => undefined);
  const epub = epubOf(book);
  if (!epub) throw new ApiError(404, 'No EPUB');
  if (withFile !== versionOf(book)) await store(books, fileOf(id, epub));
  return book;
}
const entry = (book: BookDetail): KeptBook => ({
  id: book.id, title: book.title, authors: book.authors.map((author) => author.name),
  size: epubOf(book)!.size_bytes ?? 0, file: fileOf(book.id, epubOf(book)!), version: versionOf(book),
});

export async function keepBook(id: number, me: Me) {
  if (kept && kept.owner !== me.id) await forgetBooks();
  await navigator.serviceWorker.register(`${SCOPE}/kept-books-worker.js`, { scope: SCOPE, updateViaCache: 'none' });
  try {
    const [book] = await Promise.all([storeBook(id), storeApp(), storeAccount(me.locale)]);
    setKept({ owner: me.id, locale: me.locale, books: [...(kept?.books ?? []).filter((one) => one.id !== id), entry(book)] });
  } catch (error) {
    await removeBook(id);
    throw error;
  }
  // Without this a browser may clear the books when the disk runs full.
  void navigator.storage?.persist?.();
}

export async function removeBook(id: number) {
  const book = kept?.books.find((one) => one.id === id);
  if (kept) setKept({ ...kept, books: kept.books.filter((one) => one.id !== id) });
  if (!kept) { await forgetBooks(); return; }
  const books = await caches.open(BOOKS);
  await Promise.all([...answersOf(id), coverKey(id), ...(book ? [book.file] : [])].map((key) => books.delete(key, { ignoreVary: true })));
}

/** Nothing of the library stays on this device. */
export async function forgetBooks() {
  setKept(null);
  try { localStorage.removeItem(PLACES); } catch { /* off */ }
  if (!canKeepBooks()) return;
  await Promise.all([caches.delete(BOOKS), caches.delete(APP)]);
  const worker = await navigator.serviceWorker.getRegistration(SCOPE);
  if (worker && new URL(worker.scope).pathname === SCOPE) await worker.unregister();
}

/** With a connection: send what was read without one, and bring the copies up to date. */
export async function refreshKeptBooks(me: Me) {
  if (!kept || !canKeepBooks() || me.role?.anonymous) return;
  if (kept.owner !== me.id) { await forgetBooks(); return; }
  await sendPlaces();
  await storeApp();
  await storeAccount(me.locale);
  for (const one of kept?.books ?? []) {
    try {
      const books = await caches.open(BOOKS);
      const here = await books.match(one.file, { ignoreVary: true });
      const book = entry(await storeBook(one.id, here ? one.version : undefined));
      if (kept && JSON.stringify(book) !== JSON.stringify(one)) {
        setKept({ ...kept, books: kept.books.map((other) => (other.id === book.id ? book : other)) });
      }
    } catch (error) {
      // Deleted, or no longer open to this account.
      if (error instanceof ApiError && [403, 404].includes(error.status)) await removeBook(one.id);
      else throw error;
    }
  }
}

/** The library can't be reached: no answer at all, or a proxy speaking for it. */
const unreachable = (error: unknown) => !(error instanceof ApiError)
  || [502, 503, 504].includes(error.status) || (error.status >= 520 && error.status <= 530);

/** Save the place in a book. One kept here remembers it when the library can't be reached. */
export async function savePlace(
  id: string | number, body: Record<string, unknown>, options?: Pick<RequestInit, 'keepalive'>,
): Promise<unknown> {
  try {
    const answer = await apiPost(`/api/v1/books/${id}/bookmark`, body, options);
    dropPlace(String(id));
    return answer;
  } catch (error) {
    if (!unreachable(error) || !kept?.books.some((book) => String(book.id) === String(id))) throw error;
    write(PLACES, { ...read<Record<string, Place>>(PLACES, {}), [id]: { body, at: Date.now() } });
    noteUnreachable();
    const books = await caches.open(BOOKS);
    await books.put(apiUrl(`/api/v1/books/${id}/bookmark?format=epub`), Response.json({ bookmark: body.bookmark, resume: null }));
    return null;
  }
}
function dropPlace(id: string, at?: number) {
  const places = read<Record<string, Place>>(PLACES, {});
  if (!places[id] || (at !== undefined && places[id].at !== at)) return;
  delete places[id];
  write(PLACES, places);
}

let sending: Promise<void> | null = null;
/** Send the places read without a connection, with their age: a newer one from another device stays. */
export function sendPlaces(): Promise<void> {
  if (!Object.keys(read<Record<string, Place>>(PLACES, {})).length) return Promise.resolve();
  sending ??= (async () => {
    for (const [id, { body, at }] of Object.entries(read<Record<string, Place>>(PLACES, {}))) {
      try {
        await apiPost(`/api/v1/books/${id}/bookmark`, { ...body, read_seconds_ago: Math.max(0, (Date.now() - at) / 1000) });
      } catch (error) {
        if (unreachable(error)) return;
      }
      dropPlace(id, at);
    }
  })().finally(() => { sending = null; });
  return sending;
}
