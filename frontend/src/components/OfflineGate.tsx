import { useEffect, useRef, type ReactNode } from 'react';
import { useLocation } from 'wouter';
import { useQueryClient } from '@tanstack/react-query';
import type { Me } from '../lib/api';
import { useOffline } from '../lib/connection';
import { refreshKeptBooks } from '../lib/keptBooks';
import { KeptBooks } from '../pages/KeptBooks';
import page from '../pages/KeptBooks.module.css';

/** Without a connection the only page there is shows the books on this device.
 *  The one that was open when the connection went stays, with what was typed into it. */
export function OfflineGate({ children }: { children: ReactNode }) {
  const [location] = useLocation();
  const offline = useOffline();
  const open = useRef<string | null>(offline ? null : location);
  if (!offline) open.current = location;
  return offline && open.current !== location
    ? <main id="main" tabIndex={-1} className={page.alone}><KeptBooks /></main> : children;
}

/** Sends the places read without a connection and brings the kept books up to
 *  date, and notices when the library can be reached again. */
export function useKeptBooksUpkeep(me: Me | null | undefined) {
  const qc = useQueryClient();
  const offline = useOffline();
  const id = me?.id;
  const meRef = useRef(me);
  meRef.current = me;
  useEffect(() => {
    if (!id) return;
    if (offline) {
      const look = () => { void qc.refetchQueries({ queryKey: ['me'] }); };
      const timer = window.setInterval(look, 20_000);
      window.addEventListener('online', look);
      return () => { window.clearInterval(timer); window.removeEventListener('online', look); };
    }
    // After the page is up: nothing on screen waits for this.
    const timer = window.setTimeout(() => {
      if (meRef.current) refreshKeptBooks(meRef.current).catch(() => { /* next time */ });
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [id, offline, qc]);
  // What failed or came from this device meanwhile is asked for again.
  const was = useRef(offline);
  useEffect(() => {
    if (was.current && !offline) void qc.invalidateQueries({ predicate: (query) => query.queryKey[0] !== 'me' });
    was.current = offline;
  }, [offline, qc]);
}
