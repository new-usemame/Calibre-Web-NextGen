/// <reference lib="es2022.intl" />
import { useCallback, useEffect, useRef, type MutableRefObject, type PointerEvent } from 'react';
import { classifyGesture, tapZone, TAP_SLOP_PX, type PageSide, type TapZone } from '../lib/reader/touchGestures';
import { markPage, unmarkPage } from '../lib/reader/pageMark';
import styles from './Reader.module.css';

const LONG_PRESS_MS = 450;

interface BookContents {
  document: Document;
  window: Window;
  cfiFromRange(range: Range): string;
}

interface TouchRendition {
  getContents(): BookContents[];
  emit(event: 'selected', cfi: string, contents: BookContents, origin: 'touch-layer'): void;
}

export interface TouchSelection {
  contents: BookContents;
  range: Range;
}

interface Press {
  pointerId: number;
  x: number;
  y: number;
  started: number;
  timer: number | undefined;
  stayedWithinTapSlop: boolean;
  anchor?: TouchSelection;
}

function caretAtPoint(contents: BookContents, clientX: number, clientY: number): Range | null {
  const rect = contents.window.frameElement?.getBoundingClientRect();
  if (!rect) return null;
  // The frame's rect already moves with epub.js's pagination scroll.
  const x = clientX - rect.left;
  const y = clientY - rect.top;
  if (x < 0 || y < 0 || x >= rect.width || y >= rect.height) return null;
  const doc = contents.document;
  const position = doc.caretPositionFromPoint?.(x, y);
  if (position) {
    const caret = doc.createRange();
    caret.setStart(position.offsetNode, position.offset);
    return caret;
  }
  return doc.caretRangeFromPoint?.(x, y) ?? null;
}

function wordAtCaret(caret: Range, doc: Document): Range | null {
  if (caret.startContainer.nodeType !== Node.TEXT_NODE) return null;
  const node = caret.startContainer as Text;
  const offset = Math.min(caret.startOffset, node.length - 1);
  let start: number;
  let end: number;
  if (typeof Intl.Segmenter === 'function') {
    const langElement = node.parentElement?.closest('[lang], [xml\\:lang]');
    const language = langElement?.getAttribute('lang') || langElement?.getAttribute('xml:lang');
    let segmenter: Intl.Segmenter;
    try {
      segmenter = new Intl.Segmenter(language || undefined, { granularity: 'word' });
    } catch {
      segmenter = new Intl.Segmenter(undefined, { granularity: 'word' });
    }
    const segments = segmenter.segment(node.data);
    const segment = segments.containing(offset);
    const word = segment?.isWordLike ? segment : segments.containing(offset - 1);
    if (!word?.isWordLike) return null;
    start = word.index;
    end = start + word.segment.length;
  } else {
    const word = Array.from(node.data.matchAll(/[\p{L}\p{M}\p{N}]+/gu))
      .find((match) => match.index <= offset && offset <= match.index + match[0].length);
    if (!word) return null;
    start = word.index;
    end = start + word[0].length;
  }
  const range = doc.createRange();
  range.setStart(node, start);
  range.setEnd(node, end);
  return range;
}

export function ReaderTouchLayer({
  renditionRef, selectionRef, scrolls = false, onTap, onTurn,
}: {
  renditionRef: MutableRefObject<TouchRendition | null>;
  selectionRef: MutableRefObject<TouchSelection | null>;
  /** The layer rides in the scrolling box, and a finger that moves scrolls the page. */
  scrolls?: boolean;
  onTap: (zone: TapZone, x: number, y: number) => void;
  onTurn: (side: PageSide) => void;
}) {
  const layerRef = useRef<HTMLDivElement>(null);
  const pressRef = useRef<Press | null>(null);

  function paintSelection(contents: BookContents, range: Range) {
    const selection = contents.window.getSelection();
    if (!selection) return;
    selectionRef.current = { contents, range };
    selection.removeAllRanges();
    selection.addRange(range);
    markPage(range, 'picked');
  }

  function startSelection(press: Press) {
    for (const contents of renditionRef.current?.getContents() ?? []) {
      const caret = caretAtPoint(contents, press.x, press.y);
      const word = caret && wordAtCaret(caret, contents.document);
      if (!word) continue;
      press.anchor = { contents, range: word };
      paintSelection(contents, word);
      return;
    }
  }

  function extendSelection({ contents, range: word }: TouchSelection, x: number, y: number) {
    const caret = caretAtPoint(contents, x, y);
    if (!caret) return;
    const range = word.cloneRange();
    const { startContainer, startOffset } = caret;
    const side = word.comparePoint(startContainer, startOffset);
    if (side < 0) range.setStart(startContainer, startOffset);
    if (side > 0) range.setEnd(startContainer, startOffset);
    const prev = selectionRef.current?.range;
    if (prev && range.compareBoundaryPoints(Range.START_TO_START, prev) === 0 &&
        range.compareBoundaryPoints(Range.END_TO_END, prev) === 0) return;
    paintSelection(contents, range);
  }

  const stopPress = useCallback(() => {
    const press = pressRef.current;
    pressRef.current = null;
    window.clearTimeout(press?.timer);
    return press;
  }, []);

  const cancelPress = useCallback(() => {
    if (!stopPress()?.anchor) return;
    const contents = selectionRef.current?.contents;
    contents?.window.getSelection()?.removeAllRanges();
    unmarkPage(contents?.window.frameElement?.parentElement, 'picked');
    selectionRef.current = null;
  }, [selectionRef, stopPress]);

  useEffect(() => cancelPress, [cancelPress]);

  // A finger that has picked up a word stretches the selection instead of scrolling.
  // React's own listener is passive and can't stop the scroll.
  useEffect(() => {
    const layer = layerRef.current;
    const hold = (event: TouchEvent) => { if (pressRef.current?.anchor && event.cancelable) event.preventDefault(); };
    layer?.addEventListener('touchmove', hold, { passive: false });
    return () => layer?.removeEventListener('touchmove', hold);
  }, []);

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (!event.isPrimary || pressRef.current) {
      cancelPress();
      return;
    }
    if (event.button !== 0) return;
    event.preventDefault();
    const { pointerId, clientX: x, clientY: y, timeStamp: started } = event;
    // Touch pointers have implicit capture. Capture explicitly for mouse/pen
    // input as well, so a drag still finishes after crossing the layer edge.
    if (event.isTrusted) event.currentTarget.setPointerCapture(pointerId);
    const press: Press = { pointerId, x, y, started, stayedWithinTapSlop: true, timer: undefined };
    pressRef.current = press;
    press.timer = window.setTimeout(() => startSelection(press), LONG_PRESS_MS);
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const press = pressRef.current;
    if (press?.pointerId !== event.pointerId) return;
    const { clientX: x, clientY: y } = event;
    if (press.anchor) {
      const box = event.currentTarget.getBoundingClientRect();
      if (x >= box.left && x < box.right && y >= box.top && y < box.bottom) extendSelection(press.anchor, x, y);
    } else if (Math.abs(x - press.x) > TAP_SLOP_PX || Math.abs(y - press.y) > TAP_SLOP_PX) {
      press.stayedWithinTapSlop = false;
      window.clearTimeout(press.timer);
    }
  }

  function onPointerUp(event: PointerEvent<HTMLDivElement>) {
    if (pressRef.current?.pointerId !== event.pointerId) return;
    onPointerMove(event);
    const press = stopPress()!;
    const { clientX: x, clientY: y } = event;
    if (press.anchor) {
      const selection = selectionRef.current;
      const rendition = renditionRef.current;
      if (selection && rendition?.getContents().includes(selection.contents)) {
        const { contents, range } = selection;
        rendition.emit('selected', contents.cfiFromRange(range), contents, 'touch-layer');
      }
      return;
    }
    const gesture = classifyGesture(x - press.x, y - press.y, event.timeStamp - press.started, press.stayedWithinTapSlop);
    if (gesture === 'tap') {
      const box = event.currentTarget.getBoundingClientRect();
      onTap(scrolls ? 'middle' : tapZone(x - box.left, box.width), x, y);
    } else if (gesture !== 'none' && !scrolls) {
      onTurn(gesture);
    }
  }

  function onPointerCancel(event: PointerEvent<HTMLDivElement>) {
    if (pressRef.current?.pointerId === event.pointerId) cancelPress();
  }

  return (
    <div ref={layerRef} aria-hidden="true" data-testid="reader-touch-layer"
      className={scrolls ? `${styles.touchLayer} ${styles.touchLayerScrolls}` : styles.touchLayer}
      onPointerDown={onPointerDown} onPointerMove={onPointerMove} onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel} onLostPointerCapture={onPointerCancel}
      onContextMenu={(event) => event.preventDefault()} />
  );
}
