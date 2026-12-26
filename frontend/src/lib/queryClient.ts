import { MutationCache, QueryCache, QueryClient } from '@tanstack/react-query';

/** Retry what might succeed on a second try: a dropped connection or a server
 *  fault. "Not found" and "not allowed" are already the answer, and asking
 *  three more times only keeps a spinner up for seven seconds. A timeout (408)
 *  and a rate limit (429) are the two 4xx answers that can change. */
export function shouldRetryQuery(failureCount: number, error: unknown): boolean {
  const status = (error as { status?: unknown } | null)?.status;
  if (typeof status === 'number' && status >= 400 && status < 500
    && status !== 408 && status !== 429) return false;
  return failureCount < 3;
}

export function createQueryClient(handlers: { onError: (err: unknown) => void }): QueryClient {
  return new QueryClient({
    queryCache: new QueryCache({ onError: handlers.onError }),
    mutationCache: new MutationCache({ onError: handlers.onError }),
    defaultOptions: {
      queries: {
        refetchOnWindowFocus: false,
        // Asking also without a connection: a kept book answers from this device,
        // and anything else fails with a message instead of spinning on.
        networkMode: 'always',
        refetchOnReconnect: true,
        retry: shouldRetryQuery,
      },
    },
  });
}
