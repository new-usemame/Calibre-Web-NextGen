import { useEffect, useRef, useState } from 'react';
import type { CSSProperties } from 'react';
import { chapterAt } from '../lib/reader/chapterStarts';
import type { ChapterStart } from '../lib/reader/chapterStarts';
import { useT } from '../lib/i18n';
import styles from './ReaderSlider.module.css';

/** Drag through the whole book. The page follows when the handle is let go; until then the chapter is named. */
export function ReaderSlider({ progress, shown, chapters, onJump }: {
  progress: number;
  shown: boolean;
  chapters: () => Promise<ChapterStart[]>;
  onJump: (at: number) => void;
}) {
  const t = useT();
  const inputRef = useRef<HTMLInputElement>(null);
  const jumpRef = useRef(onJump);
  jumpRef.current = onJump;
  const [at, setAt] = useState<number | null>(null);
  const [starts, setStarts] = useState<ChapterStart[]>([]);

  // React's onChange fires all along the drag. The browser's own change event comes once, at its end, and after each key.
  useEffect(() => {
    const input = inputRef.current!;
    const letGo = () => { jumpRef.current(Number(input.value) / 100); setAt(null); };
    input.addEventListener('change', letGo);
    return () => input.removeEventListener('change', letGo);
  }, []);

  const value = at ?? progress;
  const chapter = at === null ? '' : chapterAt(starts, at / 100);
  const percent = `${Math.round(value)}%`;
  return (
    <div data-dragging={at !== null || undefined} className={`${styles.slider} ${shown ? styles.shown : ''}`}>
      {at !== null && (
        <div className={styles.target} aria-hidden="true">
          {chapter}
          <small>{percent}</small>
        </div>
      )}
      <input ref={inputRef} type="range" min={0} max={100} step={0.1} value={value}
        style={{ '--at': `${value}%` } as CSSProperties}
        aria-label={t('Moving through the book')} aria-valuetext={chapter ? `${chapter}, ${percent}` : percent}
        onPointerDown={() => { void chapters().then(setStarts); }}
        onFocus={() => { void chapters().then(setStarts); }}
        onChange={(event) => setAt(Number(event.target.value))}
        onPointerCancel={() => setAt(null)} />
    </div>
  );
}
