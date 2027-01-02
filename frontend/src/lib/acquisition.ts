/**
 * Client contract for the gated OPDS acquisition API (`cps/api/acquisition.py`).
 *
 * Two rules this module exists to keep:
 *  1. The browser never sees a source URL or a credential. Every navigation step
 *     is an opaque server-issued `selection`, and every downloadable file is an
 *     opaque server-issued `offer_id`. Nothing here builds an upstream URL.
 *  2. "Downloaded" is not "imported". A job is only finished when the server
 *     returns a `result` (the import receipt) carrying real Calibre book IDs.
 */
import { collectSearch } from './acquisitionSearch';
import { apiDelete, apiGet, apiPatch, apiPost, apiUrl } from './api';

/* The job state machine lives in its own import-free module so the node unit
 * lane can exercise it directly; re-exported here so callers have one import. */
import type { AcquisitionJobState } from './acquisitionJobStates';

export {
  ACQUISITION_CANCELLABLE_STATES,
  ACQUISITION_TERMINAL_STATES,
  isAcquisitionPending,
} from './acquisitionJobStates';
export type { AcquisitionJobState } from './acquisitionJobStates';

export interface AcquisitionRuntime {
  available: boolean;
  /** Machine-readable preconditions that are not met, e.g. `ingest_unwritable`. */
  reasons: string[];
}

export interface AcquisitionConnection {
  file_managed?: boolean;
  id: string;
  label: string;
  adapter: string;
  enabled: boolean;
  revision: number;
}

/** Somebody wants this book, and nobody has picked a file for it yet. */
export interface BookWish {
  id: string;
  title: string;
  author: string;
  state: 'open' | 'ordered' | 'declined' | 'withdrawn' | 'arrived';
  /** The book, when it came into the library another way and this account may see it. */
  book_id: number | null;
  created_at: number;
  /** In an open one: the file picked last, which failed. */
  job_id: string | null;
  /** When the sources were last searched for it, and how many results fitted. */
  searched_at: number | null;
  found: number;
  /** Only in the administrator's list. */
  user_id?: number;
  requested_by?: string | null;
}

export interface AcquisitionInstanceState {
  /** People who need approval ask for a book and never see its files. */
  book_requests?: boolean;
  enabled_managed?: boolean;
  file_warnings?: string[];
  enabled: boolean;
  migration_status: 'ready' | 'needs_review' | 'unavailable';
  runtime: AcquisitionRuntime;
}

export interface AcquisitionOffer {
  format: 'EPUB' | 'PDF' | 'MOBI' | 'NZB' | 'Torrent';
  label: string | null;
  /** Stable per-file display identity — a React key, never an authorization. */
  identity: string;
  relation: string;
  /** Opaque, owner-bound, expiring. The only thing a request may reference. */
  offer_id: string;
}

export interface AcquisitionNavigation {
  title: string;
  /** The catalog's own line about this entry: an author, or what the list holds. */
  detail?: string | null;
  /** Selection for the entry's cover; see acquisitionCoverUrl. */
  cover?: string | null;
  relations: string[];
  /** Opaque server-side cursor; pass back as `?selection=`. */
  selection: string;
}

export interface AcquisitionPublication {
  unavailable_reason?: string;
  /** Somebody else is waiting for this one; never says who. */
  already_requested?: boolean;
  title: string;
  identity: string;
  authors: string[];
  languages: string[];
  description: string | null;
  cover?: string | null;
  offers: AcquisitionOffer[];
  navigation: AcquisitionNavigation[];
}

export interface AcquisitionSearchCapability {
  title: string;
  selection: string;
}

export interface AcquisitionSection {
  title: string;
  publications: AcquisitionPublication[];
  navigation: AcquisitionNavigation[];
}

export interface AcquisitionCatalog {
  /** Original word search alongside Shelfmark books or a selected book's files. */
  manual?: AcquisitionNavigation;
  authors?: string[];
  title: string;
  protocol: string;
  publications: AcquisitionPublication[];
  navigation: AcquisitionNavigation[];
  pagination: AcquisitionNavigation[];
  searches: AcquisitionSearchCapability[];
  groups: AcquisitionSection[];
  facets: { title: string; navigation: AcquisitionNavigation[] }[];
  /** A search that asks several sources: the ones whose results are in this answer,
   *  and the names of those still searching and of those that did not answer. */
  searched?: string[];
  searching?: string[];
  unanswered?: string[];
}

export interface AcquisitionReceipt {
  /** Real Calibre IDs from the import receipt, already filtered to the ones
   *  this account may actually see. */
  book_ids: number[];
  disposition: 'imported' | 'already_imported' | 'existing_retained';
}

export interface AcquisitionJob {
  id: string;
  connection_id: string;
  state: AcquisitionJobState | string;
  add_to_my_library: boolean;
  cancel_requested: boolean;
  error_code: string | null;
  claim_count: number;
  title: string | null;
  /** Present on a bundle's original job and any selected sibling jobs. */
  bundle_parent_id?: string | null;
  /** True only while this job is the original anchor and can accept choices. */
  bundle_selectable?: boolean;
  result?: AcquisitionReceipt;
}

export interface AcquisitionBundleCandidate {
  /** Opaque, owner-bound candidate identity. Never a path or authorization by itself. */
  id: string;
  name: string;
  format: 'EPUB' | 'PDF' | 'MOBI';
  size: number;
  job_id?: string;
  state?: string;
}

export interface AcquisitionBundleChoices {
  generation: string;
  candidates: AcquisitionBundleCandidate[];
}

export interface AcquisitionBootstrap {
  connections: AcquisitionConnection[];
  /** The account holds auto-approve, so a request starts immediately instead of
   *  queuing for an administrator. Drives the Download / Request button label. */
  can_acquire: boolean;
  /** This account asks for books; an administrator picks the files. */
  book_requests?: boolean;
  runtime: AcquisitionRuntime;
}

export interface AcquisitionProbe {
  title: string;
  protocol: string;
  browse: boolean;
  search_advertised: boolean;
  direct_download_advertised: boolean;
}

export interface AcquisitionGrant {
  id: number;
  name: string;
  access: boolean;
  auto_approve: boolean;
}

export interface AcquisitionConnectionInput {
  endpoint: string;
  auth_kind: 'none' | 'basic' | 'bearer';
  username: string;
  secret: string;
  /** Let this one catalog resolve to a private (home or LAN) address. The
   *  server expands it to the allowed ranges and scopes it to this catalog's
   *  origin; loopback, link-local and cloud metadata stay denied either way. */
  allow_private_network?: boolean;
  allow_mobi?: boolean;
  download_origins?: string[];
  tracker_origins?: string[];
  category?: string;
  client_id?: string;
  preset?: 'newznab' | 'torznab' | 'prowlarr' | 'jackett';
  remote_path?: string;
  local_path?: string;
}

const BASE = '/api/v1';

export function acquisitionCoverUrl(connectionId: string, cover: string): string {
  return apiUrl(`${BASE}/acquisition/cover?${new URLSearchParams({ connection: connectionId, selection: cover })}`);
}

/* ---------------------------------------------------------------- user side */

export function getAcquisitionBootstrap(): Promise<AcquisitionBootstrap> {
  return apiGet<AcquisitionBootstrap>(`${BASE}/acquisition`);
}

/** Browse or search one connection. `selection` is the server's opaque cursor
 *  (a navigation link, or the catalog's advertised search capability); `query`
 *  is only legal alongside a search selection. */
export async function getAcquisitionCatalog(
  connection: string,
  options?: { selection?: string; query?: string; signal?: AbortSignal; onPartial?: (catalog: AcquisitionCatalog) => void },
): Promise<AcquisitionCatalog> {
  let first = true;
  const read = (seen: string[]) => {
    const params = new URLSearchParams({ connection });
    if (options?.selection) params.set('selection', options.selection);
    if (options?.query) params.set('q', options.query);
    // Even with no answers yet, a poll continues the file search.
    if (!first) params.set('seen', seen.join(','));
    first = false;
    return apiGet<AcquisitionCatalog>(`${BASE}/acquisition/catalog?${params.toString()}`, { signal: options?.signal });
  };
  return collectSearch(read, options?.onPartial, options?.signal);
}

export function getAcquisitionJobs(): Promise<{ jobs: AcquisitionJob[] }> {
  return apiGet<{ jobs: AcquisitionJob[] }>(`${BASE}/acquisition/jobs`);
}

export function getAcquisitionBundleChoices(jobId: string): Promise<AcquisitionBundleChoices> {
  return apiGet<AcquisitionBundleChoices>(`${BASE}/acquisition/jobs/${encodeURIComponent(jobId)}/books`);
}

export function selectAcquisitionBundleBook(
  jobId: string,
  body: { generation: string; candidate_id: string },
): Promise<AcquisitionJob> {
  return apiPost<AcquisitionJob>(`${BASE}/acquisition/jobs/${encodeURIComponent(jobId)}/books`, body);
}

/** `idempotency_key` is unique per (owner, key), so a double-click or a retried
 *  5xx resolves to the same job instead of two downloads. */
export function createAcquisitionJob(body: {
  connection_id: string;
  offer_id: string;
  idempotency_key: string;
  add_to_my_library: boolean;
}): Promise<AcquisitionJob> {
  return apiPost<AcquisitionJob>(`${BASE}/acquisition/jobs`, body);
}

export function getBookWishes(): Promise<{ wishes: BookWish[] }> {
  return apiGet(`${BASE}/acquisition/wishes`);
}

export function askForBook(book: { title: string; author?: string; connection_id?: string }): Promise<BookWish> {
  return apiPost(`${BASE}/acquisition/wishes`, book);
}

export function askForBooks(books: { title: string; author: string }[]): Promise<{ wishes: BookWish[] }> {
  return apiPost(`${BASE}/acquisition/wishes`, { books });
}

/** A book by an author on the shelves that the library doesn't have. */
export interface MissingBook { work: string; title: string; year: number | null; cover_id: number | null; requested: boolean }

export function getMissingByAuthor(authorId: string): Promise<{ author: string; books: MissingBook[] }> {
  return apiGet(`${BASE}/acquisition/authors/${encodeURIComponent(authorId)}/missing`);
}

export function missingCoverUrl(id: number): string {
  return apiUrl(`${BASE}/acquisition/authors/cover/${id}`);
}

export function withdrawBookWish(id: string): Promise<BookWish> {
  return apiPost(`${BASE}/acquisition/wishes/${encodeURIComponent(id)}/withdraw`);
}

/** The file that was picked for a wish. The job belongs to whoever asked. */
export function orderForWish(
  id: string, offer: { connection_id: string; offer_id: string; idempotency_key: string },
): Promise<AcquisitionJob> {
  return apiPost(`${BASE}/acquisition/wishes/${encodeURIComponent(id)}/order`, offer);
}

export function cancelAcquisitionJob(id: string): Promise<AcquisitionJob> {
  return apiPost<AcquisitionJob>(`${BASE}/acquisition/jobs/${encodeURIComponent(id)}/cancel`);
}

export function retryAcquisitionJob(id: string): Promise<AcquisitionJob> {
  return apiPost<AcquisitionJob>(`${BASE}/acquisition/jobs/${encodeURIComponent(id)}/retry`);
}

/* --------------------------------------------------------------- admin side */

export function getAcquisitionSettings(): Promise<AcquisitionInstanceState> {
  return apiGet<AcquisitionInstanceState>(`${BASE}/admin/acquisition`);
}

export function setAcquisitionSettings(
  change: { enabled?: boolean; book_requests?: boolean },
): Promise<AcquisitionInstanceState> {
  return apiPatch<AcquisitionInstanceState>(`${BASE}/admin/acquisition`, change);
}

export function getRequestedBooks(): Promise<{ wishes: BookWish[] }> {
  return apiGet(`${BASE}/admin/acquisition/wishes`);
}

export function declineBookWish(id: string): Promise<BookWish> {
  return apiPost(`${BASE}/admin/acquisition/wishes/${encodeURIComponent(id)}/decline`);
}

export function getAcquisitionConnections(): Promise<{ connections: AcquisitionConnection[] }> {
  return apiGet<{ connections: AcquisitionConnection[] }>(`${BASE}/admin/acquisition/connections`);
}

export function createAcquisitionConnection(
  label: string,
  config: AcquisitionConnectionInput,
  adapter = 'opds',
): Promise<AcquisitionConnection> {
  return apiPost<AcquisitionConnection>(`${BASE}/admin/acquisition/connections`, {
    label, adapter, config,
  });
}

export function setAcquisitionConnectionEnabled(id: string, enabled: boolean): Promise<{ ok: true }> {
  return apiPatch<{ ok: true }>(`${BASE}/admin/acquisition/connections/${encodeURIComponent(id)}`, { enabled });
}

/** Reads a bounded catalog document only — it never follows an acquisition link
 *  and never downloads a book. */
export function probeAcquisitionConnection(id: string): Promise<AcquisitionProbe> {
  return apiPost<AcquisitionProbe>(`${BASE}/admin/acquisition/connections/${encodeURIComponent(id)}/probe`);
}

export function getAcquisitionGrants(): Promise<{ users: AcquisitionGrant[] }> {
  return apiGet<{ users: AcquisitionGrant[] }>(`${BASE}/admin/acquisition/users`);
}

export function setAcquisitionGrant(
  ownerId: number,
  grant: { access: boolean; auto_approve: boolean },
): Promise<{ ok: true }> {
  return apiPatch<{ ok: true }>(`${BASE}/admin/acquisition/users/${ownerId}`, grant);
}

export function getAcquisitionApprovalQueue(): Promise<{ jobs: (AcquisitionJob & { owner_id: number })[] }> {
  return apiGet<{ jobs: (AcquisitionJob & { owner_id: number })[] }>(`${BASE}/admin/acquisition/jobs`);
}

export function approveAcquisitionJob(id: string): Promise<AcquisitionJob> {
  return apiPost<AcquisitionJob>(`${BASE}/admin/acquisition/jobs/${encodeURIComponent(id)}/approve`);
}

export function getAcquisitionConnection(id: string): Promise<AcquisitionConnection & { config: AcquisitionConnectionInput & { has_secret: boolean; private_origins?: string[] } }> {
  return apiGet(`${BASE}/admin/acquisition/connections/${encodeURIComponent(id)}`);
}

export function editAcquisitionConnection(id: string, label: string, config: Partial<AcquisitionConnectionInput>, expected_revision?: number): Promise<{ ok: true }> {
  return apiPatch(`${BASE}/admin/acquisition/connections/${encodeURIComponent(id)}`, { label, config, expected_revision });
}

export function deleteAcquisitionConnection(id: string): Promise<{ ok: true }> {
  return apiDelete(`${BASE}/admin/acquisition/connections/${encodeURIComponent(id)}`);
}

export function rejectAcquisitionJob(id: string): Promise<{ ok: true }> {
  return apiPost(`${BASE}/admin/acquisition/jobs/${encodeURIComponent(id)}/reject`);
}
