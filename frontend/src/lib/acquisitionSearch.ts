import type { AcquisitionCatalog, AcquisitionConnection } from './acquisition';
export const SEARCH_BATCH_SIZE = 4;
export type CatalogSearchResult = {
  connection: AcquisitionConnection;
  state: 'ready' | 'browse-only' | 'failed';
  catalog?: AcquisitionCatalog;
  /** The source was still working on the search when the server stopped waiting. */
  tooSlow?: true;
};
export type CatalogReader = (connection: string, options?: {
  selection?: string; query?: string; signal?: AbortSignal;
}) => Promise<AcquisitionCatalog>;
export function isTooSlow(error: unknown): boolean {
  return (error as { detail?: { code?: unknown } } | null)?.detail?.code === 'transfer_timeout';
}

/** What to look for when someone wants this book. Many OPDS catalogs, ours too, look
 *  for the whole phrase in the title, so an author's name in it finds nothing. */
export function bookQuery(source: AcquisitionConnection, book: { title: string; author: string }): string {
  return source.adapter === 'opds' ? book.title : `${book.title} ${book.author}`;
}

export async function searchCatalogBatch(
  connections: AcquisitionConnection[], query: string | ((source: AcquisitionConnection) => string), read: CatalogReader,
  signal: AbortSignal, finished: (result: CatalogSearchResult) => void,
): Promise<void> {
  const term = typeof query === 'string' ? () => query : query;
  if (connections.some((c) => !term(c).trim() || term(c).length > 500) || connections.length > SEARCH_BATCH_SIZE
      || new Set(connections.map((c) => c.id)).size !== connections.length) {
    throw new Error('Invalid catalog search batch');
  }
  await Promise.all(connections.map(async (connection) => {
    if (signal.aborted) return;
    let result: CatalogSearchResult;
    try {
      const root = await read(connection.id, { signal });
      if (signal.aborted) return;
      const selection = root.searches[0]?.selection;
      result = selection
        ? { connection, state: 'ready', catalog: await read(connection.id, {
            selection, query: term(connection).trim(), signal,
          }) }
        : { connection, state: 'browse-only' };
    } catch (error) {
      // Dependency errors may contain credentials. No upstream exception text
      // enters component state, logs or an announcement; only our own code does.
      result = { connection, state: 'failed', ...(isTooSlow(error) && { tooSlow: true }) };
    }
    if (!signal.aborted) finished(result);
  }));
}
