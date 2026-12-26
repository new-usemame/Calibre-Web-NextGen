import { useSyncExternalStore } from 'react';

/* Whether the library can be reached. Only a device with kept books can tell the
 * difference (keptBooks.ts): anywhere else the app doesn't open without it. */
const listeners = new Set<() => void>();
let offline = false;

function set(now: boolean) {
  if (now === offline) return;
  offline = now;
  listeners.forEach((listener) => listener());
}
/** Called with every answer about who is signed in. */
export const noteConnection = (answer: Response) => set(answer.headers.has('X-Kept-On-Device'));
/** A place in a kept book could not be sent. */
export const noteUnreachable = () => set(true);

/** The app runs from this device, because the library can't be reached. */
export const useOffline = () => useSyncExternalStore(
  (listener) => { listeners.add(listener); return () => { listeners.delete(listener); }; }, () => offline);
