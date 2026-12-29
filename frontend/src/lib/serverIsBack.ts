import { apiGet } from './api';

const pause = (ms: number) => new Promise((resolve) => { setTimeout(resolve, ms); });

/** Resolves once the server answers again after a restart; null after two minutes. */
export async function serverIsBack<T>(address: string): Promise<T | null> {
  const start = Date.now();
  let wasAway = false;
  while (Date.now() - start < 120_000) {
    await pause(2000);
    try {
      const answer = await apiGet<T>(address);
      // It answers for a moment longer before it goes down.
      if (wasAway || Date.now() - start > 12_000) return answer;
    } catch { wasAway = true; }
  }
  return null;
}
