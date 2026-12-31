import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiGet, apiPut } from './api';
import { browserTimeZone } from './dateFormat';

export interface YearBook {
  id: number;
  title: string;
  authors: string[];
  cover_url: string | null;
  large_cover_url: string | null;
  /** The reader's own calendar day, YYYY-MM-DD. */
  finished_on: string;
}

export interface YearInBooks {
  year: number;
  years: number[];
  books: YearBook[];
  highlights: number;
  kobo_minutes: number;
  crosspoint_minutes?: number;
}


export function useReadingYear(year: number, enabled = true) {
  return useQuery<YearInBooks>({
    queryKey: ['reading-year', year],
    queryFn: () => apiGet(`/api/v1/reading-year?year=${year}&tz=${encodeURIComponent(browserTimeZone())}`),
    enabled,
    placeholderData: (before) => before,
  });
}

/** `date` null: the reader doesn't know when, so the books belong to no year. */
export function useSetFinishedOn() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ids, date }: { ids: number[]; date: string | null }) =>
      apiPut('/api/v1/reading-year/finished-on', { ids, date, tz: browserTimeZone() }),
    onSuccess: () => {
      for (const queryKey of [['reading-year'], ['books']]) void qc.invalidateQueries({ queryKey });
    },
  });
}

/** The year people look back on now: from mid-December, and through January the one before. */
export function yearToLookBackOn(today = new Date()): number | null {
  if (today.getMonth() === 0) return today.getFullYear() - 1;
  return today.getMonth() === 11 && today.getDate() >= 15 ? today.getFullYear() : null;
}
