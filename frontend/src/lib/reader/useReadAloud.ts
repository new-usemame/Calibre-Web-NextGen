import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { passagesOf, type Passage } from './passages';

/*
 * Reads the book aloud with the voices of the reader's own device, a sentence
 * at a time, and turns the page along with the voice.
 *
 * A pause ends the sentence and playing again starts it over: on Android the
 * browser can't hold a sentence halfway, and this way every device is alike.
 */

const STORED = 'cwng.readAloud';
const MARK = 'cwng-read-aloud';
export const SPEEDS = [0.75, 1, 1.25, 1.5, 1.75, 2];

interface Choices { rate: number; voices: Record<string, string> }
export type ReadAloudProblem = 'no-voice' | 'failed';

export const canReadAloud = typeof window !== 'undefined'
  && 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;

/** "en" for en-GB, eng and en_US: which voices can read a text. */
export function baseLanguage(tag: string): string {
  try { return new Intl.Locale(tag.replace('_', '-')).language; } catch { return ''; }
}

function storedChoices(): Choices {
  try {
    const { rate, voices } = JSON.parse(localStorage.getItem(STORED) || '{}');
    return { rate: SPEEDS.includes(rate) ? rate : 1, voices: voices && typeof voices === 'object' ? voices : {} };
  } catch {
    return { rate: 1, voices: {} };
  }
}

// Apple's joke voices, which sing or bubble.
const JOKES = /^(Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Good News|Jester|Organ|Superstar|Trinoids|Whisper|Wobble|Zarvox)$/;

/** The voices for a language, those that send the text elsewhere last. */
function voicesFor(voices: SpeechSynthesisVoice[], tag: string): SpeechSynthesisVoice[] {
  const language = baseLanguage(tag);
  const fitting = voices.filter((voice) => language && baseLanguage(voice.lang) === language && !JOKES.test(voice.name));
  return [...fitting.filter((voice) => voice.localService), ...fitting.filter((voice) => !voice.localService)];
}

/** The reader's own pick, else one that works without sending the text to anyone. */
function voiceFor(voices: SpeechSynthesisVoice[], tag: string, choices: Choices): SpeechSynthesisVoice | undefined {
  const fitting = voicesFor(voices, tag);
  const near = (voice: SpeechSynthesisVoice) => voice.lang.replace('_', '-').toLowerCase() === tag.toLowerCase();
  const local = fitting.filter((voice) => voice.localService);
  return fitting.find((voice) => voice.voiceURI === choices.voices[baseLanguage(tag)])
    ?? local.find((voice) => near(voice) && /premium|enhanced|natural/i.test(voice.name))
    ?? local.find((voice) => voice.default) ?? local.find(near) ?? local[0];
}

function mark(range: Range | null) {
  const doc = range?.startContainer.ownerDocument;
  // The book's page is a document of its own, with its own highlights.
  const view = doc?.defaultView as (Window & typeof globalThis) | null | undefined;
  if (!doc || !range || !view?.CSS?.highlights || !view.Highlight) return;
  if (!doc.getElementById(MARK)) {
    const style = doc.createElement('style');
    style.id = MARK;
    style.textContent = `::highlight(${MARK}) { background-color: rgba(255, 196, 0, 0.32); }`;
    doc.head?.append(style);
  }
  view.CSS.highlights.set(MARK, new view.Highlight(range));
}

function unmark(rendition: any) {
  for (const contents of rendition?.getContents?.() ?? []) contents.window?.CSS?.highlights?.delete(MARK);
}

export function useReadAloud({ rendition, viewer, takeOver, onProblem }: {
  rendition: RefObject<any>;
  viewer: RefObject<HTMLElement | null>;
  /** Called before a page turns: from here on the reader is reading, not looking around. */
  takeOver: () => void;
  onProblem: (problem: ReadAloudProblem) => void;
}) {
  const [state, setState] = useState<'off' | 'playing' | 'paused'>('off');
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  const [language, setLanguage] = useState('');
  const [choices, setChoices] = useState(storedChoices);
  const [stopAfter, setStopAfter] = useState(0);
  const live = useRef({
    state: 'off' as typeof state, passages: [] as Passage[], at: 0, file: -1,
    // One number per request, so that an answer to an older one is known as such.
    turn: 0, turning: false, stopAt: 0, choices, takeOver, onProblem,
    // Where the page stood when the voice last had it. Anything else is the reader's doing.
    page: '',
    utterance: null as SpeechSynthesisUtterance | null,
  }).current;
  live.choices = choices;
  live.takeOver = takeOver;
  live.onProblem = onProblem;

  const become = useCallback((next: typeof state) => { live.state = next; setState(next); }, [live]);

  const hush = useCallback(() => {
    live.turn += 1;
    live.utterance = null;
    if (speechSynthesis.speaking || speechSynthesis.pending) speechSynthesis.cancel();
  }, [live]);

  /** Whether the reader can see where this begins. */
  const onScreen = useCallback((range: Range): boolean => {
    const frame = range.startContainer.ownerDocument?.defaultView?.frameElement?.getBoundingClientRect();
    const page = viewer.current?.getBoundingClientRect();
    const rect = [...range.getClientRects()].find((r) => r.width > 0 && r.height > 0);
    if (!frame || !page || !rect) return false;
    const x = frame.left + rect.left + 1;
    const y = frame.top + rect.top + rect.height / 2;
    return x >= page.left && x < page.right && y >= page.top && y < page.bottom;
  }, [viewer]);

  const pageNow = useCallback((): string => rendition.current?.currentLocation?.()?.start?.cfi ?? '', [rendition]);

  /** Collects the open file and finds the first sentence that begins on this page. */
  const fromThisPage = useCallback((): boolean => {
    const book = rendition.current;
    const start = book?.currentLocation?.()?.start;
    const contents = (book?.getContents?.() ?? []).find((c: any) => c.sectionIndex === start?.index);
    if (!contents?.document?.body) return false;
    const metadata = book.book?.packaging?.metadata;
    live.passages = passagesOf(contents.document, metadata?.language || contents.document.documentElement.lang || '');
    live.file = start.index;
    live.page = start.cfi;
    const begins = live.passages.findIndex((passage) => onScreen(passage.range()));
    if (begins >= 0) live.at = begins;
    else {
      // A sentence that fills the page, or a picture: carry on with what follows.
      let first: Range | null = null;
      try { first = contents.range(start.cfi); } catch { /* read the file from its start */ }
      const next = first ? live.passages.findIndex((p) => p.range().compareBoundaryPoints(Range.END_TO_START, first!) >= 0
        || p.range().comparePoint(first!.startContainer, first!.startOffset) <= 0) : 0;
      live.at = next < 0 ? live.passages.length : next;
    }
    return true;
  }, [live, onScreen, rendition]);

  const turnTo = useCallback(async (go: (book: any) => unknown) => {
    live.turning = true;
    live.takeOver();
    try { await go(rendition.current); } finally {
      live.turning = false;
      live.page = pageNow();
    }
  }, [live, pageNow, rendition]);

  const stop = useCallback(() => {
    hush();
    unmark(rendition.current);
    setStopAfter(0);
    live.stopAt = 0;
    become('off');
  }, [become, hush, live, rendition]);

  const pause = useCallback(() => { hush(); become('paused'); }, [become, hush]);

  const speak = useCallback(async (): Promise<void> => {
    hush();
    const turn = live.turn;
    while (live.at >= live.passages.length) {
      const next = rendition.current?.book?.spine?.get(live.file)?.next?.();
      if (!next) { stop(); return; }
      await turnTo((book) => book.display(next.href));
      if (turn !== live.turn) return;
      if (!fromThisPage() || live.file < next.index) { stop(); return; }
    }
    const passage = live.passages[live.at];
    if (!onScreen(passage.range())) {
      const contents = rendition.current.getContents().find((c: any) => c.sectionIndex === live.file);
      if (!contents) { stop(); return; }
      await turnTo((book) => book.display(contents.cfiFromRange(passage.range())));
      if (turn !== live.turn) return;
    }
    mark(passage.range());
    setLanguage(passage.lang);

    const utterance = new SpeechSynthesisUtterance(passage.text);
    const voice = voiceFor(speechSynthesis.getVoices(), passage.lang, live.choices);
    if (voice) utterance.voice = voice;
    utterance.lang = voice?.lang ?? passage.lang;
    utterance.rate = live.choices.rate;
    let heard = false;
    utterance.onstart = () => { heard = true; };
    utterance.onend = () => {
      if (turn !== live.turn) return;
      live.at += 1;
      if (live.stopAt && Date.now() >= live.stopAt) {
        live.stopAt = 0;
        setStopAfter(0);
        pause();
      } else void speak();
    };
    utterance.onerror = () => {
      if (turn !== live.turn) return;
      stop();
      live.onProblem(speechSynthesis.getVoices().length ? 'failed' : 'no-voice');
    };
    utterance.onboundary = (event) => {
      // The sentence runs on to the next page, and the voice has got there.
      if (turn !== live.turn || live.turning || !event.charIndex) return;
      if (onScreen(passage.range(event.charIndex))) return;
      // Unless the reader has just turned the page: then theirs is the one to read.
      if (pageNow() === live.page) void turnTo((book) => book.next());
    };
    // Kept, because a browser may drop one nobody holds and never say it ended.
    live.utterance = utterance;
    speechSynthesis.speak(utterance);
    setTimeout(() => {
      if (turn !== live.turn || heard || speechSynthesis.speaking || speechSynthesis.getVoices().length) return;
      stop();
      live.onProblem('no-voice');
    }, 4000);
  }, [fromThisPage, hush, live, onScreen, pageNow, pause, rendition, stop, turnTo]);

  const play = useCallback(() => {
    if (live.state === 'off' && !fromThisPage()) return;
    become('playing');
    void speak();
  }, [become, fromThisPage, live, speak]);

  const skip = useCallback((by: 1 | -1) => {
    live.at = Math.max(0, live.at + by);
    if (live.state === 'playing') void speak();
    else if (live.passages[live.at]) mark(live.passages[live.at].range());
  }, [live, speak]);

  const choose = useCallback((change: { rate?: number; voice?: string }) => {
    const { rate = live.choices.rate, voice } = change;
    const next = {
      rate,
      voices: voice === undefined ? live.choices.voices : { ...live.choices.voices, [baseLanguage(language)]: voice },
    };
    live.choices = next;
    setChoices(next);
    try { localStorage.setItem(STORED, JSON.stringify(next)); } catch { /* kept until the page closes */ }
    if (live.state === 'playing') void speak();
  }, [language, live, speak]);

  const stopIn = useCallback((minutes: number) => {
    setStopAfter(minutes);
    live.stopAt = minutes ? Date.now() + minutes * 60_000 : 0;
  }, [live]);

  // Whoever turns the page while listening wants to hear that page.
  useEffect(() => {
    const book = rendition.current;
    if (state === 'off' || !book) return;
    const moved = (location: any) => {
      const page = location?.start?.cfi ?? '';
      if (live.turning || page === live.page) return;
      live.page = page;
      const passage = live.passages[live.at];
      if (passage && onScreen(passage.range())) return;
      if (!fromThisPage()) return;
      if (live.state === 'playing') void speak();
    };
    book.on('relocated', moved);
    return () => { book.off?.('relocated', moved); };
  }, [state, fromThisPage, live, onScreen, rendition, speak]);

  // Voices arrive a moment after the first question.
  useEffect(() => {
    if (state === 'off') return;
    const read = () => setVoices(speechSynthesis.getVoices());
    read();
    speechSynthesis.addEventListener?.('voiceschanged', read);
    return () => speechSynthesis.removeEventListener?.('voiceschanged', read);
  }, [state]);

  // A screen that goes dark stops the voice on most phones.
  useEffect(() => {
    if (state !== 'playing') return;
    let lock: WakeLockSentinel | null = null;
    let over = false;
    const hold = () => {
      if (document.visibilityState !== 'visible') return;
      navigator.wakeLock?.request('screen').then((got) => {
        if (over) void got.release();
        else lock = got;
      }, () => { /* not allowed here: the screen keeps its own time */ });
    };
    hold();
    document.addEventListener('visibilitychange', hold);
    return () => {
      over = true;
      document.removeEventListener('visibilitychange', hold);
      void lock?.release();
    };
  }, [state]);

  // The voice belongs to the browser, not to the page: it would talk on.
  useEffect(() => {
    if (!canReadAloud) return;
    window.addEventListener('pagehide', hush);
    return () => { window.removeEventListener('pagehide', hush); hush(); };
  }, [hush]);

  return {
    state, play, pause, stop, skip, choose, stopIn, stopAfter,
    rate: choices.rate,
    voices: voicesFor(voices, language),
    voice: voiceFor(voices, language, choices)?.voiceURI ?? '',
  };
}

export type ReadAloud = ReturnType<typeof useReadAloud>;
