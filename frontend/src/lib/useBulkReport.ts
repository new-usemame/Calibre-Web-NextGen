import { useAnnouncer } from './a11y/announcer';
import {
  joinBulkSentences,
  presentBulkFailures,
  type BulkActionResult,
  type BulkFailureReasonFor,
} from './bulkResults';
import { useT } from './i18n';

/** Announce a bulk action's result. Failed books are named, with the reason,
 *  and handed to `onRetryable` so that they can stay selected. */
export function useBulkReport(
  books: readonly { id: number; title: string }[],
  onRetryable: (failedIds: number[]) => void,
) {
  const t = useT();
  const announce = useAnnouncer();
  return (
    result: BulkActionResult,
    message: string,
    options: { assertive?: boolean; failureReasonFor?: BulkFailureReasonFor } = {},
  ) => {
    if (result.failedIds.length) {
      const presentation = presentBulkFailures(
        result.failureDetails,
        options.failureReasonFor,
      );
      if (presentation.sharedReason) {
        message = joinBulkSentences(message, presentation.sharedReason);
      }
      const shownFailures = presentation.items.slice(0, 20);
      const titles = new Map(books.map((book) => [book.id, book.title]));
      const failures = shownFailures
        .map((failure) => {
          const title = titles.get(failure.id);
          if (title) return failure.reason ? `${title}: ${failure.reason}` : title;
          return failure.reason
            ? t('Book {id}: {message}', { id: failure.id, message: failure.reason })
            : t('Book {id}', { id: failure.id });
        })
        .join('; ');
      const omittedFailures = presentation.items.length - shownFailures.length;
      const failureList = omittedFailures > 0
        ? `${failures}; ${t('and {count} more', { count: omittedFailures })}`
        : failures;
      message = joinBulkSentences(message, t(
        'Failed: {failures}. The failed books remain selected; choose the action again to retry.',
        { failures: failureList },
      ));
      onRetryable(result.failedIds);
    }
    announce(message, { assertive: options.assertive || result.failedIds.length > 0, show: true });
  };
}
