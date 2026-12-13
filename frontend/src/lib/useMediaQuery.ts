/* Generic matchMedia hook. The sidebar's semantic useIsDrawerMode wrapper owns
 * its cross-stylesheet query; components whose responsive breakpoint belongs
 * to one stylesheet use this hook directly with their local query. */
import { useEffect, useState } from 'react';

export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(
    () => typeof window !== 'undefined' && window.matchMedia(query).matches,
  );

  useEffect(() => {
    const mql = window.matchMedia(query);
    const onChange = () => setMatches(mql.matches);
    onChange();
    mql.addEventListener('change', onChange);
    return () => mql.removeEventListener('change', onChange);
  }, [query]);

  return matches;
}

/** Whether a finger can reach the page, also beside a mouse. A control that
 *  appears on hover must not exist then: one tap would reveal and press it. */
export function useTouchInput(): boolean {
  return useMediaQuery('(hover: none), (pointer: coarse), (any-pointer: coarse)');
}
