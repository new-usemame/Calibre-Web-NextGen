import type { TFunction } from './i18n';
import type { BulkFailureDetail } from './bulkResults';

/** Exact backend policy signal from user_library.remove_book. Match both code
 * and message so a future policy sharing the code is never mislabelled. */
export const LAST_BOOK_REMOVAL_SERVER_MESSAGE =
  'The last book cannot be removed unless this user can browse the global library.';

export function bulkRemovalFailureReason(
  detail: BulkFailureDetail,
  t: TFunction,
): string {
  if (detail.code === 'library_membership_rejected'
      && detail.message === LAST_BOOK_REMOVAL_SERVER_MESSAGE) {
    return t('The last book cannot be removed unless you can browse the global library.');
  }
  // Unknown server policies must stay visible and verbatim: translating or
  // paraphrasing an unrecognised reason would invent meaning.
  return detail.message;
}

/** The same policies, in words for an administrator changing someone else's library. */
export function managedLibraryFailureReason(detail: BulkFailureDetail, t: TFunction): string {
  if (detail.code === 'library_membership_rejected') {
    if (detail.message === LAST_BOOK_REMOVAL_SERVER_MESSAGE) {
      return t('The last book cannot be removed unless this user can browse the global library.');
    }
    if (detail.message === 'Book not found in the visible global library.') {
      return t("This user's restrictions hide this book, or they hid or archived it themselves.");
    }
  }
  return detail.message;
}

export function managedLibrarySummary(
  t: TFunction, operation: 'add' | 'remove', name: string, succeeded: number, failed: number,
): string {
  if (operation === 'add') {
    return failed
      ? t("{succeeded} book(s) added to {name}'s library; {failed} failed.", { succeeded, name, failed })
      : t("{n} book(s) added to {name}'s library.", { n: succeeded, name });
  }
  return failed
    ? t("{succeeded} book(s) removed from {name}'s library; {failed} failed.", { succeeded, name, failed })
    : t("{n} book(s) removed from {name}'s library.", { n: succeeded, name });
}
