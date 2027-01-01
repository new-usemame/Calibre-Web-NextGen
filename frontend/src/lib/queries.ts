import type { ReaderBookmark } from "./readerResume";
import type { ReaderFontCatalog } from './readerFonts';
import { keepPreviousData, queryOptions, useQuery, useInfiniteQuery, useMutation, useQueryClient, useIsMutating } from '@tanstack/react-query';
import type { QueryClient } from '@tanstack/react-query';
import { useCallback, useEffect, useRef } from 'react';
import { refreshBookCoverViews } from './bookCoverCache';
import { inSavedOrder } from './dragSort';
import {
  apiGet, apiPost, apiPut, apiDelete, apiUpload, apiPostForm, apiPostDownload, ApiError,
  navigateToLogout, noteSessionIdentity, TASK_FINISHED,
  getMetadataProviders, setMetadataProviderActive,
} from './api';
import { forgetBooks, savePlace, sendPlaces } from './keptBooks';
import type { PickerBook } from './shelfPicker';
import { removeBookFromCache, applyBookEditToCache, applyReaderState, type ReaderState } from './scrollCache';
import { replaceCachedIdentity } from './identityCache';
import { captureNamedPreferencesOwner, namedPreferencesMutationOptions } from './namedPreferencesMutation';
import { advanceLibraryRevision, useLibraryRevision } from './libraryRevision';
import { beginImportWatch, getImportWatch } from './uploadImportStore';
import { settleByBatch, settleById, type BulkFailureDetail } from './bulkResults';
import { addShelfBooks } from './shelfAdd';
import { createEntityListQueryOptions, createPagedEntityListQueryOptions } from './entityListQueryOptions';
import type { EntityListPage } from './entityListQueryOptions';
import { dismissNoticeIdsInBatches } from './noticeDismissal';
import type { MetadataProvider, MetaSearchResponse, OtherEreader } from './api';
import type {
  CcPickerValues,
  Me, Book, BooksPage, BookDetail, ReadingStatus, EntityList, Shelf, ShelfDetail,
  SearchOptions, AdvancedSearchParams, AdvSearchResult, Account, ProfileUpdate,
  BookMetadata, MetadataUpdate, UploadResult, AdminUser, AboutInfo, TaskItem, IngestResult, AuthConfig,
  NoticeInbox, SignIn, KoboTwoWaySettings, KoboTwoWayBookState, KoboTwoWayUpdate,
  GlobalLibraryPage, LibraryModePayload, LibraryRemovalImpact, DeliveryDevice,
  DeviceDeliveryResult, MyLibraryIntroState,
  KoboSyncToken, KoreaderPairRequest,
  CcColumnsPage, CcTree, CcBooksPage, CcValueWriteResult,
} from './api';

/** Entity kinds the catalog can be filtered by. Singular here; the browse-list
 *  endpoints/routes use the plural (author -> authors). */
export type EntityKind = 'author' | 'series' | 'tag' | 'publisher' | 'language' | 'rating' | 'format';
export type ReadFilter = 'all' | 'read' | 'unread' | 'in_progress' | 'did_not_finish' | 'on_hold';
/** Discovery "views" — server-side ?filter= categories beyond read/unread. */
export type DiscoveryView = 'hot' | 'discover' | 'rated' | 'favorites' | 'archived';

/** Map a singular entity kind to its plural browse endpoint/route segment. */
export const ENTITY_PLURAL = {
  author: 'authors',
  series: 'series',
  tag: 'tags',
  publisher: 'publishers',
  language: 'languages',
  rating: 'ratings',
  format: 'formats',
} as const satisfies Record<EntityKind, string>;

export interface BooksQuery {
  tagPath?: string;
  page: number;
  perPage?: number;
  search?: string;
  sort?: string;
  readFilter?: ReadFilter;
  entityKind?: EntityKind;
  entityId?: string | number;
  /** Discovery view (hot/discover/rated/favorites/archived) — sent as ?filter=. */
  view?: DiscoveryView;
  /** SPA-only escape hatch: include this user's hidden books in Your Library. */
  showHidden?: boolean;
  /** Off while a saved default view drives the library from the advanced-search
   *  endpoint instead (#928) — the hook must still be called (hook order), but
   *  firing it would spend a request whose result is discarded. */
  enabled?: boolean;
}

export function useMe() {
  return useQuery<Me | null>({
    queryKey: ['me'],
    queryFn: async () => {
      try {
        const me = await apiGet<Me>('/api/v1/auth/me', { auth: 'public' });
        // App bootstrap runs this first, so by the time any protected call can
        // fail we know whether a real session exists to lose (#1074).
        noteSessionIdentity(!!me.role?.anonymous);
        return me;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null;
        throw err;
      }
    },
    retry: false,
    staleTime: 60000,
  });
}

/** Persist the user's sidebar customization (#585 v2): visibility toggles
 *  (flips the classic sidebar_view bitmask) and/or entry order. Seeds + refreshes
 *  the me-cache so the live sidebar re-renders immediately. */
export function useUpdateSidebar() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (vars: { visibility?: Record<string, boolean>; order?: string[] }) =>
      apiPost<{ sidebar: Record<string, boolean>; sidebar_order: string[] }>(
        '/api/v1/account/sidebar', vars),
    onSuccess: (data) => {
      queryClient.setQueryData<Me | null>(['me'], (prev) =>
        prev ? { ...prev, sidebar: data.sidebar, sidebar_order: data.sidebar_order } : prev);
      void queryClient.invalidateQueries({ queryKey: ['me'] });
    },
  });
}

/** Persist allowlisted boolean UI preferences and optimistically update /me.
 * Mutations from one hook instance are serialized so rapid toggles cannot leave
 * the server with an older request winning the race. */
export function useUpdateNamedPreferences() {
  const queryClient = useQueryClient();
  const owner = captureNamedPreferencesOwner(queryClient);
  const mutation = useMutation(namedPreferencesMutationOptions(queryClient, update =>
    apiPost<{ preferences: Record<string, boolean | null> }>(
      '/api/v1/account/preferences', { preferences: update.preferences, expected_user_id: update.ownerId })));
  return {
    ...mutation,
    mutate: (preferences: Record<string, boolean>, options?: Parameters<typeof mutation.mutate>[1]) =>
      mutation.mutate({ preferences, ...owner }, options),
    mutateAsync: (preferences: Record<string, boolean>, options?: Parameters<typeof mutation.mutateAsync>[1]) =>
      mutation.mutateAsync({ preferences, ...owner }, options),
  };
}

export interface CatalogCustomFieldsUpdate {
  expected_user_id: number;
  known_custom_column_ids: number[];
  custom_column_ids: number[];
  custom_column_labels: Record<string, string>;
}

/** Persist the selected scalar Calibre fields and their display labels. */
export function useUpdateCatalogCustomFields() {
  const queryClient = useQueryClient();
  return useMutation({
    // Each request writes the complete selection, so concurrent clicks must be
    // serialized; otherwise an older snapshot may arrive last and erase a
    // newer checkbox choice.
    scope: { id: 'catalog-custom-fields' },
    mutationFn: (update: CatalogCustomFieldsUpdate) => {
      const currentId = queryClient.getQueryData<Me | null>(['me'])?.id;
      if (currentId !== update.expected_user_id) {
        throw new Error('Account changed before custom fields could be saved');
      }
      return apiPost<{
        custom_field_ids: number[]; custom_field_labels: Record<string, string>;
      }>('/api/v1/account/catalog-custom-fields', update);
    },
    onError: (error, update) => {
      const ownerChanged = queryClient.getQueryData<Me | null>(['me'])?.id !== update.expected_user_id;
      if (ownerChanged || (error instanceof ApiError && (error.status === 400 || error.status === 409))) {
        void queryClient.invalidateQueries({ queryKey: ['me'] });
        void queryClient.invalidateQueries({ queryKey: ['books'] });
        void queryClient.invalidateQueries({ queryKey: ['adv-search'] });
      }
    },
    onMutate: (update: CatalogCustomFieldsUpdate) => ({ userId: update.expected_user_id }),
    onSuccess: (data, _update, savedFor) => {
      queryClient.setQueryData<Me | null>(['me'], (current) => current && current.id === savedFor?.userId ? {
        ...current,
        catalog: { ...current.catalog, default_filter: current.catalog?.default_filter ?? null,
          custom_field_ids: data.custom_field_ids,
          custom_field_labels: data.custom_field_labels },
      } : current);
    },
  });
}

export function useLogin() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (vars: { username: string; password: string; remember?: boolean }) =>
      apiPost<Me>('/api/v1/auth/login', vars, { auth: 'public' }),
    onSuccess: async (data) => {
      // Note the identity from the login response before publishing it. If the
      // session dies during the cache transition, the expiry classifier must
      // still know a real session was acquired (#824/#1067/#1074).
      noteSessionIdentity(!!data.role?.anonymous);
      // Keep /me null until all outgoing-account queries and the separate
      // catalogue scroll cache are gone. Publishing the incoming user first
      // let the authenticated tree render old, unscoped My Library data while
      // an unawaited root-by-root purge caught up.
      await replaceCachedIdentity(queryClient, data);
      void queryClient.invalidateQueries({ queryKey: ['me'] });
    },
  });
}

export interface MagicLinkSession {
  token: string;
  /** What a signed-in person compares or types, like K7M4-QX2P. */
  user_code: string;
  verify_url: string;
  qrcode: string;
  expires_in_minutes: number;
}

export type MagicLinkPoll =
  | { status: 'not_verified' }
  | { status: 'denied' }
  | { status: 'expired' }
  | { status: 'not_found' }
  | { status: 'success'; user: Me };

/** Start a magic-link (remote) login session: mint a token + QR for this device. */
export function useMagicLinkStart() {
  return useMutation({
    mutationFn: () => apiPost<MagicLinkSession>('/api/v1/auth/magic-link/start', undefined, { auth: 'public' }),
  });
}

/** Poll a magic-link token until another signed-in device authorises it. On
 *  success the session cookie is set server-side; we seed the me-cache so the
 *  app flips to the authenticated tree. */
export function useMagicLinkPoll() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (token: string) =>
      apiPost<MagicLinkPoll>('/api/v1/auth/magic-link/poll', { token }, { auth: 'public' }),
    onSuccess: async (data) => {
      if (data.status === 'success') {
        // Same ordered identity boundary as password login.
        noteSessionIdentity(!!data.user.role?.anonymous);
        await replaceCachedIdentity(queryClient, data.user);
        void queryClient.invalidateQueries({ queryKey: ['me'] });
      }
    },
  });
}

/** A short strip of random books for the library "Discover" section. `nonce`
 *  lets the caller reshuffle (bump it to refetch a fresh random set). Reuses the
 *  same server-side discover filter as the full /discover view. */
export interface DiscoverSourceSettings {
  source: string;
  available: boolean;
  sources: { value: string; name: string; kind: 'library' | 'shelf' | 'smart' }[];
}

export function useDiscoverSource(enabled = true) {
  const me = useMe().data;
  return useQuery<DiscoverSourceSettings>({
    queryKey: ['account', 'discover-source', me?.id],
    queryFn: ({ signal }) => apiGet<DiscoverSourceSettings>('/api/v1/account/discover-source', { signal }),
    enabled: enabled && !!me && !me.role.anonymous,
    staleTime: 0,
    refetchOnWindowFocus: false,
  });
}

export function useSaveDiscoverSource() {
  const qc = useQueryClient();
  const me = useMe().data;
  return useMutation({
    mutationKey: ['discover-source-save'],
    mutationFn: (source: string) => apiPut<DiscoverSourceSettings>('/api/v1/account/discover-source', { source }),
    onMutate: async () => {
      await Promise.all([
        qc.cancelQueries({ queryKey: ['discover-strip'] }),
        qc.cancelQueries({ queryKey: ['books'] }),
        qc.cancelQueries({ queryKey: ['account', 'discover-source', me?.id] }),
      ]);
    },
    onSuccess: (settings) => {
      qc.setQueryData(['account', 'discover-source', me?.id], settings);
    },
    onSettled: async () => {
      await Promise.all([
        qc.invalidateQueries({ queryKey: ['discover-strip'] }),
        qc.invalidateQueries({ queryKey: ['books'] }),
      ]);
    },
  });
}

export function useDiscover(count: number, nonce: number) {
  const me = useMe().data;
  const source = useDiscoverSource();
  const saving = useIsMutating({ mutationKey: ['discover-source-save'] }) > 0;
  const query = useQuery<BooksPage>({
    queryKey: ['discover-strip', me?.id, source.data?.source, source.data?.available, count, nonce],
    queryFn: ({ signal }) => apiGet<BooksPage>(`/api/v1/books?filter=discover&per_page=${count}`, { signal }),
    enabled: !!me && (me.role.anonymous || !!source.data) && !saving,
    placeholderData: (previous, previousQuery) =>
      previousQuery && previousQuery.queryKey[1] === me?.id && previousQuery.queryKey[2] === source.data?.source
        && previousQuery.queryKey[3] === source.data?.available ? previous : undefined,
    staleTime: 0,
    refetchOnWindowFocus: false,
  });
  return { ...query,
    isLoading: query.isLoading || !me || (!me.role.anonymous && source.isPending),
    error: query.error ?? source.error,
  };
}

export function useAuthConfig() {
  return useQuery<AuthConfig>({
    queryKey: ['auth-config'],
    queryFn: () => apiGet<AuthConfig>('/api/v1/auth/config', { auth: 'public' }),
    staleTime: Infinity,
  });
}

export function useRegister() {
  return useMutation({
    mutationFn: (vars: { name: string; email: string }) =>
      apiPost<{ ok: boolean; message: string }>('/api/v1/auth/register', vars, { auth: 'public' }),
  });
}

export function useForgotPassword() {
  return useMutation({
    mutationFn: (username: string) =>
      apiPost<{ ok: boolean; message: string }>('/api/v1/auth/forgot', { username }, { auth: 'public' }),
  });
}

export function useLogout() {
  return useMutation({
    // Whoever uses this browser next doesn't get to read the last one's books.
    mutationFn: () => sendPlaces().then(forgetBooks).catch(() => undefined).then(() => navigateToLogout()),
  });
}

export function useBooks(q: BooksQuery) {
  const revision = useLibraryRevision();
  const me = useMe().data;
  const discoverSource = useDiscoverSource(q.view === 'discover');
  const savingSource = useIsMutating({ mutationKey: ['discover-source-save'] }) > 0;
  const {
    page, perPage = 24, search = '', sort = 'new', readFilter = 'all',
    entityKind, entityId, tagPath, view, showHidden = false, enabled = true,
  } = q;
  const params = new URLSearchParams();
  params.set('page', String(page));
  params.set('per_page', String(perPage));
  params.set('sort', sort);
  if (tagPath !== undefined) params.set('tag_path', tagPath);
  // The API's search path is separate from entity/read filtering, so `search`
  // is only sent in the unfiltered library view.
  //
  // TopBar suggestions independently search the unfiltered library.
  // Submitting navigates there, even when typed over a shelf or entity.
  if (search && !entityKind && !view) params.set('search', search);
  // A discovery view (hot/discover/rated/favorites/archived) owns ?filter=;
  // otherwise the read/unread segmented control does.
  if (view) params.set('filter', view);
  else if (readFilter !== 'all') params.set('filter', readFilter);
  if (showHidden && !entityKind && !view) params.set('show_hidden', '1');
  if (entityKind && entityId !== undefined && entityId !== '') {
    params.set(entityKind === 'rating' && me && !me.role.anonymous ? 'personal_rating' : entityKind, String(entityId));
  }
  const query = useQuery<BooksPage>({
    queryKey: ['books', page, perPage, search, sort, readFilter,
      entityKind ?? '', entityId ?? '', view ?? '', tagPath ?? '', showHidden, me?.id, me?.library_mode, revision,
      view === 'discover' ? discoverSource.data?.source : '',
      view === 'discover' ? discoverSource.data?.available : true],
    queryFn: ({ signal }) => apiGet<BooksPage>(`/api/v1/books?${params.toString()}`, { signal }),
    placeholderData: view === 'discover' ? undefined : (prev) => prev,
    enabled: enabled && (view !== 'discover' || (!!me && (me.role.anonymous || !!discoverSource.data) && !savingSource)),
  });
  return { ...query,
    isLoading: query.isLoading || (view === 'discover' && (!me || (!me.role.anonymous && discoverSource.isPending))),
    error: query.error ?? (view === 'discover' ? discoverSource.error : null),
  };
}

export interface GlobalLibraryQuery {
  page: number;
  perPage?: number;
  search?: string;
  sort?: string;
  filter?: 'all' | 'not_in_my_library';
  /** Only this author's or series' books. */
  of?: { kind: 'author' | 'series'; id: string } | null;
  enabled?: boolean;
}

export function useGlobalLibrary(q: GlobalLibraryQuery) {
  const params = new URLSearchParams({
    page: String(q.page), per_page: String(q.perPage ?? 24),
    sort: q.sort ?? 'new', filter: q.filter ?? 'all',
  });
  if (q.search) params.set('search', q.search);
  if (q.of) params.set(q.of.kind, q.of.id);
  return useQuery<GlobalLibraryPage>({
    enabled: q.enabled ?? true,
    queryKey: ['global-library', q.page, q.perPage ?? 24, q.search ?? '', q.sort ?? 'new', q.filter ?? 'all', q.of?.kind ?? '', q.of?.id ?? ''],
    queryFn: () => apiGet<GlobalLibraryPage>(`/api/v1/library/global?${params.toString()}`),
    placeholderData: keepPreviousData,
    retry: false,
  });
}

const LIBRARY_VIEW_QUERIES = new Set([
  'books', 'adv-search', 'global-library', 'book', 'book-shelves',
  'shelf', 'shelves', 'magicshelf', 'magicshelves', 'entities',
  'discover-strip', 'account', 'me', 'about', 'tag-tree',
]);

export async function refreshLibraryViews(qc: QueryClient): Promise<void> {
  const catalogQuery = (query: { queryKey: readonly unknown[] }) =>
    query.queryKey[0] === 'books' || query.queryKey[0] === 'adv-search';
  // Cancel before changing revision: an old request must not land beside the
  // new membership. The next catalog render fetches page 1 under its new key.
  await qc.cancelQueries({ predicate: catalogQuery });
  advanceLibraryRevision();
  await qc.invalidateQueries({ predicate: (query) =>
    LIBRARY_VIEW_QUERIES.has(String(query.queryKey[0])) });
}

function setGlobalMembership(qc: QueryClient, bookId: number, owned: boolean) {
  qc.setQueriesData<GlobalLibraryPage>({ queryKey: ['global-library'] }, (page) => page ? {
    ...page,
    items: page.items.map((book) => book.id === bookId ? { ...book, in_my_library: owned } : book),
  } : page);
}

function setBookMembership(qc: QueryClient, bookId: number, owned: boolean) {
  qc.setQueryData<BookDetail>(['book', String(bookId)], (book) => book ? {
    ...book,
    in_my_library: owned,
  } : book);
}

/** Refetch every view that lists or counts books through the per-user
 *  visibility filter: the catalog, the global library, and each shelf and
 *  smart-shelf listing and count — the sidebar badges included. Any mutation
 *  that changes whether the current user can see a book (archive, hide,
 *  delete, merge, My Library membership) calls this, so no badge keeps
 *  counting a book its shelf no longer shows (#2235). */
function invalidateBookVisibilityViews(qc: QueryClient) {
  for (const key of ['books', 'global-library', 'shelves', 'shelf', 'magicshelf', 'magicshelves', 'tag-tree']) {
    void qc.invalidateQueries({ queryKey: [key] });
  }
}

export function useAddToMyLibrary() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (bookId: number) => apiPut<{ in_my_library: true }>(`/api/v1/books/${bookId}/my-library`),
    onMutate: async (bookId) => {
      await Promise.all([
        qc.cancelQueries({ queryKey: ['global-library'] }),
        qc.cancelQueries({ queryKey: ['book', String(bookId)] }),
      ]);
      const previous = qc.getQueriesData<GlobalLibraryPage>({ queryKey: ['global-library'] });
      const previousDetail = qc.getQueryData<BookDetail>(['book', String(bookId)]);
      setGlobalMembership(qc, bookId, true);
      setBookMembership(qc, bookId, true);
      return { previous, previousDetail };
    },
    onError: (_error, bookId, context) => {
      context?.previous.forEach(([key, value]) => qc.setQueryData(key, value));
      if (context?.previousDetail !== undefined) {
        qc.setQueryData(['book', String(bookId)], context.previousDetail);
      }
    },
    // A transport error may follow a committed write. Reconcile after the
    // optimistic rollback too, including catalog scroll snapshots.
    onSettled: () => refreshLibraryViews(qc),
  });
}

export function useMyLibraryRemovalImpact() {
  return useMutation({
    mutationFn: (bookId: number) => apiGet<LibraryRemovalImpact>(`/api/v1/books/${bookId}/my-library`),
  });
}

export function useRemoveFromMyLibrary() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (bookId: number) => apiDelete<LibraryRemovalImpact & { in_my_library: false }>(
      `/api/v1/books/${bookId}/my-library`),
    onMutate: async (bookId) => {
      await Promise.all([
        qc.cancelQueries({ queryKey: ['books'] }),
        qc.cancelQueries({ queryKey: ['book', String(bookId)] }),
      ]);
      const previous = qc.getQueriesData<BooksPage>({ queryKey: ['books'] });
      const previousDetail = qc.getQueryData<BookDetail>(['book', String(bookId)]);
      qc.setQueriesData<BooksPage>({ queryKey: ['books'] }, (page) => page ? {
        ...page, items: page.items.filter((book) => book.id !== bookId),
        total: Math.max(0, page.total - 1),
      } : page);
      setGlobalMembership(qc, bookId, false);
      setBookMembership(qc, bookId, false);
      return { previous, previousDetail };
    },
    onError: (_error, bookId, context) => {
      context?.previous.forEach(([key, value]) => qc.setQueryData(key, value));
      if (context?.previousDetail !== undefined) {
        qc.setQueryData(['book', String(bookId)], context.previousDetail);
      }
    },
    // Unknown outcomes still require a new catalog revision: the server
    // may have removed the book before its response connection was lost.
    onSettled: () => refreshLibraryViews(qc),
  });
}

export function useClearMyCover(bookId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiDelete(`/api/v1/books/${bookId}/my-cover`),
    onSuccess: () => refreshBookCoverViews(qc, bookId),
  });
}

export function useUpdateLibraryMode() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (change: { mode: LibraryModePayload['library_mode'] } | { auto_add_new_books: boolean }) =>
      apiPost<LibraryModePayload>('/api/v1/account/library-mode', change),
    onSuccess: async (payload) => {
      qc.setQueryData<Me | null>(['me'], (me) => me ? { ...me, ...payload } : me);
      qc.setQueryData<Account>(['account'], (account) => account ? { ...account, ...payload } : account);
      await refreshLibraryViews(qc);
      void qc.invalidateQueries({ queryKey: ['me'] });
    },
  });
}

export function useDismissMyLibraryIntro() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<LibraryModePayload>('/api/v1/account/my-library-intro/dismiss'),
    onSuccess: (payload) => {
      qc.setQueryData<Me | null>(['me'], (me) => me ? { ...me, ...payload } : me);
      qc.setQueryData<Account>(['account'], (account) => account ? { ...account, ...payload } : account);
    },
  });
}

// ── Custom columns (browse by tag-like column) ───────────────────────────────

/** Browsable custom columns (tag-like text/enumeration), with their hierarchy
 *  status. Empty items = the library has no browsable columns (or the caller
 *  hid every one on their profile page). */
export function useColumns(enabled = true) {
  return useQuery<CcColumnsPage>({
    queryKey: ['cc-columns'],
    queryFn: () => apiGet<CcColumnsPage>('/api/v1/columns'),
    enabled,
    staleTime: 60000,
  });
}

/** The nodes of one custom column. For a hierarchical column that is the
 *  nested tree; for a flat one a one-level list of whole values. The response's
 *  `column.hierarchical` tells the caller which, so one renderer covers both. */
export function useCcTree(colId: string | number, enabled = true) {
  return useQuery<CcTree>({
    queryKey: ['cc-tree', String(colId)],
    queryFn: () => apiGet<CcTree>(`/api/v1/columns/${colId}/tree`),
    enabled,
    staleTime: 60000,
  });
}

export function useCcPickerValues(colId: number) {
  return useQuery<CcPickerValues>({
    queryKey: ['cc-picker', colId],
    queryFn: () => apiGet<CcPickerValues>(`/ajax/get_cc_tree/${colId}`),
    staleTime: 0,
  });
}

/** Editing a custom column's VALUES (rename/merge/delete/move/create).
 *
 *  Every mutation re-reads the tree: a value may change shape (a move can make
 *  a flat column hierarchical), so the cached node list is the thing most
 *  likely to be wrong afterwards. Books are invalidated too because a delete
 *  removes the value from them.
 *
 *  `confirm_merges` is only ever sent as literal `true`. The value column is
 *  UNIQUE, so landing on a taken spelling is a merge, and a merge cannot be
 *  undone -- the same opt-in rule the tag editor follows. */
function invalidateCcViews(qc: QueryClient) {
  void qc.invalidateQueries({ queryKey: ['cc-tree'] });
  void qc.invalidateQueries({ queryKey: ['cc-books'] });
  void qc.invalidateQueries({ queryKey: ['cc-columns'] });
  void qc.invalidateQueries({ queryKey: ['entities'] });
  void qc.invalidateQueries({ queryKey: ['books'] });
}

export interface RenameCcValueInput {
  path: string;
  newName: string;
  confirmMerges?: boolean;
}

export function useRenameCcValue(colId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, newName, confirmMerges }: RenameCcValueInput) =>
      apiPost<CcValueWriteResult>(
        `/api/v1/columns/${colId}/values/rename`,
        confirmMerges === true
          ? { path, new_name: newName, confirm_merges: true }
          : { path, new_name: newName },
      ),
    onSuccess: () => invalidateCcViews(qc),
  });
}

export function useMergeCcValues(colId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ paths, into }: { paths: string[]; into: string }) =>
      apiPost<CcValueWriteResult>(`/api/v1/columns/${colId}/values/merge`, { paths, into }),
    onSuccess: () => invalidateCcViews(qc),
  });
}

export function useDeleteCcValues(colId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (paths: string[]) =>
      apiPost<CcValueWriteResult>(`/api/v1/columns/${colId}/values/delete`, { paths }),
    onSuccess: () => invalidateCcViews(qc),
  });
}

export function useMoveCcValue(colId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, newParent }: { path: string; newParent: string }) =>
      apiPost<CcValueWriteResult>(`/api/v1/columns/${colId}/values/move`,
        { path, new_parent: newParent }),
    onSuccess: () => invalidateCcViews(qc),
  });
}

/** Move one value one place up or down among its own siblings.
 *
 *  The only value operation that changes no stored value: no book is touched
 *  and no value is rewritten, so there is no merge to confirm and nothing to
 *  undo. A move cannot cross a level -- the server orders it against the node's
 *  own sibling list -- and it answers 409 if the value is already at the end it
 *  was asked to reach, which is what a stale tree looks like. */
export function useReorderCcValue(colId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, direction }: { path: string; direction: 'up' | 'down' }) =>
      apiPost<CcValueWriteResult>(`/api/v1/columns/${colId}/values/reorder`,
        { path, direction }),
    onSuccess: () => invalidateCcViews(qc),
  });
}

export function useCreateCcValue(colId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    /* `after` places the new value immediately below that sibling -- the same
     * level, not under it. Sent by the per-row create button; the bottom
     * Create-new omits it and the value sorts alphabetically among its peers,
     * which is the predictable default when the user has said nothing about
     * where it should go. */
    mutationFn: ({ path, after }: { path: string; after?: string }) =>
      apiPost<CcValueWriteResult>(`/api/v1/columns/${colId}/values/create`,
        after ? { path, after } : { path }),
    onSuccess: () => invalidateCcViews(qc),
  });
}

/** One page of books under a node of a custom column. An empty `path` lists
 *  every book carrying any value in the column. */
export function useCcBooks(
  colId: string | number, path: string, page: number, enabled = true,
) {
  return useQuery<CcBooksPage>({
    queryKey: ['cc-books', String(colId), path, page],
    queryFn: () => {
      const params = new URLSearchParams({ page: String(page) });
      if (path) params.set('path', path);
      return apiGet<CcBooksPage>(`/api/v1/columns/${colId}/books?${params.toString()}`);
    },
    enabled,
    staleTime: 60000,
    placeholderData: keepPreviousData,
  });
}

/** Fetch an entity-browse list (authors/series/tags/publishers/languages).
 *  `plural` is the endpoint segment (e.g. "authors"). */
export function useEntityList(plural: string) {
  const me = useMe().data;
  const endpoint = plural === 'ratings' && me && !me.role.anonymous ? 'personal-ratings' : plural;
  const options = createEntityListQueryOptions(endpoint,
    () => apiGet<EntityList>(`/api/v1/${endpoint}`));
  return useQuery<EntityList>({ ...options, queryKey: [...options.queryKey, me?.id] });
}

/** Authors, series and publishers browse in pages; other useEntityList callers stay full-list. */
export function usePagedEntityList(plural: string, q: string, minimum: number | null, enabled: boolean) {
  const me = useMe().data;
  return useInfiniteQuery({
    ...createPagedEntityListQueryOptions(plural, q, minimum, me?.id,
      (url, signal) => apiGet<EntityListPage>(url, { signal }), enabled),
    // Keep the filter controls mounted while a new filter's first page loads.
    placeholderData: keepPreviousData,
  });
}

/** The tag a rename collided with, carried on the 409 so the caller can offer
 *  to merge into it rather than showing a dead end (#973). */
export interface TagConflict { id: number; name: string; count: number }

export interface TagWriteResult {
  id: number;
  name: string;
  /** Present when the rename was resolved by folding this tag into another. */
  merged?: boolean;
  deleted?: boolean;
  /** How many books moved (merge) or lost the tag (delete). */
  books?: number;
  /** The clean-up rule this edit added, when an admin ticked "Also add a rule". */
  rule?: { incoming: string; targets: string[] };
}

/** Read the conflicting tag off a failed rename, or null if this wasn't one. */
export function tagConflictOf(error: unknown): TagConflict | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const conflict = error.detail?.conflict as TagConflict | undefined;
  return conflict && typeof conflict.id === 'number' ? conflict : null;
}

function invalidateTagViews(qc: ReturnType<typeof useQueryClient>) {
  void qc.invalidateQueries({ queryKey: ['tag-tree'] });
  // 'entities' un-suffixed: a merge or delete REMOVES a row from the all-tags
  // browse list, so that list must refetch too — not just the tag's own page.
  void qc.invalidateQueries({ queryKey: ['entities'] });
  void qc.invalidateQueries({ queryKey: ['books'] });
  void qc.invalidateQueries({ queryKey: ['book'] });
  void qc.invalidateQueries({ queryKey: ['metadata'] });
}

/** Rename (or, on a collision, merge) one tag or publisher for every linked book. */
export function useRenameValue(plural: 'tags' | 'publishers', id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    // `merge` is only sent when explicitly true — the server refuses anything
    // else. `add_rule` likewise: the rule only exists when the box was ticked.
    mutationFn: ({ name, merge, addRule }: { name: string; merge?: boolean; addRule?: boolean }) =>
      apiPost<TagWriteResult>(`/api/v1/${plural}/${id}`, {
        name,
        ...(merge === true ? { merge: true } : {}),
        ...(addRule === true ? { add_rule: true } : {}),
      }),
    onSuccess: () => invalidateTagViews(qc),
  });
}

export function useRenameTag(id: string | number) {
  return useRenameValue('tags', id);
}

export function useDeleteTag(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (addRule?: boolean) =>
      apiDelete<TagWriteResult>(`/api/v1/tags/${id}${addRule === true ? '?add_rule=1' : ''}`),
    onSuccess: () => invalidateTagViews(qc),
  });
}

export function useBook(id: string | number) {
  return useQuery<BookDetail>({
    queryKey: ['book', String(id)],
    queryFn: () => apiGet<BookDetail>(`/api/v1/books/${id}`),
  });
}

/** One book was marked, starred or rated. Restarting the lists from page 1 cost readers their place (#3463), so
 *  the card changes where it stands, here and in the lists Back returns to. A list it left has shifted by one:
 *  its cached pages go, and the page on screen is read again to fill the gap. */
export async function refreshReaderState(qc: QueryClient, id: string | number, state: ReaderState): Promise<void> {
  const catalogQuery = (query: { queryKey: readonly unknown[] }) =>
    query.queryKey[0] === 'books' || query.queryKey[0] === 'adv-search';
  // Discover is a random draw: reading it again would deal other books.
  const discover = (query: { queryKey: readonly unknown[] }) =>
    query.queryKey[0] === 'books' && query.queryKey[8] === 'discover';
  // An older answer must not put the old state back.
  await qc.cancelQueries({ predicate: (query) => catalogQuery(query) && !discover(query) });
  applyReaderState(Number(id), state);
  qc.removeQueries({ predicate: catalogQuery, type: 'inactive' });
  await qc.invalidateQueries({ predicate: (query) =>
    LIBRARY_VIEW_QUERIES.has(String(query.queryKey[0])) && !discover(query) });
}

const readState = (status: ReadingStatus): ReaderState =>
  ({ read_status: status, read: status === 'finished', in_progress: status === 'in_progress' });

export function useSetReadingStatus(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (status: ReadingStatus) =>
      apiPost<{ status: ReadingStatus }>(`/api/v1/books/${id}/read-status`, { status }),
    onSuccess: ({ status }) => refreshReaderState(qc, id, readState(status)),
  });
}

export function useToggleRead(id: string | number) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (read: boolean) =>
      apiPost<{ read: boolean }>(`/api/v1/books/${id}/read`, { read }),
    onSuccess: ({ read }) => refreshReaderState(queryClient, id, readState(read ? 'finished' : 'unread')),
  });
}

/** Remove the local Reading marker while retaining every saved position. */
export function useStopReading(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<{ ok: boolean; changed: boolean }>(`/api/v1/books/${id}/stop-reading`),
    onSuccess: () => {
      for (const queryKey of [['book', String(id)], ['reading-sources', String(id)], ['books'], ['magicshelves'], ['magicshelf']]) {
        void qc.invalidateQueries({ queryKey });
      }
    },
  });
}

/** Clear this user's saved reading position for a book on the web reader, Kobo
 *  and KOReader together (#2831). The read status is left as it is. */
export function useClearReadingPosition(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<{ ok: boolean; cleared: number }>(`/api/v1/books/${id}/clear-position`),
    onSuccess: () => {
      for (const queryKey of [['book', String(id)], ['reading-sources', String(id)], ['books'], ['magicshelves'], ['magicshelf']]) {
        void qc.invalidateQueries({ queryKey });
      }
    },
  });
}

/** Record a new-UI reader open, as the classic /read route does (#2750): the
 *  server moves the book onto Currently Reading (a finished book stays
 *  finished) and counts a session only on that transition. */
export function useRecordReaderOpen(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (format?: string) => apiPost<{ ok: boolean }>(`/api/v1/books/${id}/reader-open`, { format }),
    onSuccess: () => {
      for (const queryKey of [['book', String(id)], ['reading-sources', String(id)], ['books'], ['magicshelves'], ['magicshelf']]) {
        void qc.invalidateQueries({ queryKey });
      }
    },
  });
}

/** Star/unstar a book for the current user. Server is presence-based; we just
 *  refetch the detail so the star reflects the new state. */
export function useToggleFavorite(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<{ favorited: boolean }>(`/api/v1/books/${id}/favorite`),
    onSuccess: ({ favorited }) => refreshReaderState(qc, id, { favorited }),
  });
}

/** Archive/unarchive (sync-pause). */
export function useToggleArchived(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<{ archived: boolean }>(`/api/v1/books/${id}/archived`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['book', String(id)] });
      invalidateBookVisibilityViews(qc);
    },
  });
}

/** Hide/unhide for the current user (hide gated server-side on the admin flag). */
export function useToggleHidden(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (hidden: boolean) =>
      apiPost<{ hidden: boolean }>(`/api/v1/books/${id}/hidden`, { hidden }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['book', String(id)] });
      invalidateBookVisibilityViews(qc);
    },
  });
}

/** Email a book to the user's e-reader (optionally converting / to other addresses). */
export function useSendToEreader(id: string | number) {
  return useMutation({
    mutationFn: (v: { format: string; convert?: boolean; emails?: string }) =>
      apiPost<{ ok: boolean; message: string }>(`/api/v1/books/${id}/send`, v),
  });
}

/** Other users' eReaders the send panel can offer. The server only lists them
 *  for an admin; everyone else gets an empty list (#2296). */
export function useOtherEreaders(enabled: boolean) {
  return useQuery<{ others: OtherEreader[] }>({
    queryKey: ['send-recipients'],
    queryFn: () => apiGet<{ others: OtherEreader[] }>('/api/v1/send-recipients'),
    enabled,
    staleTime: 60000,
  });
}

/** Active Kobo/KOReader devices that can pull queued books on their next sync. */
export function useActiveDeliveryDevices(enabled = true) {
  return useQuery<{ devices: DeliveryDevice[] }>({
    queryKey: ['annotation-devices', 'active'],
    queryFn: () => apiGet<{ devices: DeliveryDevice[] }>(
      '/api/annotations/devices?active=true'),
    enabled,
    staleTime: 30000,
    select: (payload) => ({
      devices: payload.devices.filter((device) => device.can_receive_books),
    }),
  });
}

/** Queue one idempotent pull delivery for a reader owned by this user. */
export function useQueueDeviceDelivery(id: string | number) {
  return useMutation({
    mutationFn: (device: string) =>
      apiPost<DeviceDeliveryResult>(`/api/v1/books/${id}/device-deliveries`, { device }),
  });
}

/** Queue a selection for one of this user's readers. Books that are already on
 *  it, or already waiting for it, count as done and are tallied apart. */
export function useSendBooksToDevice() {
  return useMutation({
    mutationFn: async ({ ids, device }: { ids: number[]; device: string }) => {
      let alreadyThere = 0;
      // 200 is cps.api.actions.BATCH_MEMBERSHIP_LIMIT.
      const result = await settleByBatch(ids, 200, async (bookIds) => {
        const { results } = await apiPost<{ results: Array<{
          book_id: number; status: 'succeeded' | 'failed'; state?: string;
          error?: { code: string; message: string };
        }> }>('/api/v1/device-deliveries/batch', { device, book_ids: bookIds });
        const done = results.filter((item) => item.status === 'succeeded');
        const failed = results.filter((item) => item.status === 'failed');
        alreadyThere += done.filter((item) => item.state === 'already_on_device').length;
        return {
          succeededIds: done.map((item) => item.book_id),
          failedIds: failed.map((item) => item.book_id),
          failureDetails: failed.map((item) => ({
            id: item.book_id, code: item.error?.code, message: item.error?.message ?? '',
          })),
        };
      });
      return { ...result, alreadyThere };
    },
  });
}

// ── Shelves ──────────────────────────────────────────────────────────────────

export function useShelves(options?: { enabled?: boolean }) {
  return useQuery<{ items: Shelf[] }>({
    queryKey: ['shelves'],
    queryFn: () => apiGet<{ items: Shelf[] }>('/api/v1/shelves'),
    staleTime: 30000,
    enabled: options?.enabled ?? true,
  });
}

// A new revision starts a fresh result set after bulk changes. Do not reuse
// pre-mutation pages in the local accumulator; pages already skip placeholders.
export function useShelf(
  id: string | number | undefined,
  page = 1,
  sort = 'stored',
  revision = 0,
  perPage = 24,
  /** Lets a caller hold the first request until it knows its page size (#980). */
  ready = true,
) {
  return useQuery<ShelfDetail>({
    // perPage stays LAST: placeholderData reads positions 1 and 2, and the
    // invalidations elsewhere match on the ['shelf', id] prefix.
    queryKey: ['shelf', String(id), sort, page, revision, perPage],
    queryFn: () => {
      const params = new URLSearchParams({
        page: String(page),
        per_page: String(perPage),
        sort,
      });
      return apiGet<ShelfDetail>(`/api/v1/shelves/${id}?${params.toString()}`);
    },
    enabled: id !== undefined && id !== '' && ready,
    // Keep the previous page's rows only while paging within the SAME shelf and
    // sort. Never carry rows across either identity change (#612/#2059).
    placeholderData: (prev, prevQuery) =>
      prevQuery
      && String(prevQuery.queryKey[1]) === String(id)
      && prevQuery.queryKey[2] === sort
        ? prev
        : undefined,
  });
}

interface ShelfAvailableBooksPage {
  items: PickerBook[];
  page: number;
  total: number;
  has_more: boolean;
}

/** Paged, searchable library list for the shelf "Add books" picker. */
export function useShelfAvailableBooks(shelfId: string | number, query: string, enabled = true) {
  return useInfiniteQuery({
    queryKey: ['shelf-available-books', String(shelfId), query],
    initialPageParam: 1,
    queryFn: ({ pageParam, signal }): Promise<ShelfAvailableBooksPage> => {
      const params = new URLSearchParams({ page: String(pageParam) });
      if (query) params.set('query', query);
      return apiGet<ShelfAvailableBooksPage>(
        `/api/v1/shelves/${shelfId}/available-books?${params.toString()}`, { signal });
    },
    getNextPageParam: (last) => (last.has_more ? last.page + 1 : undefined),
    enabled,
    // Always re-check shelf membership when the picker is reopened.
    staleTime: 0,
    gcTime: 0,
  });
}

/** Shelf ids (among the user's visible shelves) that currently contain a book. */
export function useBookShelves(bookId: string | number, options?: { enabled?: boolean }) {
  return useQuery<{ shelf_ids: number[] }>({
    queryKey: ['book-shelves', String(bookId)],
    queryFn: () => apiGet<{ shelf_ids: number[] }>(`/api/v1/books/${bookId}/shelves`),
    enabled: options?.enabled ?? true,
  });
}

export function useCreateShelf() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { name: string; is_public?: boolean; kobo_sync?: boolean; opds_expose?: boolean }) =>
      apiPost<Shelf>('/api/v1/shelves', vars),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['shelves'] }),
  });
}

export function useUpdateShelf(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { name?: string; is_public?: boolean; kobo_sync?: boolean; opds_expose?: boolean }) =>
      apiPost<Shelf>(`/api/v1/shelves/${id}`, vars),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['shelves'] });
      void qc.invalidateQueries({ queryKey: ['shelf', String(id)] });
    },
  });
}

export function useDeleteShelf() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiPost(`/api/v1/shelves/${id}/delete`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['shelves'] }),
  });
}

/** Persist a new book order for a shelf (full ordered id list). */
export function useReorderShelfBooks(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (order: number[]) => apiPost<{ ok: boolean }>(`/api/v1/shelves/${id}/order`, { order }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['shelf', String(id)] }),
  });
}

/** Add every book of a series to a shelf (series_index order). */
export function useAddSeriesToShelf() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { shelfId: number; seriesId: number }) =>
      apiPost<{ added: number }>(`/api/v1/shelves/${v.shelfId}/series/${v.seriesId}`),
    onSuccess: (_d, v) => {
      void qc.invalidateQueries({ queryKey: ['shelf', String(v.shelfId)] });
      void qc.invalidateQueries({ queryKey: ['shelves'] });
    },
  });
}

// ── Admin (user management) ──────────────────────────────────────────────────

export function useAdminUsers(enabled = true) {
  return useQuery<{ items: AdminUser[]; ldap: boolean }>({
    queryKey: ['admin-users'],
    enabled,
    queryFn: () => apiGet<{ items: AdminUser[]; ldap: boolean }>('/api/v1/admin/users'),
  });
}

export interface NewUser {
  name: string;
  password: string;
  email?: string;
  kindle_mail?: string;
  roles?: Record<string, boolean>;
  locale?: string;
  default_language?: string;
}

export function useCreateAdminUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: NewUser) => apiPost<AdminUser>('/api/v1/admin/users', v),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['admin-users'] }),
  });
}

export function useResetAdminUserPassword() {
  return useMutation({
    mutationFn: (id: number) =>
      apiPost<{ ok: boolean; message: string }>(`/api/v1/admin/users/${id}/reset-password`),
  });
}

export interface MailConfig {
  mail_server: string;
  mail_port: number;
  mail_use_ssl: number;
  mail_login: string;
  mail_from: string;
  mail_size_mb: number;
  mail_filename_template: string;
  mail_server_type: number;
  has_password: boolean;
  /** Whether the saved settings are enough for the app to send mail (#2771). */
  mail_configured: boolean;
  /** Whether Gmail OAuth (classic page only) has been authorised. */
  gmail_authorised: boolean;
}

export interface MailTestResult { ok: boolean; email: string; message: string }

/** Queue a test email to the signed-in admin's own address (#2771). */
export function useSendTestMail() {
  return useMutation({
    mutationFn: () => apiPost<MailTestResult>('/api/v1/admin/mailsettings/test', {}),
  });
}

export function useMailConfig() {
  return useQuery<MailConfig>({
    queryKey: ['admin-mail'],
    queryFn: () => apiGet<MailConfig>('/api/v1/admin/mailsettings'),
  });
}

export function useUpdateMailConfig() {
  const qc = useQueryClient();
  return useMutation({
    // mail_password is write-only; omit it to keep the existing one.
    mutationFn: (vars: Partial<MailConfig> & { mail_password?: string }) =>
      apiPost<MailConfig>('/api/v1/admin/mailsettings', vars),
    onSuccess: (data) => {
      qc.setQueryData(['admin-mail'], data);
      void qc.invalidateQueries({ queryKey: ['me'] });
    },
  });
}

// --- Deep auth/security config (login type / LDAP / OAuth / SSL / reverse-proxy)
// Secrets are write-only: GET returns has_password / has_secret booleans only.
export interface IdName { id: number; name: string }
export interface SecurityLdap {
  provider_url: string; port: number; encryption: number; authentication: number;
  serv_username: string; has_password: boolean; auto_create_users: boolean;
  dn: string; user_object: string; member_user_object: string;
  group_object_filter: string; group_members_field: string; group_name: string;
  openldap: boolean; cacert_path: string; cert_path: string; key_path: string;
}
export interface SecurityOauthGeneric {
  client_id: string; has_secret: boolean; base_url: string; authorize_url: string;
  token_url: string; userinfo_url: string; admin_group: string; metadata_url: string;
  scope: string; username_mapper: string; email_mapper: string; login_button: string;
  active: boolean;
  // Group-based access control (#494/#495).
  group_claim: string; require_group: boolean; allowed_groups: string;
  default_roles: Record<string, boolean>;
  default_roles_managed: boolean;
}
export interface SecurityConfig {
  login_type: number;
  login_types: IdName[];
  ldap_auth_levels: IdName[];
  ldap_encryption_levels: IdName[];
  ldap: SecurityLdap;
  oauth: {
    redirect_host: string; disable_standard_login: boolean;
    enable_oauth_auto_forward: boolean;
    enable_group_admin_management: boolean; generic: SecurityOauthGeneric;
    providers: { name: string; client_id: string; has_secret: boolean; active: boolean }[];
  };
  ssl: { use_https: boolean; certfile: string; keyfile: string };
  remote_login: boolean;
  reverse_proxy: { enabled: boolean; header_name: string; auto_create_users: boolean;
    only_sign_in: boolean; access_team_domain: string; access_aud: string };
  /** On save: the proxy's account is no admin, so this browser kept its sign-in (#3289). */
  kept_from_proxy_account?: string | null;
  reboot_required?: boolean;
}
// The POST shape mirrors the GET shape but secrets are plain (write-only) fields.
export interface SecurityUpdate {
  login_type?: number;
  remote_login?: boolean;
  ldap?: Partial<Omit<SecurityLdap, 'has_password'>> & { serv_password?: string };
  oauth?: {
    redirect_host?: string; disable_standard_login?: boolean; enable_oauth_auto_forward?: boolean;
    enable_group_admin_management?: boolean;
    generic?: Partial<Omit<SecurityOauthGeneric, 'has_secret' | 'active'>> & { client_secret?: string };
    providers?: { name: string; client_id?: string; client_secret?: string }[];
  };
  ssl?: { use_https?: boolean; certfile?: string; keyfile?: string };
  reverse_proxy?: { enabled?: boolean; header_name?: string; auto_create_users?: boolean;
    only_sign_in?: boolean; access_team_domain?: string; access_aud?: string };
}

export function useSecurityConfig() {
  return useQuery<SecurityConfig>({
    queryKey: ['admin-security'],
    queryFn: () => apiGet<SecurityConfig>('/api/v1/admin/security'),
  });
}

export function useUpdateSecurityConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: SecurityUpdate) => apiPost<SecurityConfig>('/api/v1/admin/security', vars),
    onSuccess: (data) => qc.setQueryData(['admin-security'], data),
  });
}

export function useUpdateAdminUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; roles?: Record<string, boolean>; email?: string; library_mode?: LibraryModePayload['library_mode']; start_empty?: boolean; auto_add_new_books?: boolean }) => {
      const { id, ...body } = v;
      return apiPost<AdminUser>(`/api/v1/admin/users/${id}`, body);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['admin-users'] }),
  });
}

export interface MyLibraryMigrationRow {
  user_id: number; name: string; status: string; seeded_books: number;
  membership_count?: number; library_mode: LibraryModePayload['library_mode']; error?: string;
}

export function useMigrateMyLibrary() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (userId?: number) => apiPost<{
      results: MyLibraryMigrationRow[]; accounts: number; seeded_books: number; errors: number;
      skipped: MyLibraryMigrationRow[]; skipped_accounts: number;
    }>('/api/v1/admin/my-library/migrate', userId === undefined ? {} : { user_id: userId }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['admin-users'] }),
  });
}

// ── Admin "Try My Library" intro card (server-wide state) ───────────────────

export function useMyLibraryIntro() {
  return useQuery<MyLibraryIntroState>({
    queryKey: ['admin-my-library-intro'],
    queryFn: () => apiGet<MyLibraryIntroState>('/api/v1/admin/my-library/intro'),
  });
}

function useIntroMutation<TExtra extends object>(path: string, changesLibrary = true) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<MyLibraryIntroState & TExtra>(path, {}),
    onSuccess: async (data) => {
      // Store only the state shape; the action summaries (results, counts)
      // travel to the caller through the mutation's own onSuccess data.
      qc.setQueryData<MyLibraryIntroState>(['admin-my-library-intro'], {
        status: data.status,
        dismissed: data.dismissed,
        snapshot_accounts: data.snapshot_accounts,
        pending_accounts: data.pending_accounts,
        failed_accounts: data.failed_accounts,
      });
      // Enable/undo change every account's roles + mode; the user cards and
      // the caller's own mode (sidebar My Library/Global Library split) move.
      if (changesLibrary) {
        void qc.invalidateQueries({ queryKey: ['admin-users'] });
        await refreshLibraryViews(qc);
      }
    },
  });
}

export interface IntroEnableResult extends MyLibraryIntroState {
  results: MyLibraryMigrationRow[];
  accounts: number;
  seeded_books: number;
  errors: number;
}

export function useEnableMyLibraryIntro() {
  return useIntroMutation<Pick<IntroEnableResult, 'results' | 'accounts' | 'seeded_books' | 'errors'>>(
    '/api/v1/admin/my-library/intro/enable',
  );
}

export function useUndoMyLibraryIntro() {
  return useIntroMutation<{ restored_accounts: number }>(
    '/api/v1/admin/my-library/intro/undo',
  );
}

export function useDismissMyLibraryAdminIntro() {
  return useIntroMutation<Record<string, never>>(
    '/api/v1/admin/my-library/intro/dismiss', false,
  );
}

export interface ManagedLibraryQuery {
  scope: 'chosen' | 'available';
  search: string;
  sort: string;
}

const managedLibraryUrl = (userId: number, q: ManagedLibraryQuery, extra: Record<string, string>) =>
  `/api/v1/admin/users/${userId}/my-library?${new URLSearchParams({ ...q, ...extra }).toString()}`;

/** Another account's My Library, for an administrator (#2352). */
export function useManagedLibrary(userId: number, q: ManagedLibraryQuery) {
  return useInfiniteQuery({
    queryKey: ['managed-library', userId, q.scope, q.search, q.sort],
    queryFn: ({ pageParam }) =>
      apiGet<BooksPage & { user: { id: number; name: string } }>(
        managedLibraryUrl(userId, q, { page: String(pageParam), per_page: '48' })),
    initialPageParam: 1,
    getNextPageParam: (last) => last.page * last.per_page < last.total ? last.page + 1 : undefined,
    retry: false,
  });
}

export async function managedLibraryIds(userId: number, q: ManagedLibraryQuery) {
  return (await apiGet<{ ids: number[] }>(managedLibraryUrl(userId, q, { select_all: '1' }))).ids;
}

export function useChangeManagedLibrary() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { userId: number; operation: 'add' | 'remove'; ids: number[] }) =>
      changeLibrary(`/api/v1/admin/users/${v.userId}/my-library/batch`, v.operation, v.ids),
    onSettled: () => void qc.invalidateQueries({ queryKey: ['managed-library'] }),
  });
}

export function useDeleteAdminUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiPost(`/api/v1/admin/users/${id}/delete`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['admin-users'] }),
  });
}

// ── Bulk operations ──────────────────────────────────────────────────────────

const MY_LIBRARY_BATCH = '/api/v1/books/my-library/batch';

/** Add books to, or remove them from, a personal library in bounded batches.
 *  Keep the size synchronized with cps.api.actions.BATCH_MEMBERSHIP_LIMIT; the
 *  server still validates it and answers batch_too_large, which settleByBatch
 *  preserves for the UI. */
function changeLibrary(url: string, operation: 'add' | 'remove', ids: number[]) {
  return settleByBatch(ids, 200, async (bookIds) => {
    const result = await apiPost<{
      succeeded_ids: number[];
      failed_ids: number[];
      results: Array<{
        book_id: number;
        status: 'succeeded' | 'failed';
        error?: { code?: unknown; message?: unknown };
      }>;
    }>(url, { operation, book_ids: bookIds });
    const failureDetails: BulkFailureDetail[] = result.results.flatMap((item) => {
      if (item.status !== 'failed' || typeof item.error?.message !== 'string') return [];
      return [{
        id: item.book_id,
        ...(typeof item.error.code === 'string' ? { code: item.error.code } : {}),
        message: item.error.message,
      }];
    });
    return { succeededIds: result.succeeded_ids, failedIds: result.failed_ids, failureDetails };
  });
}

/** Bulk actions over a set of book ids, each implemented as a fan-out over the
 *  existing per-book endpoints (settle-all so one failure doesn't abort the
 *  batch). Suitable for the moderate selections the catalog allows. */
export function useBulkActions() {
  const qc = useQueryClient();
  const refresh = () => {
    invalidateBookVisibilityViews(qc);
    void qc.invalidateQueries({ queryKey: ['adv-search'] });
  };
  const markRead = useMutation({
    mutationFn: (v: { ids: number[]; read: boolean }) =>
      settleById(v.ids, (id) => apiPost(`/api/v1/books/${id}/read`, { read: v.read })),
    onSuccess: refresh,
  });
  const setArchived = useMutation({
    mutationFn: (v: { ids: number[]; archived: boolean }) =>
      settleById(v.ids, (id) => apiPost(`/api/v1/books/${id}/archived`, { archived: v.archived })),
    onSuccess: refresh,
  });
  const addToShelf = useMutation({
    mutationFn: (v: { ids: number[]; shelfId: number }) =>
      addShelfBooks(v.ids, (id) => apiPost(`/api/v1/shelves/${v.shelfId}/books/${id}`)),
    onSuccess: refresh,
  });
  const removeFromShelf = useMutation({
    mutationFn: (v: { ids: number[]; shelfId: number }) =>
      settleById(v.ids, (id) => apiPost(`/api/v1/shelves/${v.shelfId}/books/${id}/delete`)),
    onSuccess: refresh,
  });
  const deleteBooks = useMutation({
    mutationFn: (ids: number[]) => settleById(
      ids,
      (id) => apiPost<DeleteResult | undefined>(`/api/v1/books/${id}/delete`),
      {
        warningFor: (id, result) => result?.warning
          ? { id, ...result.warning }
          : undefined,
      },
    ),
    onSuccess: ({ succeededIds, warningIds }) => {
      // Evict deleted books from every cached catalog snapshot so a later
      // scroll-restore can't resurrect them as ghost cards (#578). A cleanup
      // warning still confirms that the database row is gone; only the files
      // need administrator attention, so those ids leave the catalog too.
      [...succeededIds, ...warningIds].forEach(removeBookFromCache);
      refresh();
    },
  });
  // Both ways share one bounded request. A lost response can hide a committed
  // change, so refresh even when every outcome is unknown; the result still
  // preserves the failed selection ids.
  const removeFromMyLibrary = useMutation({
    mutationFn: (ids: number[]) => changeLibrary(MY_LIBRARY_BATCH, 'remove', ids),
    onSuccess: () => refreshLibraryViews(qc),
  });
  const addToMyLibrary = useMutation({
    mutationFn: (ids: number[]) => changeLibrary(MY_LIBRARY_BATCH, 'add', ids),
    onSuccess: () => refreshLibraryViews(qc),
  });
  // Bulk metadata: apply the same partial field set and explicit relationship
  // mode to every selected book via the per-book metadata endpoint.
  const setMetadata = useMutation({
    mutationFn: (v: { ids: number[]; fields: MetadataUpdate; numbers?: Map<number, number> }) =>
      settleById(v.ids, async (id) => {
        // The endpoint answers 200 even when a field was rejected, naming it in
        // `errors`; a bulk edit must count that book as failed, not applied.
        const result = await apiPost<BookMetadata>(`/api/v1/books/${id}/metadata`,
          v.numbers?.has(id) ? { ...v.fields, series_index: v.numbers.get(id) } : v.fields);
        const fieldErrors = Object.values(result?.errors ?? {});
        if (fieldErrors.length) throw new Error(fieldErrors.join('; '));
        return result;
      }),
    onSuccess: refresh,
  });
  return { markRead, setArchived, addToShelf, removeFromShelf, deleteBooks, removeFromMyLibrary, addToMyLibrary, setMetadata };
}

/** Merge books: the first id is the target (kept); the rest are merged into it
 *  (their formats copied over, then deleted). Reuses the legacy /ajax/mergebooks. */
export function useMergeBooks() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) => apiPost('/ajax/mergebooks', { Merge_books: ids }),
    onSuccess: () => {
      invalidateBookVisibilityViews(qc);
      // The merged-away copies are deleted, so their duplicate group shrinks or
      // goes; the list reads live book rows and is right on the next fetch.
      void qc.invalidateQueries({ queryKey: ['duplicates'] });
    },
  });
}

// ── Upload ───────────────────────────────────────────────────────────────────

/** The library's current book total, or null if it cannot be read. One row is
 *  requested; only the total is wanted. */
async function readLibraryTotal(): Promise<number | null> {
  try {
    const page = await apiGet<BooksPage>('/api/v1/books?page=1&per_page=1&sort=new');
    return typeof page.total === 'number' ? page.total : null;
  } catch {
    return null;
  }
}

export function useUploadBooks() {
  return useMutation({
    // The total before the files are queued is what later arrivals are counted
    // against (#1044).
    onMutate: async () => ({ watch: getImportWatch(), baseline: await readLibraryTotal() }),
    mutationFn: (input: File[] | { files: File[]; kindleOwnerId: number }) => {
      const fd = new FormData();
      if (!Array.isArray(input)) fd.set('kindle_owner_id', String(input.kindleOwnerId));
      for (const file of Array.isArray(input) ? input : input.files) fd.append('file', file);
      return apiUpload<UploadResult>('/api/v1/upload', fd);
    },
    onSuccess: (result, _files, context) => {
      // Ingest runs after this request returns, so refetching the catalog now
      // would still show the old list. Follow the books in instead; the
      // library views refresh as they arrive (UploadImportWatcher).
      beginImportWatch(result.queued.length, context?.baseline ?? null, context?.watch);
    },
  });
}

// ── Edit metadata ────────────────────────────────────────────────────────────

const bookMetadataQuery = (id: string | number) => queryOptions({
  queryKey: ['metadata', String(id)],
  queryFn: () => apiGet<BookMetadata>(`/api/v1/books/${id}/metadata`),
});

export function useBookMetadata(id: string | number) {
  return useQuery(bookMetadataQuery(id));
}

/** The list-item fields a metadata edit can change, in the shape the catalog
 *  grid holds them. The editable-metadata endpoint returns authors '&'-joined
 *  and tags comma-separated, and the save path splits the submitted strings the
 *  same way (cps/editbooks.py), so mirroring that split here reproduces what the
 *  next list fetch would return rather than guessing at it.
 *
 *  Only fields the payload actually carries are patched: a partial response
 *  must not blank a card's authors or tags on its way past. */
function bookFieldsFromMetadata(m: BookMetadata): Partial<Book> {
  const names = (value: string, sep: string) =>
    value.split(sep).map((s) => s.trim()).filter(Boolean);
  const patch: Partial<Book> = {};
  if (typeof m.title === 'string') patch.title = m.title;
  if (typeof m.authors === 'string') patch.authors = names(m.authors, '&');
  if (typeof m.tags === 'string') patch.tags = names(m.tags, ',');
  if (typeof m.series === 'string') {
    patch.series = m.series || null;
    const raw = String(m.series_index ?? '').trim();
    const index = raw === '' ? NaN : Number(raw);
    patch.series_index = m.series && Number.isFinite(index) ? index : null;
  }
  return patch;
}

export function useUpdateMetadata(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: MetadataUpdate) => apiPost<BookMetadata>(`/api/v1/books/${id}/metadata`, vars),
    onSuccess: (data) => {
      qc.setQueryData(['metadata', String(id)], data);
      // The detail/catalog views show the same fields — refresh them.
      void qc.invalidateQueries({ queryKey: ['book', String(id)] });
      // Carry the edit into any cached catalog snapshot. This used to evict the
      // book outright, which is what a DELETE needs but not an edit: the book
      // still exists, and the grid's merge only upserts or appends, so an
      // evicted book returned as the last card of everything loaded — reported
      // as "items disappear from results after edit" (#1169).
      applyBookEditToCache(Number(id), bookFieldsFromMetadata(data));
      // A title/author edit can make this book stop matching react-query's
      // retained page for an active search. Drop those pages rather than
      // invalidate: a retained page is replayed on remount and the merge would
      // re-add the stale card before the refetch could return without it.
      // ['adv-search'] is a separate key family and needs the same treatment —
      // it backs the saved default library view (#498) and the advanced-search
      // page, whose membership an edit can equally change.
      qc.removeQueries({ queryKey: ['books'] });
      qc.removeQueries({ queryKey: ['adv-search'] });
      void qc.invalidateQueries({ queryKey: ['tag-tree'] });
    },
  });
}

/** Delete a whole book — DB rows + files on disk (fork #803). Reuses the
 *  data-safe POST /api/v1/books/<id>/delete (delete_books + edit re-checked
 *  server-side → 403 unless the user has both roles). Evicts the book from
 *  every cached catalog snapshot so a later scroll-restore can't resurrect it
 *  as a ghost card (#578), then refreshes the library + shelves. Callers redirect
 *  away from the now-deleted book's detail page on success. */
export interface DeleteResult {
  deleted: true;
  status?: 'warning';
  warning?: { code: string; message: string };
}

export function useDeleteBook(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<DeleteResult | undefined>(`/api/v1/books/${id}/delete`),
    onSuccess: () => {
      removeBookFromCache(Number(id));
      // Drop the deleted book's own detail cache, and refetch every surface that
      // could still list it: the catalog, the home discover strip (we redirect
      // there), and shelf views/counts. Otherwise the book lingers as a ghost
      // card that 404s on click (#578).
      qc.removeQueries({ queryKey: ['book', String(id)] });
      void qc.invalidateQueries({ queryKey: ['discover-strip'] });
      invalidateBookVisibilityViews(qc);
    },
  });
}

export interface ReloadMetadataResult {
  success: boolean;
  updated_fields: string[];
  source_format: string;
  message: string;
}

export function useReloadMetadata(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<ReloadMetadataResult>(`/admin/book/${id}/reload_metadata`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['book', String(id)] });
      void qc.invalidateQueries({ queryKey: ['books'] });
    },
  });
}

/** Delete a single format from a book (keeps the book). */
export function useDeleteFormat(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (fmt: string) =>
      apiPost<DeleteResult | undefined>(`/api/v1/books/${id}/formats/${encodeURIComponent(fmt)}/delete`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['book', String(id)] });
      void qc.invalidateQueries({ queryKey: ['books'] });
    },
  });
}

/** Add a format (file) to an existing book via the ingest pipeline. */
export function useAddFormat(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const fd = new FormData();
      fd.append('file', file);
      return apiUpload<{ queued: string }>(`/api/v1/books/${id}/formats`, fd);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['book', String(id)] }),
  });
}

/** Queue a format conversion (from -> to). `task_id` names the queued task
 *  in /api/v1/tasks (#1110). */
export function useConvertFormat(id: string | number) {
  return useMutation({
    mutationFn: (v: { from: string; to: string }) =>
      apiPost<{ ok: boolean; message: string; task_id?: string | null }>(`/api/v1/books/${id}/convert`, v),
  });
}

/** Follow one queued conversion until it ends (#1110: a finished conversion
 *  used to look stalled until the reader refreshed the page). Returns the
 *  task's row while it is listed; when it finishes, the book is refetched so
 *  the new format appears in the file list. */
export function useConversionTask(bookId: string | number, taskId: string | null, queuedAt = 0) {
  const qc = useQueryClient();
  const query = useQuery<{ items: TaskItem[] }>({
    queryKey: ['tasks'],
    queryFn: () => apiGet<{ items: TaskItem[] }>('/api/v1/tasks'),
    enabled: !!taskId,
    refetchInterval: 3000,
  });
  const task = taskId ? query.data?.items.find((it) => String(it.task_id) === taskId) : undefined;
  // A list fetched after the task was queued that no longer holds it means the
  // worker already pruned it; stop following it rather than polling forever.
  const gone = !!taskId && !task && query.isSuccess && query.dataUpdatedAt > queuedAt;
  const finished = task?.stat === TASK_FINISHED || gone;
  useEffect(() => {
    if (finished) void qc.invalidateQueries({ queryKey: ['book', String(bookId)] });
  }, [finished, bookId, qc]);
  return { task, gone };
}

/** What the edit form knows besides the title: "A & B" authors, and every ISBN
 *  comma-separated. The server asks each source by ISBN, then title and author. */
export interface KnownBook { authors: string; isbn: string }

/** Search online metadata providers (reuses the legacy /metadata/search).
 *  `providers` restricts the run to specific provider ids — used by the
 *  editions drill-down, whose query is one provider's own identifier syntax
 *  and means nothing to the rest (#303). Omit it for a normal search. */
export function useMetadataSearch() {
  return useMutation({ mutationFn: searchMetadata });
}

function searchMetadata({ query, providers, known }:
  { query: string; providers?: string[]; known?: KnownBook }) {
  return apiPostForm<MetaSearchResponse>('/metadata/search', {
    query,
    ...(providers?.length ? { providers: providers.join(',') } : {}),
    ...known,
  });
}

const bookSearchQueryKey = ['metadata-book-search'] as const;

export function knownBook(authors: string, identifiers: { type: string; val: string }[]): KnownBook {
  return { authors, isbn: identifiers
    .filter((i) => /^isbn(_?1[03])?$/i.test(i.type.trim())).map((i) => i.val).join(',') };
}

/** The search for a book by what the library knows of it. A metadata review asks
 *  for the next book's while the current one is on screen, then finds it here. */
export function useBookSearch() {
  const qc = useQueryClient();
  return useCallback(async (id: string | number) => {
    const book = await qc.ensureQueryData(bookMetadataQuery(id));
    if (!book.title.trim()) return { results: [], providers: [] } as MetaSearchResponse;
    return qc.fetchQuery({
      queryKey: [...bookSearchQueryKey, String(id)],
      queryFn: () => searchMetadata({
        query: book.title.trim(), known: knownBook(book.authors, book.identifiers || []),
      }),
      staleTime: 30 * 60_000,
      gcTime: 30 * 60_000,
      retry: false,
    });
  }, [qc]);
}

const metadataProviderQueryKey = ['metadata-providers'] as const;

/** Provider order and per-user active state shared with the classic UI. */
export function useMetadataProviders(enabled = true) {
  return useQuery({
    queryKey: metadataProviderQueryKey,
    queryFn: getMetadataProviders,
    enabled,
  });
}

/** Optimistically toggle a provider, then reconcile with the server SSOT. */
export function useSetMetadataProviderActive() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, value }: { id: string; value: boolean }) =>
      setMetadataProviderActive(id, value),
    onMutate: async ({ id, value }) => {
      await qc.cancelQueries({ queryKey: metadataProviderQueryKey });
      const previous = qc.getQueryData<MetadataProvider[]>(metadataProviderQueryKey);
      qc.setQueryData<MetadataProvider[]>(metadataProviderQueryKey, (providers) =>
        providers?.map((provider) => provider.id === id ? { ...provider, active: value } : provider));
      return { previous };
    },
    onError: (_error, _vars, context) => {
      if (context?.previous) qc.setQueryData(metadataProviderQueryKey, context.previous);
    },
    onSettled: () => {
      // A search already made for a book was made with the old choice of sources.
      qc.removeQueries({ queryKey: bookSearchQueryKey });
      void qc.invalidateQueries({ queryKey: metadataProviderQueryKey });
    },
  });
}

/** Replace the cover from an uploaded file or a remote URL. */
export function useSetCover(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { file?: File; url?: string }) => {
      if (v.file) {
        const fd = new FormData();
        fd.append('file', v.file);
        return apiUpload<{ ok: boolean; cover_url: string }>(`/api/v1/books/${id}/cover`, fd);
      }
      return apiPost<{ ok: boolean; cover_url: string }>(`/api/v1/books/${id}/cover`, { url: v.url });
    },
    onSuccess: () => refreshBookCoverViews(qc, id),
  });
}

// ── Reader (bookmark / progress) ─────────────────────────────────────────────

export interface ReaderSettings {
  theme: 'lightTheme' | 'sepiaTheme' | 'darkTheme' | 'blackTheme';
  /** Built-in IDs and server-validated custom:<uuid> catalog entries. */
  font: string;
  fontSize: number;
  margin: number;
  lineHeight: number;
  spread: 'spread' | 'nonespread';
  lineWidth: 'comfortable' | 'full';
  flow: 'pages' | 'scroll';
  align: 'book' | 'left' | 'justify';
  reflow: boolean;
}

/** A 401 is a definitive answer, not a flaky one. A guest has no bookmark and no
 *  saved reader settings — both endpoints say so by design — and the reader waits
 *  for these two queries to settle before it starts epub.js, so retrying a
 *  settled "no" just spends the guest's whole boot on re-asking (#1074). */
const retryUnlessUnauthorized = (failureCount: number, error: unknown) =>
  !(error instanceof ApiError && error.status === 401) && failureCount < 3;

/** Is re-sending this request capable of changing the answer? (#1318)
 *
 *  A 5xx from a write route means the server tried and the transaction did not
 *  land — typically SQLite contention — so the same request a moment later
 *  usually succeeds. A 4xx is a verdict on the request itself (unauthenticated,
 *  CSRF, malformed) and re-sending it unchanged just repeats the answer. A
 *  network-level failure carries no status at all and is worth another try. */
export const isWorthResending = (error: unknown) =>
  !(error instanceof ApiError) || error.status >= 500;

export function useReaderSettings() {
  return useQuery<{ reader: ReaderSettings }>({
    queryKey: ['reader-settings'],
    queryFn: () => apiGet<{ reader: ReaderSettings }>('/api/v1/reader/settings'),
    staleTime: 60_000,
    retry: retryUnlessUnauthorized,
  });
}

export function useReaderFonts() {
  return useQuery<ReaderFontCatalog>({
    queryKey: ['reader-fonts'],
    queryFn: () => apiGet<ReaderFontCatalog>('/api/v1/reader/fonts'),
    staleTime: 0,
    retry: retryUnlessUnauthorized,
  });
}

export function useSaveReaderSettings() {
  return useMutation({
    mutationFn: (patch: Partial<ReaderSettings>) =>
      apiPost<{ reader: ReaderSettings }>('/api/v1/reader/settings', patch),
  });
}

export function useBookmark(bookId: string | number, format = 'epub') {
  return useQuery<ReaderBookmark>({
    queryKey: ['bookmark', String(bookId), format],
    queryFn: () => sendPlaces().then(() => apiGet<ReaderBookmark>(
      `/api/v1/books/${bookId}/bookmark?format=${encodeURIComponent(format)}`)),
    staleTime: 0,
    retry: retryUnlessUnauthorized,
  });
}

export interface ReadingSource {
  id: string;
  label: string;
  kind: string;
  observation: 'last_reported' | 'resolved';
  provenance?: 'unknown';
  progress_percent: number | null;
  chapter_progress_percent?: number | null;
  observed_at: string | null;
  received_at?: string | null;
  locator_type?: string | null;
  resume: {
    percentage: number | null;
    cfi?: string;
    href?: string;
    chapter_href?: string;
    chapter_progression?: number;
    epub_sha256?: string;
    exact: boolean;
  };
  writeback: 'read_only';
  rehydrate_needed?: boolean;
  edition?: { match: 'sha256' | 'different' };
}

export interface ReadingSourcesPayload {
  book_id: number;
  sources: ReadingSource[];
  integrations: {
    storyteller: { configured: boolean; reachable: boolean | null };
  };
}

export function useReadingSources(bookId: string | number, enabled = true) {
  return useQuery<ReadingSourcesPayload>({
    queryKey: ['reading-sources', String(bookId)],
    queryFn: () => apiGet<ReadingSourcesPayload>(`/api/v1/books/${bookId}/reading-sources`),
    staleTime: 30_000,
    enabled,
    retry: retryUnlessUnauthorized,
  });
}

export function useSaveBookmark(bookId: string | number) {
  return useMutation({
    // `percentage` (#324) is the portable half of the position: the server hands
    // it to the shared Kobo/KOReader carrier so browser reading reaches the
    // user's devices. Omitted until epub.js has generated locations.
    mutationFn: (vars: {
      format: string;
      bookmark: string;
      percentage?: number;
      share_with_devices?: boolean;
    }) => savePlace(bookId, vars),
    // Without a connection it has to fail, not wait: the place is then kept here.
    networkMode: 'always',
    // #1318: deliberately NO react-query `retry` here. The route now answers
    // 5xx when the write did not land, which is worth re-sending — but a
    // built-in retry re-sends the SAME variables, and the reader fires a save
    // every 800ms while paging. A retry of the position from three pages ago
    // can therefore land after the current one and move the user backwards.
    // The caller retries instead, re-reading the latest position each time
    // (see Reader.tsx), so what goes out is never stale.
  });
}

/** A page marked in the web reader. */
export interface PageBookmark {
  id: number;
  cfi: string;
  chapter: string;
  excerpt: string;
  percentage: number | null;
}

export interface DictionaryAnswer {
  word: string;
  url?: string;
  entries: { word: string; part_of_speech: string; language: string; meanings: string[] }[];
}

export function useDictionary(word: string, language: string) {
  return useQuery<DictionaryAnswer>({
    queryKey: ['dictionary', word, language],
    queryFn: () => apiGet<DictionaryAnswer>(
      `/api/v1/dictionary?${new URLSearchParams({ word, language })}`),
    staleTime: Infinity,
    retry: false,
  });
}

export function usePageBookmarks(bookId: string | number, enabled: boolean) {
  return useQuery<PageBookmark[]>({
    queryKey: ['page-bookmarks', String(bookId)],
    queryFn: async () =>
      (await apiGet<{ items: PageBookmark[] }>(`/api/v1/books/${bookId}/page-bookmarks`)).items,
    enabled,
  });
}

export function useAddPageBookmark(bookId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    networkMode: 'always',
    mutationFn: (page: Omit<PageBookmark, 'id'>) =>
      apiPost<PageBookmark>(`/api/v1/books/${bookId}/page-bookmarks`, page),
    onSettled: () => qc.invalidateQueries({ queryKey: ['page-bookmarks', String(bookId)] }),
  });
}

export function useRemovePageBookmarks(bookId: string | number) {
  const qc = useQueryClient();
  return useMutation({
    networkMode: 'always',
    mutationFn: async (ids: number[]) => {
      for (const id of ids) await apiDelete(`/api/v1/books/${bookId}/page-bookmarks/${id}`);
    },
    onSettled: () => qc.invalidateQueries({ queryKey: ['page-bookmarks', String(bookId)] }),
  });
}

// ── Account ──────────────────────────────────────────────────────────────────

export function useAccount(options?: { enabled?: boolean }) {
  return useQuery<Account>({
    queryKey: ['account'],
    queryFn: () => apiGet<Account>('/api/v1/account'),
    enabled: options?.enabled ?? true,
  });
}

/** The code sent to a new email address; the answer holds the new address. */
export function useConfirmNewEmail() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (code: string) => apiPost<Account>('/api/v1/account/email-code', { code }),
    onSuccess: (data) => { qc.setQueryData(['account'], data); },
    // After too many wrong codes the address no longer waits for one.
    onError: () => { void qc.invalidateQueries({ queryKey: ['account'] }); },
  });
}

export function useUpdateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: ProfileUpdate) => apiPost<Account>('/api/v1/account/profile', vars),
    onSuccess: (data) => {
      qc.setQueryData(['account'], data);
      // name/locale also surface in the top bar via useMe
      void qc.invalidateQueries({ queryKey: ['me'] });
      // Built-in magic-shelf names are translated by the authenticated API.
      // Refetch them after a locale change so request-local display text does
      // not remain cached in the previous language (#886).
      void qc.invalidateQueries({ queryKey: ['magicshelves'] });
      void qc.invalidateQueries({ queryKey: ['magicshelf'] });
    },
  });
}

export function useChangePassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { current_password: string; new_password: string }) =>
      apiPost('/api/v1/account/password', vars),
    // A first password flips has_password, which brings back the
    // "Current password" field for the next change (#2572).
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['account'] }),
  });
}

/** Save this user's own Hardcover API key; an empty key removes it. */
export function useUpdateHardcoverKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (key: string) =>
      apiPost<{ key_saved: boolean; checked: boolean }>('/api/v1/account/hardcover-key', { key }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['account'] }),
  });
}

/** Create an app password (for OPDS/KOSync). Returns the cleartext token once. */
export function useCreateAppPassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (label: string) =>
      apiPost<{ id: number; label: string; token: string }>('/api/v1/account/app-passwords', { label }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['account'] }),
  });
}

export function useSignIns() {
  return useQuery<{ sign_ins: SignIn[] }>({
    queryKey: ['sign-ins'],
    queryFn: () => apiGet<{ sign_ins: SignIn[] }>('/api/v1/account/sign-ins'),
    // Somebody comes here to see what is signed in now, not when they last looked.
    staleTime: 0,
  });
}

/** Sign one browser out by its id, or every other one. */
export function useEndSignIn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (which: number | 'others') =>
      apiPost(which === 'others' ? '/api/v1/account/sign-ins/end-others' : `/api/v1/account/sign-ins/${which}/end`),
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: ['sign-ins'] }), qc.invalidateQueries({ queryKey: ['notices'] }),
    ]),
  });
}

export function useRevokeAppPassword() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiPost(`/api/v1/account/app-passwords/${id}/delete`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['account'] }),
  });
}

// ── Kobo / KOReader pairing ─────────────────────────────────────────────────

const KOBO_SYNC_TOKEN_KEY = ['kobo-sync-token'] as const;

export function useKoboSyncToken(enabled = true) {
  return useQuery<KoboSyncToken>({
    queryKey: KOBO_SYNC_TOKEN_KEY,
    queryFn: () => apiGet<KoboSyncToken>('/api/v1/account/kobo-sync-token'),
    enabled,
    retry: false,
  });
}

export function useCreateKoboSyncToken() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiPost<KoboSyncToken>('/api/v1/account/kobo-sync-token'),
    onSuccess: (data) => qc.setQueryData(KOBO_SYNC_TOKEN_KEY, data),
  });
}

export function useDeleteKoboSyncToken() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiDelete('/api/v1/account/kobo-sync-token'),
    onSuccess: () => qc.setQueryData<KoboSyncToken>(KOBO_SYNC_TOKEN_KEY, (old) => (
      old ? { ...old, configured: false, sync_url: null } : old
    )),
  });
}

/** Forget what this account's Kobos were sent, so the next sync delivers the
 *  whole library again as New (#2334; the classic profile's "Force full kobo
 *  sync"). Nothing cached on this page describes that ledger. */
export function useForceKoboFullSync() {
  return useMutation({
    mutationFn: () => apiPost<{ user_id: number; sync_entries_deleted: number }>(
      '/api/v1/account/kobo-full-sync',
    ),
  });
}

// ── KOReader: pairing by code and the ready-made plugin ──

const koreaderPairPath = (code: string) =>
  `/api/v1/devices/koreader/pair/${encodeURIComponent(code)}`;

/** Who is behind a typed pairing code. A lookup, run when the reader submits. */
export function useLookupKoreaderPair() {
  return useMutation({
    mutationFn: (code: string) => apiGet<KoreaderPairRequest>(koreaderPairPath(code)),
  });
}

/** Approve or decline a waiting KOReader device. An approved device collects
 *  its own app password on its next poll, then shows up as an e-reader, so
 *  both lists are refreshed. */
export function useAnswerKoreaderPair() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ code, approve }: { code: string; approve: boolean }) =>
      apiPost<KoreaderPairRequest>(`${koreaderPairPath(code)}/${approve ? 'approve' : 'deny'}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['account'] });
      void qc.invalidateQueries({ queryKey: ['annotation-devices'] });
    },
  });
}

/** The ready-made plugin: the plugin with this account's sign-in inside. */
export function useKoreaderSetupBundle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (server: string) => apiPostDownload(
      '/api/v1/devices/koreader/setup-bundle', { server },
    ),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['account'] }); },
  });
}

// ── Kobo two-way annotation sync (Stage 0 — preferences over a dead switch) ──

const KOBO_TWO_WAY_KEY = ['kobo-two-way-annotations'] as const;

export function useKoboTwoWayAnnotations(options?: { enabled?: boolean }) {
  return useQuery<KoboTwoWaySettings>({
    queryKey: KOBO_TWO_WAY_KEY,
    queryFn: () => apiGet<KoboTwoWaySettings>('/api/v1/account/kobo-two-way-annotations'),
    enabled: options?.enabled ?? true,
  });
}

/** Find one book's state inside the settings payload (book pages' chip). */
export function selectKoboTwoWayBook(
  data: KoboTwoWaySettings | undefined,
  bookId: number,
): KoboTwoWayBookState | undefined {
  return data?.books.find((b) => b.book_id === bookId);
}

export function useUpdateKoboTwoWayAnnotations() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: KoboTwoWayUpdate) =>
      apiPost<KoboTwoWaySettings>('/api/v1/account/kobo-two-way-annotations', vars),
    onSuccess: (data) => qc.setQueryData(KOBO_TWO_WAY_KEY, data),
  });
}

export function useSetKoboTwoWayBook() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (vars: { book_id: number; enabled: boolean }) =>
      apiPost<{ book: KoboTwoWayBookState }>('/api/v1/account/kobo-two-way-annotations/books', vars),
    onSuccess: (data) => {
      qc.setQueryData<KoboTwoWaySettings>(KOBO_TWO_WAY_KEY, (old) =>
        old
          ? { ...old, books: old.books.map((b) => (b.book_id === data.book.book_id ? data.book : b)) }
          : old,
      );
    },
  });
}

// ── Advanced search ──────────────────────────────────────────────────────────

export function useSearchOptions() {
  return useQuery<SearchOptions>({
    queryKey: ['search-options'],
    queryFn: () => apiGet<SearchOptions>('/api/v1/search/options'),
    staleTime: 60000,
  });
}

/** Run advanced search. `params` is null until the user submits, which keeps the
 *  query disabled (and the results pane empty) on first load. */
/** Advanced search. `perPage` defaults to the search page's own page size; the
 *  library passes its measured grid size when a saved default view drives it
 *  (#928), so filtered rows fill the grid exactly like unfiltered ones. */
export function useAdvancedSearch(params: AdvancedSearchParams | null, page: number, perPage = 24) {
  const revision = useLibraryRevision();
  const me = useMe().data;
  return useQuery<AdvSearchResult>({
    queryKey: ['adv-search', params, page, perPage, me?.id, me?.library_mode, revision],
    queryFn: () => apiPost<AdvSearchResult>('/api/v1/search/advanced', { ...params, page, per_page: perPage }),
    enabled: params !== null,
    placeholderData: (prev) => prev,
  });
}

/** Add or remove a book from a shelf; invalidates the affected caches. */
export function useShelfMembership() {
  const qc = useQueryClient();
  const invalidate = (shelfId: number, bookId: number) => {
    void qc.invalidateQueries({ queryKey: ['shelf', String(shelfId)] });
    void qc.invalidateQueries({ queryKey: ['shelves'] });
    void qc.invalidateQueries({ queryKey: ['book-shelves', String(bookId)] });
  };
  const add = useMutation({
    mutationFn: (v: { shelfId: number; bookId: number }) =>
      apiPost(`/api/v1/shelves/${v.shelfId}/books/${v.bookId}`),
    onSuccess: (_d, v) => invalidate(v.shelfId, v.bookId),
  });
  const remove = useMutation({
    mutationFn: (v: { shelfId: number; bookId: number }) =>
      apiPost(`/api/v1/shelves/${v.shelfId}/books/${v.bookId}/delete`),
    onSuccess: (_d, v) => invalidate(v.shelfId, v.bookId),
  });
  return { add, remove };
}

// ── Magic shelves (smart collections) ────────────────────────────────────────

export type MagicRuleValue = string | number | boolean | null | MagicRuleValue[] | { [key: string]: MagicRuleValue };
export interface MagicRule { id: string; operator: string; value: MagicRuleValue }
export interface MagicRuleSet { condition: 'AND' | 'OR'; rules: MagicRuleNode[] }
/** A rule set may nest groups: the classic builder's "Add group" writes them. */
export type MagicRuleNode = MagicRule | MagicRuleSet;
export interface MagicRuleField {
  /** The column holds several values at once. */
  multiple?: boolean;
  id: string;
  label: string;
  type: 'string' | 'integer' | 'double' | 'date' | 'datetime';
  input?: 'select' | 'radio';
  values?: Record<string, string | number>;
  operators: string[];
}
export interface MagicRuleOperator {
  type: string;
  label: string;
  nb_inputs?: number;
}
export interface MagicRuleSchema {
  fields: MagicRuleField[];
  operators: MagicRuleOperator[];
  custom_sort_options?: MagicShelfSortOption[];
}

export function useMagicShelfRuleSchema() {
  return useQuery<MagicRuleSchema>({
    queryKey: ['magicshelf-rule-schema'],
    queryFn: () => apiGet<MagicRuleSchema>('/api/v1/magicshelves/rule-schema'),
    staleTime: 300000,
  });
}

export function useMagicShelfPreview() {
  return useMutation({
    mutationFn: (rules: MagicRuleSet) =>
      apiPost<{ success: boolean; count: number; sample_books: string[]; message?: string }>(
        '/magicshelf/preview', { rules }),
  });
}

export function useCreateMagicShelf() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { name: string; icon: string; rules: MagicRuleSet; is_public?: boolean; kobo_sync?: boolean; opds_expose?: boolean; default_sort?: string | null }) =>
      apiPost<{ success: boolean; shelf_id?: number; message?: string }>('/magicshelf', v),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['magicshelves'] }),
  });
}

export function useEditMagicShelf(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { name: string; icon: string; rules: MagicRuleSet; is_public?: boolean; kobo_sync?: boolean; opds_expose?: boolean; default_sort?: string | null }) =>
      apiPost<{ success: boolean; message?: string }>(`/magicshelf/${id}/edit`, v),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['magicshelves'] });
      void qc.invalidateQueries({ queryKey: ['magicshelf', String(id)] });
    },
  });
}

/** #870 — flip only the Kobo-sync mark on a smart shelf. The classic
 *  /magicshelf/<id>/edit route is a whole-shelf save (name + icon + rules), so
 *  a toggle that reused it would have to round-trip the rule set and could
 *  clobber a concurrent edit. This hits the narrow /api/v1 write instead. */
export function useToggleMagicShelfKoboSync(id: string | number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (kobo_sync: boolean) =>
      apiPost<{ id: number; kobo_sync: boolean; warning?: string }>(
        `/api/v1/magicshelf/${id}/kobo-sync`, { kobo_sync }),
    // Awaited, not fire-and-forget: the button's disabled state tracks
    // isPending, and its label reads the *query* cache. Returning the promise
    // keeps the mutation pending until the refetch lands, so a second click
    // can't compute `!data.kobo_sync` from the pre-toggle value and re-send
    // the write it just made.
    onSuccess: () => Promise.all([
      qc.invalidateQueries({ queryKey: ['magicshelves'] }),
      qc.invalidateQueries({ queryKey: ['magicshelf', String(id)] }),
    ]),
  });
}

export interface MagicShelfItem {
  rules?: MagicRuleSet;
  id: number;
  name: string;
  icon: string;
  is_public: boolean;
  is_owner: boolean;
  is_system: boolean;
  kobo_sync?: boolean;
  /** The order the shelf opens in; null when nobody set one (#2790). */
  default_sort?: string | null;
  can_edit: boolean;
  can_delete: boolean;
  can_duplicate: boolean;
  can_kobo_sync: boolean;
  opds_expose?: boolean;
  can_hide?: boolean;
  is_hidden?: boolean;
}

export interface MagicShelfList {
  items: MagicShelfItem[];
  /** The user's Order Mode: `manual` once they have placed shelves themselves. */
  order_mode?: string;
}

/** Save the user's own smart-shelf order (#3281): shelf ids, or null for A to Z.
 *
 *  The page and the sidebar are two cached lists of one order, so both change
 *  the moment a shelf is dropped. Saves go out one at a time, and a failed one
 *  puts both lists back to the last order the server accepted. */
export function useReorderMagicShelves(onFailed: () => void) {
  const qc = useQueryClient();
  const pending = useRef(0);
  const accepted = useRef<[readonly unknown[], MagicShelfList | undefined][]>([]);
  const lists = () => qc.getQueriesData<MagicShelfList>({ queryKey: ['magicshelves'] })
    .filter(([, data]) => Array.isArray(data?.items));
  const show = (order: number[], order_mode: string) => {
    for (const [key, data] of lists()) {
      if (data) qc.setQueryData(key, { ...data, order_mode, items: inSavedOrder(data.items, order) });
    }
  };
  return useMutation({
    // Without this an offline save waits silently instead of failing.
    networkMode: 'always',
    scope: { id: 'magicshelf-order' },
    mutationFn: (order: number[] | null) =>
      apiPost<{ order: number[]; order_mode: string }>('/api/v1/magicshelves/order', { order }),
    onMutate: (order) => {
      if (pending.current++ === 0) accepted.current = lists();
      // A list already on its way would put the old order back.
      void qc.cancelQueries({ queryKey: ['magicshelves'] });
      if (order) show(order, 'manual');
    },
    onSuccess: (saved) => {
      accepted.current = accepted.current.map(([key, data]) => [key, data && {
        ...data, order_mode: saved.order_mode, items: inSavedOrder(data.items, saved.order) }]);
      if (pending.current === 1) show(saved.order, saved.order_mode);
    },
    onError: () => {
      if (pending.current === 1) for (const [key, data] of accepted.current) qc.setQueryData(key, data);
      onFailed();
    },
    onSettled: () => {
      if (--pending.current === 0) void qc.invalidateQueries({ queryKey: ['magicshelves'] });
    },
  });
}

export function useMagicShelves(manage = false) {
  return useQuery<MagicShelfList>({
    queryKey: ['magicshelves', { manage }],
    queryFn: () => apiGet<MagicShelfList>(`/api/v1/magicshelves${manage ? '?manage=1' : ''}`),
    staleTime: 30000,
  });
}

export interface MagicShelfSortOption {
  value: string;
  label: string;
}

export function useMagicShelfBooks(
  id: string | number,
  page = 1,
  sort = 'new',
  revision = 0,
  /** Books per request; leave out to use the server's configured page size. */
  perPage?: number,
  /** Lets a caller hold the first request until it knows its page size (#980). */
  ready = true,
) {
  return useQuery<MagicShelfItem & BooksPage & {
    sort: string;
    sort_persistable?: boolean;
    custom_sort_options?: MagicShelfSortOption[];
  }>({
    // perPage stays LAST: placeholderData reads positions 1 and 3, and the
    // invalidations elsewhere match on the ['magicshelf', id] prefix.
    queryKey: ['magicshelf', String(id), page, sort, revision, perPage],
    queryFn: () => apiGet(
      `/api/v1/magicshelf/${id}?page=${page}&sort=${encodeURIComponent(sort)}`
        + (perPage ? `&per_page=${perPage}` : ''),
    ),
    enabled: String(id).length > 0 && ready,
    // Same-shelf, same-order paging only — see useShelf (#612).
    placeholderData: (prev, prevQuery) =>
      prevQuery
        && String(prevQuery.queryKey[1]) === String(id)
        && prevQuery.queryKey[3] === sort
        ? prev : undefined,
  });
}

export function useDeleteMagicShelf() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiPost(`/magicshelf/${id}/delete`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['magicshelves'] }),
  });
}

export function useDuplicateMagicShelf() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => apiPost(`/magicshelf/${id}/duplicate`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['magicshelves'] }),
  });
}

// ── Duplicates ───────────────────────────────────────────────────────────────

export interface DuplicateBook {
  id: number;
  title: string;
  authors: string;
  formats: string[];
  cover_url: string | null;
}
export interface DuplicateGroup {
  group_hash: string;
  title: string;
  author: string;
  count: number;
  books: DuplicateBook[];
}

export function useDuplicates() {
  return useQuery<{ items: DuplicateGroup[]; needs_scan: boolean }>({
    queryKey: ['duplicates'],
    queryFn: () => apiGet<{ items: DuplicateGroup[]; needs_scan: boolean }>('/api/v1/duplicates'),
  });
}

/** Dismiss a duplicate group — reuses the legacy JSON route. */
export function useDismissDuplicate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (groupHash: string) =>
      apiPost(`/duplicates/dismiss/${encodeURIComponent(groupHash)}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['duplicates'] }),
  });
}

export type DuplicateStrategy =
  | 'newest' | 'oldest' | 'merge'
  | 'highest_quality_format' | 'most_metadata' | 'largest_file_size';

export interface DuplicateResolutionPreviewGroup {
  group_hash: string;
  title: string;
  author: string;
  kept_book_id: number;
  kept_book_formats: string[];
  /** Publisher and year, so different editions in one group stand out (#1902). */
  kept_book_edition?: { publisher: string | null; year: number | null };
  deleted_book_ids: number[];
  deleted_books_info: {
    id: number; formats: string[]; publisher?: string | null; year?: number | null;
  }[];
}

/** Shared by the dry run and the real run: the backend answers both with the
 *  same counters and only adds `preview` for the dry run. */
export interface DuplicateResolutionResult {
  success: boolean;
  resolved_count?: number;
  kept_count?: number;
  deleted_count?: number;
  errors?: string[];
  message?: string;
  error?: string;
  preview?: DuplicateResolutionPreviewGroup[] | null;
}

/** Dry run of the classic "Auto-Resolve Duplicates" panel (#1902). Admin only
 *  on the server; nothing is deleted. */
export function usePreviewDuplicateResolution() {
  return useMutation<DuplicateResolutionResult, Error, DuplicateStrategy>({
    mutationFn: (strategy) =>
      apiPost<DuplicateResolutionResult>('/duplicates/preview-resolution', { strategy }),
  });
}

/** Real run: keeps one book per group and deletes the rest. */
export function useExecuteDuplicateResolution() {
  const qc = useQueryClient();
  return useMutation<DuplicateResolutionResult, Error, {
    strategy: DuplicateStrategy; expected_preview: DuplicateResolutionPreviewGroup[];
  }>({
    mutationFn: (plan) =>
      apiPost<DuplicateResolutionResult>('/duplicates/execute-resolution', plan),
    // Books were deleted, so every list that can show them is stale -- not just
    // the duplicates view. Refresh on either outcome: a partial failure still
    // deletes some groups before it reports its errors.
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['duplicates'] });
      invalidateBookVisibilityViews(qc);
      void qc.invalidateQueries({ queryKey: ['book'] });
      void qc.invalidateQueries({ queryKey: ['adv-search'] });
      void qc.invalidateQueries({ queryKey: ['discover-strip'] });
    },
  });
}

// ── Generic user notices ───────────────────────────────────────────────────

export function useNotices(bookId?: string | number) {
  const suffix = bookId == null ? '' : `?book_id=${encodeURIComponent(String(bookId))}`;
  return useQuery<NoticeInbox>({
    queryKey: ['notices', bookId == null ? 'all' : String(bookId)],
    queryFn: () => apiGet<NoticeInbox>(`/api/v1/notices${suffix}`),
  });
}

export function useDismissNotice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (noticeId: number) =>
      apiPost<{ dismissed: number; remaining: number }>(`/api/v1/notices/${noticeId}/dismiss`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['notices'] }),
  });
}

export function useDismissNotices() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (noticeIds: number[]) =>
      dismissNoticeIdsInBatches(noticeIds, (batch) =>
        apiPost<{ dismissed: number; remaining: number }>('/api/v1/notices/dismiss', {
          notice_ids: batch,
        })),
    // A later batch can fail after an earlier one committed. Refresh on either
    // outcome so the banner reflects the server's actual remaining notices.
    onSettled: () => void qc.invalidateQueries({ queryKey: ['notices'] }),
  });
}

/** Queue a manual full duplicate scan (#1048). Runs as a background task, so the
 *  response only confirms it was queued — the list refreshes when it finishes. */
export function useTriggerDuplicateScan() {
  const qc = useQueryClient();
  return useMutation<{ success?: boolean; message?: string; task_id?: string;
    queued?: boolean; already_running?: boolean }>({
    mutationFn: () => apiPost('/api/v1/duplicates/scan'),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['duplicates'] }),
  });
}

// ── Info: About / Tasks ──────────────────────────────────────────────────────

export function useAbout() {
  return useQuery<AboutInfo>({
    queryKey: ['about'],
    queryFn: () => apiGet<AboutInfo>('/api/v1/about'),
    staleTime: 60000,
  });
}

export function useTasks() {
  return useQuery<{ items: TaskItem[] }>({
    queryKey: ['tasks'],
    queryFn: () => apiGet<{ items: TaskItem[] }>('/api/v1/tasks'),
    refetchInterval: 4000, // live queue
  });
}

/** What became of the files this person uploaded; for an admin, every import. */
export function useIngestResults() {
  return useQuery<{ items: IngestResult[] }>({
    queryKey: ['ingest-results'],
    queryFn: () => apiGet<{ items: IngestResult[] }>('/api/v1/ingest-results'),
    refetchInterval: 10000,
  });
}

export function useCancelTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (taskId: number | string) =>
      apiPost(`/api/v1/tasks/${encodeURIComponent(String(taskId))}/cancel`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['tasks'] }),
  });
}


export function useMagicShelfVisibility() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: number; visible: boolean }) =>
      apiPost(`/api/v1/magicshelves/${v.id}/visibility`, { visible: v.visible }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['magicshelves'] }),
  });
}
