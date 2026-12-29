/*
 * Component regression tests for BookCard.
 *
 * The frontend intentionally carries no component-test framework.  Vite's SSR
 * loader (already a build dependency) loads the real TSX/CSS-module graph, and
 * ReactDOM renders the actual BookCard to static markup for Node's built-in
 * test runner.
 */
import { after, describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { fileURLToPath } from 'node:url';
import { createServer } from 'vite';
import { Router } from 'wouter';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import type { Book } from '../../src/lib/api.ts';

const vite = await createServer({
  root: fileURLToPath(new URL('../..', import.meta.url)),
  logLevel: 'silent',
  appType: 'custom',
  server: { middlewareMode: true },
});

after(async () => {
  await vite.close();
});

const { BookCard } = await vite.ssrLoadModule('/src/components/BookCard.tsx') as {
  BookCard: (props: { book: Book; canRead?: boolean }) => ReturnType<typeof createElement>;
};

function renderCard(state: { read: boolean; in_progress: boolean }, canRead = false): string {
  const book = {
    id: 1702,
    title: 'The Test Book',
    authors: ['Test Author'],
    series: null,
    series_index: null,
    cover_url: null,
    formats: ['EPUB'],
    read: state.read,
    in_progress: state.in_progress,
  } as Book;
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(['me'], null);
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client: queryClient },
      createElement(
        Router,
        { hook: () => ['/', () => undefined] },
        createElement(BookCard, { book, canRead }),
      ),
    ),
  );
}

describe('BookCard read-state badges', () => {
  test('renders Reading, not Read, for an in-progress book', () => {
    const markup = renderCard({ read: false, in_progress: true });
    assert.match(markup, /data-testid="reading-badge"/);
    assert.match(markup, /aria-label="Reading"/);
    assert.doesNotMatch(markup, /data-testid="read-badge"/);
  });

  test('renders Read, not Reading, for a finished book', () => {
    const markup = renderCard({ read: true, in_progress: false });
    assert.match(markup, /data-testid="read-badge"/);
    assert.match(markup, /aria-label="Read"/);
    assert.doesNotMatch(markup, /data-testid="reading-badge"/);
  });

  test('renders neither read-state badge for an untouched book', () => {
    const markup = renderCard({ read: false, in_progress: false });
    assert.doesNotMatch(markup, /data-testid="read-badge"/);
    assert.doesNotMatch(markup, /data-testid="reading-badge"/);
  });
});

test('Read now has a desktop target and leaves a touch tap to the cover or its visible menu', () => {
  const globals = globalThis as unknown as Record<string, unknown>;
  const state = { read: false, in_progress: false };
  // On a hybrid laptop, its mouse can hover while its touchscreen is coarse.
  const features = new Set(['(hover: hover)', '(pointer: fine)', '(any-pointer: fine)']);
  globals.window = {
    matchMedia: (query: string) => ({ matches: query.split(',').some(part => features.has(part.trim())) }),
  };
  try {
    assert.match(renderCard(state, true), /<button[^>]*aria-label="Read now"/);
    assert.doesNotMatch(renderCard(state), /aria-label="Read now"/);

    features.add('(any-pointer: coarse)');
    const touchCard = renderCard(state, true);
    assert.doesNotMatch(touchCard, /aria-label="Read now"/);
    assert.match(touchCard, /href="\/book\/1702"/);
    assert.match(touchCard, /aria-label="Actions for The Test Book"/);
  } finally {
    delete globals.window;
  }
});
