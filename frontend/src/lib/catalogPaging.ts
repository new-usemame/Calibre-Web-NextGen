import { useCallback } from 'react';
import { useLocation, useSearch } from 'wouter';
import { usePersistentChoice } from './usePersistentChoice';

/** How book grids go on past the first screen: more books as you scroll, or
 *  numbered pages of "Books per page" books (#1625). One choice for the Library
 *  and the shelves. */
export const CATALOG_PAGING = ['scroll', 'pages'] as const;
export type CatalogPaging = (typeof CATALOG_PAGING)[number];

export function useCatalogPaging() {
  return usePersistentChoice<CatalogPaging>('cwng:catalog-paging-v1', CATALOG_PAGING, 'scroll');
}

export function pageFromSearch(search: string): number {
  const value = Number(new URLSearchParams(search).get('page'));
  return Number.isSafeInteger(value) && value > 1 ? value : 1;
}

export function pageCount(total: number, perPage: number): number {
  return Math.max(1, Math.ceil(total / Math.max(1, perPage)));
}

/** The page lives in the address, so Back, a reload and a bookmark all return
 *  to it. Page 1 is the plain address. */
export function useUrlPage() {
  const search = useSearch();
  const [location, navigate] = useLocation();
  const setPage = useCallback((page: number, options?: { replace?: boolean }) => {
    // The live address: an effect may run after a filter already changed it.
    const params = new URLSearchParams(window.location.search);
    if (pageFromSearch(params.toString()) === page) return;
    if (page > 1) params.set('page', String(page)); else params.delete('page');
    const query = params.toString();
    navigate(query ? `${location}?${query}` : location, options);
  }, [location, navigate]);
  return [pageFromSearch(search), setPage] as const;
}
