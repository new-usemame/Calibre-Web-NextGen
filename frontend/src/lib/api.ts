/* Typed fetch helpers — same-origin, credentials included. */
import { noteConnection } from './connection';

declare global {
  interface Window { __CWNG_PREFIX__?: string; }
}

// Reverse-proxy mount prefix (e.g. "/cwa" when the app is served at
// https://host/cwa/). The server injects window.__CWNG_PREFIX__ into the SPA
// shell from request.script_root; fall back to deriving it from the current
// path (strip the "/app…" SPA segment) so a stale cached shell still works.
// Empty string when mounted at the domain root — the common case.
function _detectPrefix(): string {
  if (typeof window === 'undefined') return '';
  const injected = window.__CWNG_PREFIX__;
  if (injected !== undefined && injected !== null) return injected.replace(/\/+$/, '');
  const derived = window.location.pathname.replace(/\/app(\/.*)?$/, '');
  return derived.replace(/\/+$/, '');
}

export const BASE_PREFIX: string = _detectPrefix();

/** Prefix an app-internal API/route path with the reverse-proxy mount prefix. */
export function apiUrl(path: string): string {
  return BASE_PREFIX + path;
}

/** Prefix a server-generated resource URL (cover/download/read) with the mount
 *  prefix. Leaves absolute (http/https/protocol-relative) and data: URLs — e.g.
 *  an external metadata provider's cover — untouched, and is idempotent: a value
 *  that already carries the prefix (e.g. a Flask url_for path returned by an
 *  apply endpoint) is not prefixed a second time. */
export function resourceUrl(u: string): string {
  if (/^(https?:)?\/\//i.test(u) || u.startsWith('data:')) return u;
  if (BASE_PREFIX && (u === BASE_PREFIX || u.startsWith(BASE_PREFIX + '/'))) return u;
  return BASE_PREFIX + u;
}

/** Apply the reverse-proxy mount prefix (#571) to a SERVER-GENERATED `srcset`.
 *  Deliberately not a general srcset parser: it splits on every comma and only
 *  recognises a literal space before the descriptor, which is correct for the
 *  `"/cover/<id>/<res>?c=<n> <n>x"` candidates the API emits and wrong for a
 *  `data:` URL or any URL containing a comma. Pass it only server-built cover
 *  srcsets; use resourceUrl() for anything else. */
export function resourceSrcSet(set: string): string {
  return set
    .split(',')
    .map((candidate) => candidate.trim())
    .filter(Boolean)
    .map((candidate) => {
      const space = candidate.indexOf(' ');
      return space < 0
        ? resourceUrl(candidate)
        : resourceUrl(candidate.slice(0, space)) + candidate.slice(space);
    })
    .join(', ');
}

export interface ServerFeatures {
  hide_books: boolean;
  mail_configured: boolean;
  public_registration: boolean;
  anon_browse: boolean;
  kobo_sync: boolean;
  /** The admin's KOReader sync switch. Pairing a KOReader by code and the
   *  ready-made plugin download follow it. Absent on older servers → treat as
   *  off, so the SPA never offers calls such a server does not have. */
  koreader_sync?: boolean;
  /** #870 — the admin's "Sync Magic Shelves to Kobo" setting. A smart shelf's
   *  per-shelf mark is inert while this is off, so the SPA only offers the
   *  toggle when it can actually do something. Absent on older servers →
   *  treat as off. */
  kobo_sync_magic_shelves?: boolean;
  /** Stage 0 Kobo two-way annotation sync — the admin's instance switch.
   *  Absent on older servers → treat as off, so the SPA does not call a
   *  preference endpoint that would 404. */
  kobo_two_way_annotations?: boolean;
  kindle_usb?: boolean;
  /** Readers may set up notifications too; admins always can. */
  reader_notifications?: boolean;
  /** #1288 — the admin's "Enable Uploads" switch. Classic gates its navbar
   *  upload button on this; the SPA offered Upload regardless. Absent on older
   *  servers → treat as ON, matching the server's column default (the other
   *  flags here are opt-in features and default off; this one is not). */
  uploading?: boolean;
}

export interface SidebarLink {
  name: string;
  url: string;
}

export interface Me {
  id: number;
  name: string;
  locale: string;
  theme: string;
  /** #701 — UI font preset keys (see lib/fonts.ts). Absent on older servers. */
  ui_font_body?: string;
  ui_font_display?: string;
  date_region?: string;
  role: Record<string, boolean>;
  /** Sidebar-entry visibility (#585) — {key: enabled}. Mirrors the classic UI's
   *  per-user/instance sidebar_view config. Absent on older servers → treat
   *  every entry as visible. */
  sidebar?: Record<string, boolean>;
  /** Saved per-user sidebar order (#585 v2) — list of entry keys. Absent/empty
   *  → the SPA default order. */
  sidebar_order?: string[];
  /** Generic per-user UI preferences. null means the account has never stored
   * that preference, allowing one-time adoption from the local fallback. */
  preferences?: Record<string, boolean | null>;
  /** Custom profile picture (#668) — a `data:image/…;base64,…` URI set in the
   *  classic profile-pictures panel, or null when the user has none. Absent on
   *  older servers → treat as null (falls back to the neutral glyph). */
  avatar?: string | null;
  /** #866 — the account's "Sync only selected shelves to Kobo" setting. The
   *  shelf page warns when a shelf is marked for Kobo sync while this is off,
   *  because the mark does nothing until it is on. Absent on older servers →
   *  stay quiet rather than warn wrongly. */
  kobo_only_shelves_sync?: boolean;
  /** Signed in by the reverse proxy, with a password form to switch to (#3289). */
  can_choose_local_sign_in?: boolean;
  opds_only_shelves_sync?: boolean;
  features?: ServerFeatures;
  instance_name?: string;
  /** Links an administrator added to the sidebar (#1785). Absent on older servers. */
  sidebar_links?: SidebarLink[];
  /** Instance support links, resolved by the server for this account. */
  support?: {
    show_project_links: boolean;
    url: string | null;
    label: string | null;
    /** This administrator has run the app for a month and hasn't been asked for support yet. */
    ask?: boolean;
  };
  display?: {
    books_per_page: number;
    random_books: number;
  };
  /** Per-user catalog landing preferences (#498), persisted server-side. */
  catalog?: {
    default_filter: AdvancedSearchParams | null;
    /** Selected administrator-enabled Calibre fields for card/table display. */
    custom_field_ids?: number[] | null;
    /** Per-user display-label overrides keyed by Calibre custom-column id. */
    custom_field_labels?: Record<string, string> | null;
  };
  /** Named My Library mode. Older servers omit it and therefore behave as the
   * whole-library mode that predates per-user selections. */
  library_mode?: 'monolibrary' | 'personal_library';
  my_library_seeded?: boolean;
  show_my_library_intro?: boolean;
  can_switch_library_mode?: boolean;
  library_mode_managed?: boolean;
  /** Virtual library: this account may browse the admin-configured book
   *  sources. Server-derived (feature on AND the account is granted), so the
   *  nav gate never has to reason about role bits. Absent on older servers →
   *  the entry stays hidden, which is the correct default-off behaviour. */
  acquisition_access?: boolean;
  /** This account has a highlight or note somewhere. Older servers omit it. */
  has_highlights?: boolean;
  /** Administrators only: book requests waiting for a decision. */
  book_requests_waiting?: number;
}

export type ReadingStatus = 'unread' | 'finished' | 'in_progress' | 'did_not_finish' | 'on_hold';

export interface Book {
  /** Library stars (0–5 in half steps). */
  rating?: number | null;
  personal_rating?: number | null;
  household_rating?: number | null;
  id: number;
  title: string;
  authors: string[];
  /** Matches `authors` by position. Older servers omit it. */
  author_ids?: number[];
  series: string | null;
  /** First associated series ID, for direct navigation from book cards. */
  series_id?: number | null;
  series_index: number | null;
  cover_url: string | null;
  formats: string[];
  /** Tag names (#725) — powers the table view's Tags column. Absent on older
   *  servers that predate the list-item tags field → treat as no tags. */
  tags?: string[];
  date_added?: string | null;
  last_modified?: string | null;
  read?: boolean;
  /** Caller-owned favorite state, resolved in bulk for every list page. */
  favorited?: boolean | null;
  /** How far this account is in the browser's reader (0–100). Older servers omit it. */
  web_progress?: number | null;
  read_status?: ReadingStatus;
  /** Sync-driven tri-state marker for library cards; absent on older servers. */
  in_progress?: boolean;
  archived?: boolean;
  /** Personal-library declutter state. Present on list items from current servers. */
  hidden?: boolean;
  /** Shelves the viewer can see that hold this book, in their shelf order
   *  (#1254). Absent on older servers → no shelf tags. */
  shelves?: { id: number; name: string }[];
  /** Lists that reach past the reader's own library: the Global Library, and a
   * shared shelf holding books they don't have. Absent means the book is treated
   * as part of the library. */
  in_my_library?: boolean;
  /** Sent with `in_my_library` on a shared shelf: the book can be opened and
   *  downloaded from there without adding it. */
  accessible_via_public_shelf?: boolean;
  /** Compact list-field values keyed by Calibre custom-column id. Definitions
   * arrive once on the surrounding page response. */
  custom_columns?: Record<string, CustomColumnValue[]>;
}

export interface ListCustomColumnDefinition {
  id: number;
  name: string;
  datatype: 'int' | 'float' | 'datetime' | string;
}

export interface UserNotice {
  id: number;
  type: string;
  scope: 'global' | 'book';
  occurred_at: string | null;
  book: { id: number; uuid: string | null; title: string | null } | null;
  payload: Record<string, unknown>;
}

export interface NoticeInbox {
  notices: UserNotice[];
  summary: { count: number };
}

export interface BookFormat {
  format: string;
  size_bytes: number;
  download_url: string;
  read_url: string;
  /** Raw book bytes served inline under viewer_required (used by epub.js).
   *  Optional while a newly-deployed SPA can still meet an older API worker. */
  content_url?: string;
}

/** An active physical reader registered through Kobo or KOReader sync. */
/** Another user's eReader an admin can email a book to (fork #276, #2296). */
export interface OtherEreader {
  id: number;
  name: string;
  emails: string[];
}

export interface DeliveryDevice {
  public_id: string;
  label: string;
  type: string;
  model: string | null;
  active: boolean;
  can_receive_books: boolean;
}

export interface DeviceDeliveryResult {
  delivery_id?: number;
  format?: string;
  queued: boolean;
  state: string;
  message: string;
}

/** A linked entity (author, series, tag, publisher, language). id is numeric
 *  for most entities and a string lang_code for languages. */
export interface EntityRef {
  id: number | string;
  name: string;
}

export interface CustomColumnBreadcrumb {
  name: string;
  path: string;
}

export interface CustomColumnValue {
  value: string | number | boolean | null;
  extra: string | number | null;
  value_html?: string;
  /** Present for a hierarchical text/enumeration column: the trail computed
   *  by hierarchy.py, including its handling of empty segments. */
  breadcrumbs?: CustomColumnBreadcrumb[];
}

export interface CustomColumn {
  id: number;
  label: string;
  name: string;
  datatype: string;
  is_multiple: boolean;
  /** True when this column's values are a dotted hierarchy rather than
   *  atomic strings (a flat Dewey `778.3` column is false). Older servers
   *  omit it; treat that as false. */
  hierarchical?: boolean;
  /** Whether this user may open the column's browse page. Separate from
   *  `hierarchical`; older servers omit it and callers must fail closed
   *  (render plain text, never a link). */
  browsable?: boolean;
  values: CustomColumnValue[];
}

export interface BookDetail {
  id: number;
  /** Absent on older servers. */
  uuid?: string | null;
  title: string;
  authors: EntityRef[];
  series: EntityRef | null;
  series_index: string;
  /** Calibre rating on a 0–10 scale (half-star granularity: 9 → 4.5 stars),
   *  or null when the book is unrated. Divide by 2 for a 0–5 star display. */
  rating: number | null;
  personal_rating?: number | null;
  household_rating?: number | null;
  cover_url: string | null;
  /** Density candidates for the detail cover (`sm` 1x, `md` 2x). Absent on
   *  older servers — fall back to `cover_url` alone. */
  cover_srcset?: string | null;
  /** True when cover_url points at this viewer's private override. */
  using_my_cover?: boolean;
  /** The authoritative shared-library cover, unaffected by a private override. */
  library_cover_url?: string | null;
  pubdate: string | null;
  date_added: string | null;
  last_modified: string | null;
  description_html: string | null;
  /** Browser/watch-folder name captured before Calibre renames the import. */
  original_filename: string | null;
  tags: EntityRef[];
  languages: EntityRef[];
  publishers: EntityRef[];
  identifiers: { type: string; val: string; url: string | null; label: string }[];
  /** Displayable Calibre custom metadata; optional for rolling upgrades. */
  custom_columns?: CustomColumn[];
  formats: BookFormat[];
  read: boolean;
  read_status?: ReadingStatus;
  archived: boolean;
  favorited: boolean;
  hidden: boolean;
  /** Current user's visible highlights/notes for this book. Older servers omit it. */
  annotation_count?: number;
  /** Membership for personal-library detail deep links. Older servers omit it,
   *  which preserves the historical whole-library behavior. */
  in_my_library?: boolean;
  /** Read/download access through a public shelf without personal membership. */
  accessible_via_public_shelf?: boolean;
  /** Sync-driven "currently reading" tri-state (fork #634) — true when KOReader/
   *  Kobo reports the book as in progress (read_status IN_PROGRESS) and it isn't
   *  marked read. Distinct from `read`; matches the classic detail page marker. */
  in_progress: boolean;
  /** How far this account is in the browser's reader (0–100). Older servers omit it. */
  web_progress?: number | null;
  /** KOReader/Kobo synced reading progress as a percentage (0–100), or null when
   *  not synced. */
  kosync_progress: number | null;
  /** When progress was last synced, as an ISO Date, or null when not synced. */
  kosync_progress_timestamp: string | null;
  /** When progress was first synced (the "started reading" date), as a
   *  ISO date, or null when not synced or for progress that predates
   *  this field. */
  kosync_progress_created_at: string | null;
  /** Allowed conversion source/target formats for this book, derived from the
   *  configured converters and formats already present (mirror of the legacy
   *  edit page). Absent on older servers → no conversion UI. */
  convert_options?: {
    sources: string[];
    targets: string[];
  };
}

export interface BooksPage {
  items: Book[];
  page: number;
  per_page: number;
  total: number;
  /** Effective server-validated sort and enabled scalar custom-column choices. */
  sort?: string;
  sort_persistable?: boolean;
  custom_sort_options?: { value: string; label: string }[];
  custom_column_definitions?: ListCustomColumnDefinition[];
}

/** One browsable custom column (tag-like: text/enumeration datatype).
 *  `hierarchical` marks columns whose stored values form a Calibre-style
 *  dotted hierarchy (e.g. `Computers.DB.Oracle`) — those render as a tree.
 *  When false the values are atomic strings (Dewey `778.3` is ONE
 *  classification, not a `778` parent with a `3` child) and the tree
 *  endpoint returns them as a one-level list of whole values. */
export interface CcColumn {
  id: number;
  name: string;
  datatype: string;
  hierarchical: boolean;
}

export interface CcColumnsPage {
  items: CcColumn[];
}

/** What may be done to a value, decided server-side by hierarchy.py.
 *
 *  Only the rules that depend on the value ALONE appear here. Whether a
 *  value can receive a move, or be a merge destination, depends on what
 *  the user has ticked or cut right now — client state the server cannot
 *  see — so those stay in the editor.
 *
 *  `merge_reason` is a stable code, not prose, so a client can render its own
 *  wording. Absent on older servers: fall back to the local derivation. */
export interface CcNodeAvailability {
  can_delete: boolean;
  delete_reason: string | null;
  can_merge_source: boolean;
  merge_reason: string | null;
  /** Whether this value can move one place among its OWN siblings. Published
   *  rather than derived, because the answer turns only on the node's place in
   *  its parent's list -- unlike `can_merge_into`, which needs the live
   *  selection and so has to be worked out here. Absent on older servers, where
   *  the buttons stay hidden. */
  can_move_up?: boolean;
  move_up_reason?: string | null;
  can_move_down?: boolean;
  move_down_reason?: string | null;
}

/** One node of a custom column's browse tree. `path` is the canonical dotted
 *  path from the root (e.g. `Computers.DB`) for a hierarchical column, and the
 *  whole stored value for a flat one. `count` is direct hits on the exact
 *  value, `total_count` includes every descendant — always equal for a flat
 *  node, which has none.
 *
 *  `available` is optional so the SPA still works against a server that predates
 *  it; `CcValueEditor` falls back to deriving `can_delete` from `children`. */
export interface CcNode {
  name: string;
  path: string;
  count: number;
  total_count: number;
  available?: CcNodeAvailability;
  children: CcNode[];
}

export interface CcTree {
  column: CcColumn;
  nodes: CcNode[];
}

/** Editor choices are independent of personal browse visibility. */
export interface CcPickerValues {
  hierarchical: boolean;
  is_multiple: boolean;
  entries: { value: string; depth: number }[];
}

/** Books under one node of a custom column (or all books carrying any value
 *  in the column when no path was requested). */
export interface CcBooksPage extends BooksPage {
  path: string;
  column: { id: number; name: string };
}

/** One value that a rename (or move) would fold into an existing one.
 *  `value` is UNIQUE in calibre's custom-column tables, so landing on a
 *  taken spelling IS a merge — never applied without the caller's explicit
 *  `confirm_merges`, mirroring the tag editor. */
export interface CcValueConflict {
  from: string;
  into: string;
  books: number;
}

/** Result of one custom-column value mutation. */
export interface CcValueWriteResult {
  books: number;
  /** rename/move: the old->new value mapping actually applied. */
  renamed?: Record<string, string>;
  merged?: CcValueConflict[];
  /** delete: the values removed. merge: the values folded in. */
  deleted?: string[];
  /** create: the value and its (always 0) book count. */
  created?: string;
  path?: string;
}

/** One row in an entity-browse list, with how many books reference it. */
export interface EntityListItem extends EntityRef {
  count: number;
  cover_url?: string;
}

export interface EntityList {
  items: EntityListItem[];
}

export interface Shelf {
  id: number;
  name: string;
  is_public: boolean;
  is_owner: boolean;
  kobo_sync: boolean;
  count: number;
  can_edit?: boolean;
  opds_expose?: boolean;
}

export interface ShelfDetail extends Shelf {
  items: Book[];
  page: number;
  per_page: number;
  total: number;
  can_edit: boolean;
  custom_column_definitions?: ListCustomColumnDefinition[];
}

/** A custom column the advanced search can filter on (#2365). */
export interface SearchCustomColumn {
  id: number;
  name: string;
  datatype: 'bool' | 'int' | 'float' | 'datetime' | 'text' | 'series' | 'comments' | 'enumeration' | 'rating';
  enum_values?: string[];
}

export interface SearchOptions {
  tags: EntityRef[];
  series: EntityRef[];
  languages: EntityRef[];
  formats: string[];
  custom_columns?: SearchCustomColumn[];
}

export interface AdvancedSearchParams {
  title?: string;
  authors?: string;
  publisher?: string;
  comments?: string;
  read_status?: 'all' | 'read' | 'unread' | 'in_progress' | 'did_not_finish' | 'on_hold';
  publishstart?: string;
  publishend?: string;
  rating_high?: string;
  rating_low?: string;
  include_tag?: (string | number)[];
  exclude_tag?: (string | number)[];
  include_serie?: (string | number)[];
  exclude_serie?: (string | number)[];
  include_language?: (string | number)[];
  exclude_language?: (string | number)[];
  include_extension?: string[];
  exclude_extension?: string[];
  shelf_count?: { operator: 'exactly' | 'at_least' | 'at_most'; count: number };
  /** Custom-column criteria keyed by the classic form's field names:
   *  custom_column_<id> (text/series/enumeration/rating/Yes-No) and
   *  custom_column_<id>_low|_high (numbers) or _start|_end (dates). */
  custom?: Record<string, string>;
  /** Search the whole archive, or the part missing from the user's library,
   *  instead of their own library. */
  scope?: 'global' | 'unowned';
  sort?: string;
}

export interface AdvSearchResult {
  items: Book[];
  page: number;
  per_page: number;
  total: number;
  criteria: string;
  sort?: string;
  sort_persistable?: boolean;
  custom_sort_options?: { value: string; label: string }[];
  custom_column_definitions?: ListCustomColumnDefinition[];
}

export interface AppPassword {
  id: number;
  label: string;
  created_at: string | null;
  last_used_at: string | null;
}

/** One browser the account is signed in with (GET /account/sign-ins). */
export interface SignIn {
  id: number;
  browser: string | null;
  system: string | null;
  way: 'password' | 'link' | 'sso' | null;
  created_at: string | null;
  last_used_at: string;
  current: boolean;
}

/** Mirrors the server-side valid_password() settings. */
export interface PasswordPolicy {
  enabled: boolean;
  min_length: number;
  number: boolean;
  lower: boolean;
  upper: boolean;
  letter: boolean;
  special: boolean;
}

export interface Account {
  name: string;
  email: string;
  /** The new address that waits for the code sent to it, or an empty string.
   *  `email` keeps the old one until then. */
  email_to_confirm: string;
  kindle_mail: string;
  kindle_mail_subject: string;
  mail_body_text: string | null;
  kobo_only_shelves_sync: boolean;
  opds_only_shelves_sync: boolean;
  opds_shelves_newest_first: boolean;
  locale: string;
  default_language: string;
  theme: string;
  ui_font_body: string;
  ui_font_display: string;
  date_region: string;
  role: Record<string, boolean>;
  can_change_password: boolean;
  password_policy: PasswordPolicy;
  /** False for an account with no password yet (reverse-proxy auto-create, #2572). */
  has_password: boolean;
  locales: { id: string; name: string }[];
  languages: { id: string; name: string }[];
  app_passwords: AppPassword[];
  /** Null when the server has no Hardcover support. The key itself is never sent. */
  hardcover: { key_saved: boolean; sends_progress: boolean } | null;
  library_mode: 'monolibrary' | 'personal_library';
  my_library_seeded: boolean;
  /** New books join My Library by themselves (#2791). */
  auto_add_new_books: boolean;
  /** Books that match a rule join it instead (#3271). */
  library_rule: boolean;
  show_my_library_intro: boolean;
  can_switch_library_mode: boolean;
  library_mode_managed: boolean;
}

/** Stock-Kobo credential plus the non-secret server address KOReader expects. */
export interface KoboSyncToken {
  user_id: number;
  configured: boolean;
  sync_url: string | null;
  server_url: string;
  is_localhost: boolean;
  /** False when the account lacks download permission: the Kobo's library sync is refused (#2807). */
  download_allowed?: boolean;
}

/** A KOReader device waiting for its pairing code to be answered. The name is
 *  whatever the device calls itself; `same_network` is whether it asked from
 *  the network this browser is on (null when the server cannot tell). */
export interface KoreaderPairRequest {
  user_code: string;
  device_name: string;
  requested_at: string | null;
  expires_at: string | null;
  ip: string | null;
  same_network?: boolean | null;
  status: 'pending' | 'approved' | 'denied' | 'claimed';
}

export interface ProfileUpdate {
  email?: string;
  kindle_mail?: string;
  kindle_mail_subject?: string;
  mail_body_text?: string;
  kobo_only_shelves_sync?: boolean;
  opds_only_shelves_sync?: boolean;
  opds_shelves_newest_first?: boolean;
  locale?: string;
  default_language?: string;
  theme?: string;
  ui_font_body?: string;
  ui_font_display?: string;
  date_region?: string;
}

/** Stage 0 Kobo two-way annotation sync — per-book observed state. The feature
 *  is deliberately inert; this is preference + evidence display only. */
export interface KoboTwoWayBookState {
  book_id: number;
  /** null when the book left the library or the title lookup failed. */
  title: string | null;
  authority_status: 'unseeded' | 'seeding' | 'authoritative' | 'quarantined' | 'disabled';
  opaque_content_status: 'unknown' | 'absent' | 'present';
  quarantine_reason: string | null;
  seeded_at: string | null;
  /** false ⇔ authority_status 'disabled' (the user's per-book opt-out). */
  enabled: boolean;
  /** false for pipeline states ('seeding'/'authoritative'/'quarantined') —
   *  those are sync evidence, and the toggle must not silently erase them. */
  can_toggle: boolean;
}

export interface KoboTwoWaySettings {
  /** Admin-owned instance kill switch (read-only here). */
  instance_enabled: boolean;
  /** Server env override — can only ever force the feature off. */
  emergency_disabled: boolean;
  /** Whether Kobo sync is configured at all (classic setup prerequisite). */
  kobo_available: boolean;
  /** The user's own opt-in. */
  enabled: boolean;
  /** 'all': every book syncs as it becomes ready. 'selected': user picks. */
  scope: 'all' | 'selected';
  books: KoboTwoWayBookState[];
}

export interface KoboTwoWayUpdate {
  enabled?: boolean;
  scope?: 'all' | 'selected';
}

export interface BookMetadata {
  id: number;
  title: string;
  authors: string;
  series: string;
  series_index: number | string;
  tags: string;
  publishers: string;
  languages: string;
  comments: string;
  rating: number;
  /** Publication date as YYYY-MM-DD, or "" when the book has no pubdate
   *  (calibre's year-101 DEFAULT_PUBDATE sentinel). Editable in the SPA (#689). */
  pubdate: string;
  identifiers: { type: string; val: string }[];
  /** User-defined calibre columns (#pages, #status, …), editable since #997.
   *  `value` is always the string the server parses back — '' is "no value",
   *  bool is 'True'/'False', datetime is YYYY-MM-DD, rating is 0-5 half-stars,
   *  and a multi-value column is comma-joined. */
  custom_columns?: EditableCustomColumn[];
  /** Key of the custom column that a fetched page count goes into. */
  page_count_column?: string | null;
  /** Switches that keep this book's reading away from Hardcover. Holds only
   *  the ones the server offers; empty when Hardcover sync is off. */
  hardcover_exclusions?: HardcoverExclusions;
  errors?: Record<string, string>;
}

export interface HardcoverExclusions {
  annotations?: boolean;
  reading_progress?: boolean;
}

export interface EditableCustomColumn {
  id: number;
  /** The key to POST this column back under, e.g. 'custom_column_7'. Built
   *  server-side so the client never has to know the naming rule. */
  key: string;
  label: string;
  name: string;
  /** text | comments | int | float | bool | datetime | rating | enumeration */
  datatype: string;
  is_multiple: boolean;
  value: string;
  /** Allowed values, enumeration columns only. */
  enum_values?: string[];
  /** Text columns only: true when the stored values form a dotted hierarchy,
   *  false when they are flat atomic values. Decided by the server from the
   *  same detector the browse views use, so the picker cannot disagree with
   *  CcBrowse about which a column is. */
  hierarchical?: boolean;
}

/** Custom columns are sent flat, keyed as the server expects (`custom_column_7`),
 *  not as the definition list the GET returns. */
export type MetadataListMode = 'add' | 'replace' | 'remove';

export type MetadataUpdate = Partial<Omit<BookMetadata, 'id' | 'errors' | 'custom_columns'>> & {
  /** Request-level behavior for authors/tags/publishers/languages. Omission is
   *  the API's backwards-compatible replace behavior. */
  list_mode?: MetadataListMode;
  [key: `custom_column_${number}`]: string;
};

export interface UploadResult {
  queued: string[];
  errors: { filename: string; error: string }[];
}

export interface AdminUser {
  id: number;
  name: string;
  email: string;
  kindle_mail: string;
  locale: string;
  default_language: string;
  is_guest: boolean;
  roles: Record<string, boolean>;
  library_mode: 'monolibrary' | 'personal_library';
  my_library_seeded: boolean;
  /** New books join My Library by themselves (#2791). */
  auto_add_new_books: boolean;
  /** Books that match a rule join it instead (#3271). */
  library_rule: boolean;
  show_my_library_intro: boolean;
  can_switch_library_mode: boolean;
  library_mode_managed: boolean;
}

export interface LibraryModePayload {
  library_mode: 'monolibrary' | 'personal_library';
  my_library_seeded: boolean;
  /** New books join My Library by themselves (#2791). */
  auto_add_new_books: boolean;
  /** Books that match a rule join it instead (#3271). */
  library_rule: boolean;
  show_my_library_intro: boolean;
  can_switch_library_mode: boolean;
  library_mode_managed: boolean;
}

/** Server-wide state of the admin "Try My Library" intro card — shared by all
 *  administrators and persisted in app.db, so it survives sessions and browsers. */
export interface MyLibraryIntroState {
  status: 'not_enabled' | 'incomplete' | 'enabled';
  dismissed: boolean;
  snapshot_accounts: number;
  pending_accounts: number;
  failed_accounts: Array<{ user_id: number; name: string; error: string }>;
}

export interface GlobalLibraryPage extends BooksPage {
  library_mode: 'monolibrary' | 'personal_library';
  filter: 'all' | 'not_in_my_library';
  /** The author or series asked for, when this account may see a book of theirs. */
  of?: { kind: 'author' | 'series'; id: number; name: string } | null;
}

export interface LibraryRemovalImpact {
  affected_shelves: string[];
  kobo_removal_on_next_sync: boolean;
  reading_data_preserved: boolean;
}

export interface OAuthProvider {
  id: number;
  name: string;
  url: string;
}

export interface AuthConfig {
  instance_name?: string;
  public_registration: boolean;
  register_email: boolean;
  mail_configured: boolean;
  standard_login_disabled: boolean;
  oauth_providers: OAuthProvider[];
  remote_login: boolean;
  remote_login_url: string;
  /** The reverse proxy's account, while this browser chose the password sign-in (#3289). */
  proxy_account?: string | null;
}

export interface AboutInfo {
  counts: { books: number; authors: number; categories: number; series: number };
  versions: Record<string, string>;
}

export interface TaskItem {
  task_id: number | string;
  taskMessage: string;
  status?: string;
  progress: string;
  starttime?: string;
  runtime?: string;
  user: string;
  is_cancellable: boolean;
  stat: number;
  /** Converter output for a failed task, HTML-escaped by the server. */
  error?: string | null;
}

/** What became of one uploaded or dropped file (#2802). */
export interface IngestResult {
  id: number;
  time: string;
  filename: string;
  /** Whether the file is now in the library. */
  added: boolean;
  /** A translated sentence from the server. */
  message: string;
  book: { id: number; title: string } | null;
  /** Admins only: where the copy is, and the importer's own words. */
  saved_to: string | null;
  detail: string | null;
}

/** TaskItem.stat values (cps/services/worker.py STAT_*). */
export const TASK_FAILED = 1;
export const TASK_FINISHED = 3;
export const TASK_ENDED = 4;
export const TASK_CANCELLED = 5;

export class ApiError extends Error {
  status: number;
  /** The parsed `error` object from the response body, when there was one.
   *  Errors are shaped `{ error: { code, message, ...extra } }` and some carry
   *  fields the UI must act on rather than merely display — #973's tag-rename
   *  conflict names the colliding tag so the client can offer to merge into it.
   *  Dropping the body left callers with nothing but the message string. */
  detail?: Record<string, unknown>;
  constructor(status: number, message: string, detail?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.detail = detail;
    this.name = 'ApiError';
  }
}

/** Read an error response into `{ message, detail }`. Single source of truth so
 *  every verb surfaces structured error fields identically. */
async function readApiError(res: Response): Promise<{ message: string; detail?: Record<string, unknown> }> {
  try {
    const d = await res.json() as { error?: string | Record<string, unknown>; message?: unknown };
    // Older routes send a code in `error` and the sentence beside it.
    if (typeof d.error === 'string') return { message: typeof d.message === 'string' && d.message ? d.message : d.error };
    if (d.error && typeof d.error === 'object') {
      const message = typeof d.error.message === 'string' ? d.error.message : res.statusText;
      return { message, detail: d.error };
    }
  } catch { /* non-JSON body — fall through to statusText */ }
  return { message: res.statusText };
}

/** Stable signal that a protected request has already started the canonical
 * top-level authentication transition. Callers must not inspect its body. */
export class AuthTransitionError extends Error {
  constructor() {
    super('Authentication transition in progress');
    this.name = 'AuthTransitionError';
  }
}

let _logoutNavigationStarted = false;

/** Leave the authenticated SPA through the app-owned, prefix-aware route.
 * Never derive this destination from a failed response (open-redirect guard). */
export function navigateToLogout(): void {
  if (_logoutNavigationStarted || typeof window === 'undefined') return;
  _logoutNavigationStarted = true;
  window.location.assign(apiUrl('/logout'));
}

export interface ApiRequestOptions {
  auth?: 'protected' | 'public';
  signal?: AbortSignal;
}

function isProtected(options?: ApiRequestOptions): boolean {
  return options?.auth !== 'public';
}

let _sessionProbeInFlight: Promise<boolean> | null = null;

/** Whether this browser has held a real (non-anonymous) session since the app
 * booted. Only a session that once existed can be lost, and the remedy for a
 * lost one (navigating to /logout) is destructive — so it must never be spent
 * on a visitor who simply never signed in. */
let _heldAuthenticatedSession = false;

/** Record who the server says we are, from any /auth/me read.
 *
 * #1074: with anonymous browsing on, a guest is a legitimate steady state, not
 * a failure. The reader asks for a bookmark and reader settings, both of which
 * answer 401 for a guest by design — and the probe below then found `anonymous`
 * on /me and reported the session gone, so opening any book navigated the guest
 * straight to /logout. Knowing whether we ever held a session is what separates
 * "signed out underneath us" from "was never signed in". */
export function noteSessionIdentity(isAnonymous: boolean): void {
  if (!isAnonymous) _heldAuthenticatedSession = true;
}

/** Ask the one endpoint that can answer "is this browser still signed in?"
 * authoritatively, and treat anything less than a positive answer as "still
 * signed in".
 *
 * Every other signal we have is circumstantial: a 401 can come from a route's
 * own permission check, and a redirect-to-HTML can come from an intermediary
 * having a bad minute. Acting on circumstantial evidence is expensive here,
 * because the remedy (navigating to /logout) DESTROYS the session server-side —
 * cps/logout.py::cleanup_local_logout deletes the User_Sessions row and clears
 * the remember-me cookie. A false positive therefore does not merely show a
 * login screen, it signs the user out for real and no retry can recover it.
 *
 * Single-flight: a server that just dropped one request is usually dropping the
 * several others the page had in flight, and answering each of them with its own
 * probe would aim a burst at the exact server that is already struggling. Only
 * the in-flight promise is shared, never a settled result — the session's state
 * is not ours to cache. */
function sessionIsGone(): Promise<boolean> {
  if (!_sessionProbeInFlight) {
    _sessionProbeInFlight = probeSession().finally(() => {
      _sessionProbeInFlight = null;
    });
  }
  return _sessionProbeInFlight;
}

/** `redirect: 'manual'` is load-bearing. An expired external-auth session (#824,
 * Authelia) answers with a cross-origin redirect to the IdP; following it would
 * trip CORS and reject this probe with a TypeError, which is indistinguishable
 * from "the server is unreachable". Not following it turns that same case into
 * an inspectable opaqueredirect, so #824 stays detected while a genuine
 * transport fault stays a transport fault. */
/** Long enough that a merely slow server still gets to answer, short enough that
 * a hung one doesn't hold the caller's promise open. A degraded server is the
 * condition this code runs in, so an unbounded probe would leave the request that
 * triggered it never settling — the UI would spin instead of reporting an error,
 * which is a worse version of the symptom being fixed. */
const SESSION_PROBE_TIMEOUT_MS = 5000;

/** #2844: marks a fetch as the new UI's own. Behind a reverse proxy with its own
 * Basic login the browser replays the proxy's credentials on every request; the
 * server reads /api/v1 as a native client's app password only when this header
 * is absent, so the proxy's login never signs a visitor in, out, or into a 401.
 * Mirrored by WEB_CLIENT_HEADER in cps/api/__init__.py. */
export const WEB_CLIENT_HEADERS = { 'X-CWNG-Client': 'web' } as const;

function asWebClient(init: RequestInit): RequestInit {
  const headers = new Headers(init.headers);
  for (const [name, value] of Object.entries(WEB_CLIENT_HEADERS)) headers.set(name, value);
  return { ...init, headers };
}

async function probeSession(): Promise<boolean> {
  let probe: Response;
  // AbortController rather than AbortSignal.timeout(): this ships to whatever
  // browser the reader already has, and Safari only grew the latter in 16.
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), SESSION_PROBE_TIMEOUT_MS);
  try {
    probe = await fetch(apiUrl('/api/v1/auth/me'), asWebClient({
      credentials: 'include',
      redirect: 'manual',
      signal: abort.signal,
    }));
  } catch {
    // The probe could not reach the server, or ran out of time. That is evidence
    // about the network, not about the session — fail safe and keep the session.
    return false;
  } finally {
    // Must clear on the success path too: the signal stays live until it fires,
    // and aborting after the headers arrive would tear down the body read below.
    clearTimeout(timer);
  }
  // An intermediary is intercepting authenticated requests, or the app says
  // outright that nobody is signed in.
  if (probe.type === 'opaqueredirect' || probe.status === 401) return true;
  // Any other status is an intermediary talking, not this endpoint — its own
  // contract is 200 or 401. A proxy answering 403 or 5xx for a moment is exactly
  // the ambiguous evidence this function exists to stop acting on, so it is not
  // treated as proof. The user is not stranded by that: a reload re-runs the
  // public useMe(), which renders the login tree when the session really is gone.
  if (!probe.ok) return false;
  try {
    // With anonymous browsing on, a lost session doesn't 401 — /me answers for
    // the Guest row instead (#1023), so `role.anonymous` is the discriminator.
    const me = await probe.json() as { role?: { anonymous?: boolean } };
    if (!me.role?.anonymous) {
      _heldAuthenticatedSession = true;
      return false;
    }
    // Anonymous now. That is a LOSS only if there was a session to lose (#1074):
    // a guest who never signed in is in their normal state, and logging them out
    // would bounce them off the page they just opened. A session that really did
    // expire is still caught, because its bootstrap /me was authenticated.
    return _heldAuthenticatedSession;
  } catch {
    return false;
  }
}

async function classifiedFetch(
  path: string,
  init: RequestInit,
  options?: ApiRequestOptions,
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(apiUrl(path), asWebClient(init));
  } catch (error) {
    // A rejected fetch is a TRANSPORT failure — connection reset, read timeout,
    // DNS, offline, or a CORS-blocked redirect. None of those are proof that the
    // session ended, so confirm before spending the destructive remedy. This is
    // #1067: on a NAS that occasionally drops a request, treating every dropped
    // request as an expired session signed people out mid-browse, and because
    // /logout deletes the session server-side, "remember me" could not bring
    // them back.
    if (isProtected(options) && error instanceof TypeError && await sessionIsGone()) {
      navigateToLogout();
      throw new AuthTransitionError();
    }
    throw error;
  }

  if (path === '/api/v1/auth/me') noteConnection(response);

  // Do not inspect Location or response.url. The only navigation target is the
  // app-owned /logout route above, regardless of what an intermediary returned.
  const redirectedToHtml = response.redirected
    && (response.headers.get('content-type') || '').includes('text/html');
  if (isProtected(options)
      && (response.type === 'opaqueredirect'
        || response.status === 302
        || response.status === 401
        || redirectedToHtml)
      && await sessionIsGone()) {
    navigateToLogout();
    throw new AuthTransitionError();
  }
  return response;
}

let _csrfCache: string | null = null;

export async function getCsrf(options?: ApiRequestOptions): Promise<string> {
  if (_csrfCache) return _csrfCache;
  const res = await classifiedFetch('/api/v1/auth/csrf', { credentials: 'include' }, options);
  if (!res.ok) throw new ApiError(res.status, 'Failed to fetch CSRF token');
  const data = await res.json() as { csrf_token: string };
  _csrfCache = data.csrf_token;
  return _csrfCache;
}

function clearCsrf() {
  _csrfCache = null;
}

export async function apiGet<T>(path: string, options?: ApiRequestOptions): Promise<T> {
  const res = await classifiedFetch(path, { credentials: 'include', signal: options?.signal }, options);
  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }
  return res.json() as Promise<T>;
}

export async function apiPost<T>(
  path: string,
  body?: unknown,
  requestOptions?: Pick<RequestInit, 'keepalive'> & ApiRequestOptions,
): Promise<T> {
  const doPost = async (csrf: string): Promise<Response> => {
    const { auth: _auth, ...fetchOptions } = requestOptions ?? {};
    return classifiedFetch(path, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrf,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      ...fetchOptions,
    }, requestOptions);
  };

  let csrf = await getCsrf(requestOptions);
  let res = await doPost(csrf);

  // A stale/invalid CSRF token is rejected app-side as an HTML 400 (the global
  // error page), NOT as one of our JSON {error:{…}} envelopes. Only that case
  // warrants refreshing the token and replaying the request once. A JSON 400 is
  // one of our own validation errors (wrong password, bad email, …) and must
  // surface to the caller — replaying it would silently double-submit the
  // request (doubled backend work + audit entries). Discriminate on content-type.
  const isJson400 = (res.status === 400)
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(requestOptions);
    res = await doPost(csrf);
  }

  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }

  if (res.status === 204) return undefined as unknown as T;
  const text = await res.text();
  if (!text) return undefined as unknown as T;
  return JSON.parse(text) as T;
}

/** PUT with the same JSON, CSRF, mount-prefix and stale-token behaviour as
 * apiPost. My Library add is deliberately idempotent and therefore uses PUT. */
export async function apiPut<T>(path: string, body?: unknown, options?: ApiRequestOptions): Promise<T> {
  const doPut = async (csrf: string): Promise<Response> =>
    classifiedFetch(path, {
      method: 'PUT', credentials: 'include',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }, options);

  let csrf = await getCsrf(options);
  let res = await doPut(csrf);
  const isJson400 = res.status === 400
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(options);
    res = await doPut(csrf);
  }
  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }
  if (res.status === 204) return undefined as unknown as T;
  const text = await res.text();
  return text ? JSON.parse(text) as T : undefined as T;
}

/** DELETE with the same CSRF/base-path handling as apiPost (#782 — the reader
 *  needs to remove a highlight). DELETE responses are frequently empty or 204,
 *  so this tolerates a missing body rather than throwing on res.json(). */
export async function apiDelete<T>(path: string, options?: ApiRequestOptions): Promise<T> {
  const doDelete = async (csrf: string): Promise<Response> =>
    classifiedFetch(path, {
      method: 'DELETE',
      credentials: 'include',
      headers: { 'X-CSRFToken': csrf },
    }, options);

  let csrf = await getCsrf(options);
  let res = await doDelete(csrf);

  // Same stale-CSRF replay as apiPost — a non-JSON 400 is the global HTML error
  // page triggered by a bad token; a JSON 400 is one of our own validation errors.
  const isJson400 = res.status === 400
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(options);
    res = await doDelete(csrf);
  }

  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }

  // 204 No Content, or any empty body → resolve undefined. A JSON body is parsed.
  if (res.status === 204) return undefined as unknown as T;
  const text = await res.text();
  if (!text) return undefined as unknown as T;
  try {
    return JSON.parse(text) as T;
  } catch { /* not JSON (e.g. an empty/whitespace body) — tolerate it */ }
  return undefined as unknown as T;
}

/** PATCH with the same CSRF/base-path handling as apiPost (#782 — the reader
 *  recolors an existing highlight). Mirrors apiPost's JSON body + replay. */
export async function apiPatch<T>(path: string, body?: unknown, options?: ApiRequestOptions): Promise<T> {
  const doPatch = async (csrf: string): Promise<Response> =>
    classifiedFetch(path, {
      method: 'PATCH',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrf,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }, options);

  let csrf = await getCsrf(options);
  let res = await doPatch(csrf);

  const isJson400 = res.status === 400
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(options);
    res = await doPatch(csrf);
  }

  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }

  if (res.status === 204) return undefined as unknown as T;
  return res.json() as Promise<T>;
}

/** Form-encoded POST (application/x-www-form-urlencoded). Used to consume the
 *  legacy form endpoints (e.g. /metadata/search) directly, reusing their logic
 *  rather than duplicating it under /api/v1. Same CSRF-retry as apiPost. */
export async function apiPostForm<T>(path: string, fields: Record<string, string>, options?: ApiRequestOptions): Promise<T> {
  const doPost = async (csrf: string): Promise<Response> =>
    classifiedFetch(path, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-CSRFToken': csrf },
      body: new URLSearchParams(fields).toString(),
    }, options);

  let csrf = await getCsrf(options);
  let res = await doPost(csrf);
  const isJson400 = res.status === 400
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(options);
    res = await doPost(csrf);
  }
  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }
  return res.json() as Promise<T>;
}

export interface MetaResult {
  title: string;
  authors: string[];
  cover: string;
  description?: string;
  series?: string | null;
  series_index?: number | null;
  publisher?: string | null;
  publishedDate?: string | null;
  rating?: number | null;
  tags?: string[];
  /** Those of `tags` the library already has, in the library's spelling. */
  library_tags?: string[];
  /** Only sent when the server has a column to save it in. */
  page_count?: number | null;
  identifiers?: Record<string, string | number>;
  format?: string | null;
  source?: { id?: string; description?: string };
}

export interface MetaSearchResponse {
  results: MetaResult[];
  providers: import('./coverPicker').ProviderStatus[];
  /** What the server logged during this search; only sent to an admin. */
  log?: SearchLogData;
}

export interface SearchLogData {
  id: string;
  lines: string[];
}

export interface MetadataProvider {
  name: string;
  active: boolean;
  initial: boolean;
  id: string;
  globally_enabled: boolean;
}

/** Read the per-user metadata-provider settings shared with the classic UI. */
export function getMetadataProviders(): Promise<MetadataProvider[]> {
  return apiGet<MetadataProvider[]>('/metadata/provider');
}

/** Persist one provider toggle to current_user.view_settings["metadata"]. */
export function setMetadataProviderActive(id: string, value: boolean): Promise<void> {
  return apiPost<void>(`/metadata/provider/${encodeURIComponent(id)}`, { id, value });
}

/** A file the server generates on POST (e.g. the ready-made KOReader plugin).
 *  Same CSRF, mount-prefix and stale-token handling as apiPost; resolves to the
 *  bytes and the filename the server named in Content-Disposition. */
export async function apiPostDownload(
  path: string,
  body?: unknown,
  options?: ApiRequestOptions,
): Promise<{ blob: Blob; filename: string | null }> {
  const doPost = async (csrf: string): Promise<Response> =>
    classifiedFetch(path, {
      method: 'POST',
      credentials: 'include',
      signal: options?.signal,
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }, options);

  let csrf = await getCsrf(options);
  let res = await doPost(csrf);
  const isJson400 = res.status === 400
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(options);
    res = await doPost(csrf);
  }
  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }
  const disposition = res.headers.get('content-disposition') || '';
  const named = /filename="([^"]+)"/i.exec(disposition);
  return { blob: await res.blob(), filename: named ? named[1] : null };
}

/** Multipart upload. Mirrors apiPost's CSRF handling, but lets the
 *  browser set the multipart Content-Type + boundary (so we must NOT set it). */
export async function apiUpload<T>(path: string, formData: FormData, options?: ApiRequestOptions, method: 'POST' | 'PUT' = 'POST'): Promise<T> {
  const doPost = async (csrf: string): Promise<Response> =>
    classifiedFetch(path, {
      method,
      credentials: 'include',
      headers: { 'X-CSRFToken': csrf },
      body: formData,
    }, options);

  let csrf = await getCsrf(options);
  let res = await doPost(csrf);

  const isJson400 = res.status === 400
    && (res.headers.get('content-type') || '').includes('application/json');
  if (res.status === 400 && !isJson400) {
    clearCsrf();
    csrf = await getCsrf(options);
    res = await doPost(csrf);
  }

  if (!res.ok) {
    const parsed = await readApiError(res);
    throw new ApiError(res.status, parsed.message, parsed.detail);
  }
  return res.json() as Promise<T>;
}
