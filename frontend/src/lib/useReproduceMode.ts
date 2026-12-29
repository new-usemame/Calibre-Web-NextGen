import { useQuery } from '@tanstack/react-query';
import { apiGet } from './api';

export interface ReproduceStatus { active: boolean; available: boolean; minutes: number; ends_at_utc: string | null }

export const REPRODUCE_ADDRESS = '/api/v1/admin/reproduce';
export const REPRODUCE_KEY = ['reproduce-mode'];

/** Reproduce mode (cps/logger.py), shared by the Tools row and the top bar.
 *  Checked every 10 s while on, so it clears soon after it ends by itself, and
 *  each minute while off, for one started in another tab or the classic UI. */
export function useReproduceMode(enabled = true) {
  return useQuery({
    queryKey: REPRODUCE_KEY, queryFn: () => apiGet<ReproduceStatus>(REPRODUCE_ADDRESS), staleTime: 0, enabled,
    refetchInterval: (query) => (query.state.data?.active ? 10_000 : 60_000),
  }).data;
}
