import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  getPrimaryReadTarget, getReadTargets, getReaderContentUrl, isReadableFormat, SERVER_READABLE_FORMATS,
} from '../../src/lib/readerTarget.ts';

const SPA_FORMATS = ['epub', 'kepub'];

function requireCapture(source: string, pattern: RegExp, description: string): string {
  const match = source.match(pattern);
  assert.ok(match?.[1], `Could not find ${description} in the server reader implementation`);
  return match[1];
}

function stringLiterals(source: string): string[] {
  return [...source.matchAll(/['"]([^'"]+)['"]/g)].map((match) => match[1]);
}

function serverReaderFormats(): string[] {
  const constantsSource = readFileSync(new URL('../../../cps/constants.py', import.meta.url), 'utf8');
  const webSource = readFileSync(new URL('../../../cps/web.py', import.meta.url), 'utf8');
  const readBookStart = webSource.indexOf('def read_book(book_id, book_format):');
  const readBookEnd = webSource.indexOf('\n@web.route("/book/<int:book_id>")', readBookStart);
  assert.notEqual(readBookStart, -1, 'Could not find read_book in cps/web.py');
  assert.notEqual(readBookEnd, -1, 'Could not find the end of read_book in cps/web.py');
  const readBookSource = webSource.slice(readBookStart, readBookEnd);

  const epubFamily = stringLiterals(requireCapture(
    readBookSource,
    /if book_format\.lower\(\) in \(([^)]+)\):\n\s+log\.debug\("Start epub reader/,
    'the EPUB-family reader branch',
  ));
  const singleFormatReaders = [...readBookSource.matchAll(
    /elif book_format\.lower\(\) == "([^"]+)":\n\s+log\.debug\("Start (?:pdf|txt) reader/g,
  )].map((match) => match[1]);
  assert.deepEqual(singleFormatReaders.sort(), ['pdf', 'txt']);
  const djvuFamily = stringLiterals(requireCapture(
    readBookSource,
    /elif book_format\.lower\(\) in \[([^\]]+)\]:\n\s+log\.debug\("Start djvu reader/,
    'the DJVU reader branch',
  ));
  const audioFormats = stringLiterals(requireCapture(
    constantsSource,
    /^EXTENSIONS_AUDIO\s*=\s*\{([^}]+)\}/m,
    'EXTENSIONS_AUDIO',
  ));
  assert.match(
    readBookSource,
    /for fileExt in constants\.EXTENSIONS_AUDIO:[\s\S]*?render_title_template\('listenmp3\.html'/,
    'read_book must render every EXTENSIONS_AUDIO entry',
  );
  const comicFormats = stringLiterals(requireCapture(
    readBookSource,
    /for fileExt in \[([^\]]+)\]:\n\s+if book_format\.lower\(\) == fileExt:/,
    'the comic reader branch',
  ));

  return [...new Set([
    ...epubFamily, ...singleFormatReaders, ...djvuFamily, ...audioFormats, ...comicFormats,
  ])];
}

const SERVER_FORMATS = serverReaderFormats().filter((format) => !SPA_FORMATS.includes(format));

describe('reader targets honor the viewer role across every supported format', () => {
  test('server-backed formats stay aligned with the Classic read_book capability', () => {
    assert.deepEqual([...SERVER_READABLE_FORMATS].sort(), [...SERVER_FORMATS].sort());
  });

  test('viewer role opens SPA and server-backed formats', () => {
    for (const format of SPA_FORMATS) {
      assert.equal(getPrimaryReadTarget(197, [format], true), '/read/197');
      assert.equal(isReadableFormat(format), true);
    }
    for (const format of SERVER_FORMATS) {
      assert.equal(getPrimaryReadTarget(197, [format], true), `/view/197/${format}`);
      assert.equal(isReadableFormat(format), true);
    }
  });

  test('without viewer role no readable format produces a target', () => {
    for (const format of [...SPA_FORMATS, ...SERVER_FORMATS]) {
      assert.equal(getPrimaryReadTarget(197, [format], false), null);
    }
  });

  test('unsupported download-only formats never become read targets', () => {
    for (const format of ['mobi', 'azw3', 'cb7', 'aac']) {
      assert.equal(getPrimaryReadTarget(197, [format], true), null);
      assert.equal(isReadableFormat(format), false);
    }
  });
});

describe('EPUB archive targets remain viewer-gated across rolling deployments', () => {
  test('uses the content URL supplied by a current API', () => {
    assert.equal(getReaderContentUrl(197, 'EPUB', '/show/197/epub'), '/show/197/epub');
  });

  test('derives the same viewer route when an older API omits content_url', () => {
    assert.equal(getReaderContentUrl(197, 'EPUB'), '/show/197/epub');
    assert.equal(getReaderContentUrl(198, 'KEPUB', ''), '/show/198/kepub');
  });
});

describe('withViewerHash (#2537)', () => {
  test('hands the reader page fragment to the pdf.js URL', async () => {
    const { withViewerHash } = await import('../../src/lib/readerTarget.ts');
    assert.equal(withViewerHash('/read/7/pdf', '#page=12&zoom=page-width'), '/read/7/pdf#page=12&zoom=page-width');
    assert.equal(withViewerHash('/read/7/pdf?lookup=1', '#page=3'), '/read/7/pdf?lookup=1#page=3');
    assert.equal(withViewerHash('/read/7/pdf#page=1', '#page=4'), '/read/7/pdf#page=4');
    assert.equal(withViewerHash('/read/7/pdf', ''), '/read/7/pdf');
    assert.equal(withViewerHash('/read/7/pdf', '#'), '/read/7/pdf');
  });
});

describe('getReadTargets lists every in-browser read target, default first', () => {
  test('EPUB first, then the other readable formats', () => {
    assert.deepEqual(getReadTargets(420, ['PDF', 'EPUB'], true), [
      { format: 'epub', href: '/read/420' },
      { format: 'pdf', href: '/view/420/pdf' },
    ]);
  });

  test('EPUB and KEPUB keep the one existing EPUB reader entry', () => {
    assert.deepEqual(getReadTargets(7, ['kepub', 'epub'], true), [
      { format: 'epub', href: '/read/7' },
    ]);
  });

  test('a KEPUB default still offers PDF as an explicit alternative', () => {
    assert.equal(getPrimaryReadTarget(7, ['PDF', 'KEPUB'], true), '/read/7');
    assert.deepEqual(getReadTargets(7, ['PDF', 'KEPUB'], true), [
      { format: 'pdf', href: '/view/7/pdf' },
    ]);
  });

  test('without an EPUB the book\'s own format order decides', () => {
    assert.deepEqual(getReadTargets(7, ['cbz', 'pdf'], true).map((t) => t.format), ['cbz', 'pdf']);
  });

  test('duplicates and download-only formats are skipped', () => {
    assert.deepEqual(getReadTargets(7, ['pdf', 'PDF', 'mobi', 'azw3'], true), [
      { format: 'pdf', href: '/view/7/pdf' },
    ]);
  });

  test('no viewer role or no readable format yields no targets', () => {
    assert.deepEqual(getReadTargets(7, ['epub', 'pdf'], false), []);
    assert.deepEqual(getReadTargets(7, ['mobi'], true), []);
  });

  test('the first target is always the primary read target', () => {
    for (const formats of [['epub', 'pdf'], ['pdf', 'epub'], ['cbr', 'txt'], ['txt'], ['mobi'], []]) {
      assert.equal(getReadTargets(9, formats, true)[0]?.href ?? null, getPrimaryReadTarget(9, formats, true));
    }
  });
});