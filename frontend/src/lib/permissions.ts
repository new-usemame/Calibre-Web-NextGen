/*
 * Shared permission predicates.
 *
 * A permission that is only ever spelled out at each call site drifts: #1288
 * shipped with three upload controls (Library toolbar, account menu, Add a
 * format) that each had to agree on the same two-part rule, and the server-side
 * half of that rule was missing entirely. One predicate, one place to fix.
 */
import type { Book, Me, Shelf } from './api';

/** Menus and donation prompts share the account's instance support policy. */
export function showsProjectSupport(me: Me | undefined | null): boolean {
  // Wait for policy. Older servers omit support and retain the existing
  // destinations once the account is available.
  return !!me && (!!me.role.admin || me.support?.show_project_links !== false);
}

/**
 * May this user download the sanitised support pack?
 *
 * The pack is built by the classic `/admin/debug/support-pack` endpoint, which
 * is admin-only on the server (`cps/admin.py`). This only decides whether the
 * Help menu offers the link, so a non-admin never sees a dead end.
 */
export function canDownloadSupportPack(me: Me | undefined | null): boolean {
  return !!me?.role.admin;
}

/** Classic endpoint that builds the sanitised support pack (same-origin download). */
export const SUPPORT_PACK_URL = '/admin/debug/support-pack';

/**
 * May this user add book files right now?
 *
 * Two-part gate, mirroring how classic gates its navbar upload button
 * (`cps/templates/layout.html`: `current_user.role_upload() and g.allow_upload`):
 * the per-user role AND the admin's instance-wide "Enable Uploads" switch.
 *
 * `features.uploading` is absent on servers older than the fix, and absent
 * means ON — it matches the column default (`config_uploading` defaults to 1),
 * so an older server keeps working instead of hiding upload everywhere. That is
 * the opposite of the opt-in flags in `ServerFeatures`, which default off.
 *
 * UI-gating only. Enforcement is server-side on each endpoint
 * (`cps/api/upload.py`, `cps/editbooks.py::upload_required`).
 */
export function canUploadBooks(me: Me | undefined | null): boolean {
  return !!me?.role?.upload && me?.features?.uploading !== false;
}

export function canUseKindleUsb(me: Me | null | undefined): boolean {
  return !!me?.id && !me.role?.anonymous && !!me.role?.download && me.features?.kindle_usb === true;
}

/** May this user open book content in a browser reader? Mirrors viewer_required. */
export function canReadBooks(me: Me | undefined | null): boolean {
  return !!me?.role?.viewer;
}

/** May this user receive book files as downloads? Mirrors download_required. */
export function canDownloadBooks(me: Me | undefined | null): boolean {
  return !!me?.role?.download;
}

/**
 * The files a book card offers to download (#757, #1412).
 *
 * Same answer as the card menu's "Send to": the download role, a signed-in
 * reader and a book in that reader's library or on a shared shelf. The download route checks the
 * role and the book's visibility again; this only keeps a card from offering
 * a link that would fail.
 */
export function cardDownloads(
  me: Me | undefined | null,
  book: Pick<Book, 'id' | 'formats' | 'in_my_library' | 'accessible_via_public_shelf'>,
): { format: string; href: string }[] {
  if (!canDownloadBooks(me) || me?.role?.anonymous) return [];
  if (book.in_my_library === false && !book.accessible_via_public_shelf) return [];
  return book.formats.map(format => ({ format, href: '/download/' + book.id + '/' + format.toLowerCase() }));
}

/**
 * May this user permanently delete a whole book or one of its formats?
 *
 * Classic's detail control checks both roles directly. Its format and bulk
 * controls sit behind edit-only routes and then call the delete-role core, so
 * their effective policy is the same conjunction.
 */
export function canDeleteBooks(me: Me | undefined | null): boolean {
  return !!me?.role?.delete_books && !!me?.role?.edit;
}

/**
 * May this user open the cover editor for a book?
 *
 * Editors change the library cover of any book they can see
 * (`cps/cover_picker.py::_load_book`). Everyone else edits a private cover,
 * which the server keeps for a book in their library or, with Global Library
 * access, any book they may browse (`cps/api/actions.py::_personal_cover_book`).
 * A book reached only through a public shelf is neither, so the editor could
 * only fail there. Guests have no private cover.
 */
export function canEditBookCover(me: Me | undefined | null, inLibrary: boolean): boolean {
  if (!me || me.role?.anonymous) return false;
  return inLibrary || !!(me.role?.edit || me.role?.admin || me.role?.browse_global);
}

/**
 * May this user add books to this shelf, or take them off it?
 *
 * Mirrors cps/shelf.py::check_shelf_edit_permissions: signed-in owners retain
 * control of private and public shelves. The "Edit public shelves" role grants
 * changes to another reader's public shelf. Guests cannot edit shelves.
 */
export function canEditShelf(
  me: Me | undefined | null,
  shelf: Pick<Shelf, 'is_public' | 'is_owner'>,
): boolean {
  if (!me || me.role?.anonymous) return false;
  return shelf.is_owner || (shelf.is_public && !!me.role?.edit_shelfs);
}
