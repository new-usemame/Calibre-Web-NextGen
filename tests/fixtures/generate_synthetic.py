#!/usr/bin/env python3
# Calibre-Web Automated – fork of Calibre-Web
# Copyright (C) 2018-2025 Calibre-Web contributors
# Copyright (C) 2024-2025 Calibre-Web Automated contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# See CONTRIBUTORS for full list of authors.

"""
Generate synthetic test ebook files for edge case testing.

Creates minimal valid and intentionally corrupted files to test
error handling, file validation, and edge cases.

Usage:
    python generate_synthetic.py
"""

import zipfile
from pathlib import Path
import sys
import io


def create_minimal_epub(output_path: Path) -> None:
    """
    Create the smallest possible valid EPUB file (~2-3 KB).
    
    This file has the absolute minimum structure required by the EPUB spec:
    - mimetype file
    - META-INF/container.xml
    - content.opf (package document)
    - Single HTML content file
    """
    print(f"Creating minimal valid EPUB: {output_path.name}")
    
    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        # 1. mimetype (MUST be first, MUST be uncompressed)
        epub.writestr(
            'mimetype',
            'application/epub+zip',
            compress_type=zipfile.ZIP_STORED  # No compression!
        )
        
        # 2. META-INF/container.xml (points to content.opf)
        epub.writestr('META-INF/container.xml', '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>''')
        
        # 3. content.opf (package document with minimal metadata)
        epub.writestr('content.opf', '''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">test-minimal-001</dc:identifier>
    <dc:title>Minimal Test Book</dc:title>
    <dc:creator>CWA Test Suite</dc:creator>
    <dc:language>en</dc:language>
    <dc:date>2025-01-01</dc:date>
  </metadata>
  <manifest>
    <item id="content" href="content.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="content"/>
  </spine>
</package>''')
        
        # 4. content.xhtml (minimal HTML content)
        epub.writestr('content.xhtml', '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head>
  <title>Test Content</title>
</head>
<body>
  <h1>Minimal Test Book</h1>
  <p>This is a minimal valid EPUB file for testing purposes.</p>
  <p>It contains only the required structural elements.</p>
</body>
</html>''')
    
    size = output_path.stat().st_size
    print(f"  ✓ Created ({size:,} bytes)")


def create_corrupted_epub(output_path: Path) -> None:
    """
    Create an invalid EPUB that looks like a ZIP but has corrupted structure.
    
    This tests error handling when processing malformed files.
    """
    print(f"Creating corrupted EPUB: {output_path.name}")
    
    with open(output_path, 'wb') as f:
        # Write ZIP magic bytes followed by random data
        f.write(b'PK\x03\x04')  # ZIP local file header signature
        f.write(b'\x00' * 10)   # Partial header
        f.write(b'CORRUPTED_DATA_NOT_A_VALID_ZIP_STRUCTURE' * 10)
        f.write(b'\xFF' * 100)  # More garbage
    
    size = output_path.stat().st_size
    print(f"  ✓ Created ({size:,} bytes)")


def create_empty_file(output_path: Path) -> None:
    """Create a 0-byte file to test empty file handling."""
    print(f"Creating empty file: {output_path.name}")
    output_path.touch()
    print(f"  ✓ Created (0 bytes)")


def create_huge_filename_epub(output_dir: Path) -> None:
    """
    Create an EPUB with a filename that's exactly at the truncation limit.
    
    Tests filename length handling (ingest_processor truncates at 150 chars).
    """
    # Create filename that's 160 characters (should be truncated to 150)
    base_name = "a" * 155  # Will be truncated to 145 + ".epub" = 150
    filename = f"{base_name}.epub"
    output_path = output_dir / filename
    
    print(f"Creating huge filename EPUB: {filename[:50]}...{filename[-20:]}")
    
    # Create a minimal valid EPUB with this long filename
    create_minimal_epub(output_path)
    
    print(f"  ✓ Filename length: {len(filename)} characters")


def create_special_chars_epub(output_dir: Path) -> None:
    """
    Create an EPUB with special characters in filename.
    
    Tests path handling with spaces, unicode, and special chars.
    """
    filename = "test_special_chars !@#$%^&()_+-={}[].epub"
    output_path = output_dir / filename
    
    print(f"Creating special chars EPUB: {filename}")
    
    try:
        create_minimal_epub(output_path)
    except Exception as e:
        print(f"  ✗ Failed (filesystem may not support these chars): {e}")


def create_international_chars_epub(output_dir: Path) -> None:
    """
    Create an EPUB with international/unicode characters in filename.
    
    Tests handling of diacritics, umlauts, and accents common in:
    - German (äöüß)
    - French (éèêë)
    - Spanish (áéíóú ñ)
    - Portuguese (ãõç)
    - Nordic languages (åøæ)
    - Eastern European (ąćęłńśźż)
    
    This is critical for international users whose filenames contain
    these characters in author names, book titles, etc.
    """
    filename = "test_international_äöüß_éèêë_áéíóú_ñ_åøæ_książka.epub"
    output_path = output_dir / filename
    
    print(f"Creating international chars EPUB: {filename}")
    
    try:
        create_minimal_epub(output_path)
        print(f"  ✓ Successfully created with international characters")
    except Exception as e:
        print(f"  ✗ Failed (filesystem may not support these chars): {e}")


def _create_directional_epub(
    output_path: Path,
    *,
    book_id: str,
    title: str,
    language: str,
    marker_prefix: str,
    direction: str | None,
    vertical: bool,
) -> None:
    """
    Build a small, valid EPUB 3 whose spine direction is explicit (#1303).

    `direction` becomes `page-progression-direction` on <spine>, or is omitted
    entirely when None — that omission is the ordinary left-to-right case, and
    is the shape most real books ship. It is the only place epub.js reads the
    reading direction from (`Packaging.parse` assigns it to `metadata.direction`).

    Three sections with distinct ASCII markers, so a test can assert that a page
    turn moved FORWARD through the spine rather than merely that something
    happened. RTL and LTR fixtures come from this one builder so the pair cannot
    drift apart and quietly stop being a matched control.
    """
    spine_attr = f' page-progression-direction="{direction}"' if direction else ''
    print(f"Creating {direction or 'default (ltr)'} EPUB: {output_path.name}")

    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        epub.writestr('mimetype', 'application/epub+zip',
                      compress_type=zipfile.ZIP_STORED)

        epub.writestr('META-INF/container.xml', '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>''')

        epub.writestr('content.opf', f'''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">{book_id}</dc:identifier>
    <dc:title>{title}</dc:title>
    <dc:creator>CWA Test Suite</dc:creator>
    <dc:language>{language}</dc:language>
    <dc:date>2025-01-01</dc:date>
    <meta property="dcterms:modified">2025-01-01T00:00:00Z</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch3" href="ch3.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine{spine_attr}>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
    <itemref idref="ch3"/>
  </spine>
</package>''')

        epub.writestr('nav.xhtml', '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Contents</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <ol>
      <li><a href="ch1.xhtml">First Section</a></li>
      <li><a href="ch2.xhtml">Second Section</a></li>
      <li><a href="ch3.xhtml">Third Section</a></li>
    </ol>
  </nav>
</body>
</html>''')

        style = 'html { writing-mode: vertical-rl; }' if vertical else ''
        sections = (
            ('ch1', 'First Section'),
            ('ch2', 'Second Section'),
            ('ch3', 'Third Section'),
        )
        for index, (name, section_title) in enumerate(sections, start=1):
            epub.writestr(f'{name}.xhtml', f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="{language}" xml:lang="{language}">
<head>
  <title>{section_title}</title>
  <style>{style}</style>
</head>
<body>
  <h1>{marker_prefix}-{index}</h1>
  <p>{section_title}</p>
</body>
</html>''')

    size = output_path.stat().st_size
    print(f"  \u2713 Created ({size:,} bytes)")


def create_rtl_epub(output_path: Path) -> None:
    """Right-to-left spine, vertical Japanese text — the #1303 reproduction."""
    _create_directional_epub(
        output_path,
        book_id='test-rtl-vertical-001',
        title='RTL Vertical Sample',
        language='ja',
        marker_prefix='RTL-SECTION',
        direction='rtl',
        vertical=True,
    )


def create_ltr_epub(output_path: Path) -> None:
    """
    The matched left-to-right control for #1303.

    Deliberately omits `page-progression-direction` rather than setting "ltr":
    an absent attribute is what ordinary books ship, and it is the case a
    direction-aware reader must leave alone. Having a deterministic LTR book
    lets the e2e control assert what the two zones DO, not merely where their
    labels sit — a reader that flipped every book's page turns while keeping
    the labels conditional would otherwise pass.
    """
    _create_directional_epub(
        output_path,
        book_id='test-ltr-horizontal-001',
        title='LTR Horizontal Sample',
        language='en',
        marker_prefix='LTR-SECTION',
        direction=None,
        vertical=False,
    )


def create_missing_mimetype_epub(output_path: Path) -> None:
    """
    Create an EPUB without mimetype file (invalid but structurally ZIP-valid).

    Tests validation logic that checks for required EPUB components.
    """
    print(f"Creating EPUB without mimetype: {output_path.name}")
    
    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        # Skip mimetype entirely (invalid EPUB but valid ZIP)
        
        epub.writestr('META-INF/container.xml', '''<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>''')
        
        epub.writestr('content.opf', '''<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>Invalid EPUB - No Mimetype</dc:title>
    <dc:creator>Test</dc:creator>
    <dc:language>en</dc:language>
  </metadata>
  <manifest>
    <item id="content" href="content.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="content"/></spine>
</package>''')
        
        epub.writestr('content.xhtml', '''<?xml version="1.0"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>Test</title></head>
<body><p>Invalid EPUB without mimetype.</p></body>
</html>''')
    
    size = output_path.stat().st_size
    print(f"  ✓ Created ({size:,} bytes)")


def create_epub_with_metadata(output_path: Path) -> None:
    """
    Create an EPUB with rich metadata for metadata parsing tests.
    
    Includes ISBN, publisher, description, tags, series, etc.
    """
    print(f"Creating EPUB with rich metadata: {output_path.name}")
    
    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        epub.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        
        epub.writestr('META-INF/container.xml', '''<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>''')
        
        # Rich metadata in content.opf
        epub.writestr('content.opf', '''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:identifier id="bookid" opf:scheme="ISBN">978-1234567890</dc:identifier>
    <dc:title>The Complete Test Book</dc:title>
    <dc:creator opf:role="aut">Test Author</dc:creator>
    <dc:creator opf:role="edt">Test Editor</dc:creator>
    <dc:publisher>Test Publisher</dc:publisher>
    <dc:date>2025-01-01</dc:date>
    <dc:language>en</dc:language>
    <dc:subject>Fiction</dc:subject>
    <dc:subject>Testing</dc:subject>
    <dc:subject>Software Engineering</dc:subject>
    <dc:description>A comprehensive test book with rich metadata including ISBN, publisher, multiple authors, tags, series information, and description. Used for testing metadata parsing and enforcement.</dc:description>
    <meta name="calibre:series" content="Test Series"/>
    <meta name="calibre:series_index" content="1"/>
    <meta name="calibre:rating" content="5"/>
  </metadata>
  <manifest>
    <item id="content" href="content.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="content"/>
  </spine>
</package>''')
        
        epub.writestr('content.xhtml', '''<?xml version="1.0"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head><title>Test Content</title></head>
<body>
  <h1>The Complete Test Book</h1>
  <p>This EPUB contains rich metadata for testing.</p>
  <ul>
    <li>ISBN: 978-1234567890</li>
    <li>Publisher: Test Publisher</li>
    <li>Tags: Fiction, Testing, Software Engineering</li>
    <li>Series: Test Series #1</li>
  </ul>
</body>
</html>''')
    
    size = output_path.stat().st_size
    print(f"  ✓ Created ({size:,} bytes)")


def create_footnotes_epub(output_path: Path) -> None:
    """
    Build an EPUB 3 shaped like a converted novel: files in a subfolder (one
    with a space in its name), chapters several pages long, and notes that are
    pages away from their markers, in the same file and in another one.
    """
    print(f"Creating long-chapter footnotes EPUB: {output_path.name}")
    filler = '<p>' + 'Filler words that push the rest of this chapter onto later pages. ' * 12 + '</p>'

    def page(body):
        return ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
                f'<head><title>Footnotes</title></head><body>{body}</body></html>')

    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        epub.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        epub.writestr('META-INF/container.xml', '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>''')
        epub.writestr('OEBPS/content.opf', '''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">test-footnotes-long-001</dc:identifier>
    <dc:title>Long Footnotes Sample</dc:title>
    <dc:language>en</dc:language>
    <meta property="dcterms:modified">2025-01-01T00:00:00Z</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="text/ch%201.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="text/ch2.xhtml" media-type="application/xhtml+xml"/>
    <item id="notes" href="text/notes.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine><itemref idref="ch1"/><itemref idref="ch2"/><itemref idref="notes"/></spine>
</package>''')
        epub.writestr('OEBPS/nav.xhtml', page(
            '<nav epub:type="toc"><ol><li><a href="text/ch%201.xhtml">One</a></li>'
            '<li><a href="text/ch2.xhtml">Two</a></li><li><a href="text/notes.xhtml">Notes</a></li></ol></nav>'))
        epub.writestr('OEBPS/text/ch 1.xhtml', page('<h1 id="top-1">FOOTNOTES-ONE</h1>' + filler * 8))
        epub.writestr('OEBPS/text/ch2.xhtml', page(
            '<h1>FOOTNOTES-TWO</h1>'
            '<p>Same file<a id="r-same" epub:type="noteref" href="#fn-same">1</a></p>'
            '<p>Other file<a id="r-other" epub:type="noteref" href="notes.xhtml#fn-other">2</a></p>'
            '<p><a id="l-space" href="ch%201.xhtml">Chapter one</a></p>'
            '<p><a id="l-web" href="https://example.org/cwng-external">Web page</a></p>'
            '<p><a id="l-script" href="javascript:window.parent.LINK_SCRIPT_RAN=true">Script</a></p>'
            + filler * 8 +
            '<aside epub:type="footnote" id="fn-same"><p><a id="b-same" href="#r-same">Back</a> NOTE-SAME</p></aside>'
            + filler * 3))
        epub.writestr('OEBPS/text/notes.xhtml', page(
            '<h1>FOOTNOTES-NOTES</h1>' + filler * 8 +
            '<p id="fn-other"><a id="b-other" href="ch2.xhtml#r-other">Back</a> NOTE-OTHER</p>' + filler * 3))


def create_noteref_epub(output_path: Path) -> None:
    """
    Build an EPUB 3 whose links exercise every in-book link class a reader has
    to route (footnote markers, cross-document links, external links).

    The markup is the shape real converted books ship and the shape the EPUB 3
    structural-semantics vocabulary prescribes: `epub:type="noteref"` on the
    marker, `epub:type="footnote"` on an `<aside>` in a
    `<section epub:type="footnotes">` at the end of the SAME document, and a
    backlink from the note to its marker. A second marker carries only the
    DPUB-ARIA equivalents (`role="doc-noteref"` / `role="doc-footnote"`), which
    is what an HTML-first toolchain emits, so a reader that only understands one
    of the two vocabularies cannot pass.

    Every assertable string is a distinct ASCII marker so a test can say WHICH
    note it is looking at rather than that some popup appeared.
    """
    print(f"Creating noteref/link EPUB: {output_path.name}")

    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        epub.writestr('mimetype', 'application/epub+zip',
                      compress_type=zipfile.ZIP_STORED)

        epub.writestr('META-INF/container.xml', '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="content.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>''')

        epub.writestr('content.opf', '''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">test-noteref-links-001</dc:identifier>
    <dc:title>Noteref Link Sample</dc:title>
    <dc:creator>CWA Test Suite</dc:creator>
    <dc:language>en</dc:language>
    <dc:date>2025-01-01</dc:date>
    <meta property="dcterms:modified">2025-01-01T00:00:00Z</meta>
  </metadata>
  <manifest>
    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
  </spine>
</package>''')

        epub.writestr('nav.xhtml', '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Contents</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <ol>
      <li><a href="ch1.xhtml">Noteref Chapter</a></li>
      <li><a href="ch2.xhtml">Target Chapter</a></li>
    </ol>
  </nav>
</body>
</html>''')

        epub.writestr('ch1.xhtml', '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">
<head><title>Noteref Chapter</title></head>
<body>
  <h1>NOTEREF-SECTION-1</h1>
  <p id="para-epub">An EPUB 3 footnote marker<sup class="noteref" id="fnref-80-2"><a epub:type="noteref" href="#fn-80-2">2</a></sup> sits in this sentence.</p>
  <p id="para-aria">A DPUB-ARIA footnote marker<sup class="noteref" id="fnref-aria"><a role="doc-noteref" href="#fn-aria">3</a></sup> sits in this one.</p>
  <p id="para-cross">A note that lives in the next document<sup class="noteref" id="fnref-cross"><a epub:type="noteref" href="ch2.xhtml#fn-cross">4</a></sup> sits here.</p>
  <p id="para-plain"><a id="plain-link" href="ch2.xhtml">PLAIN-CROSS-DOCUMENT-LINK</a></p>
  <p id="para-external"><a id="external-link" href="https://example.org/cwng-external">EXTERNAL-LINK</a></p>
  <section class="footnotes" epub:type="footnotes">
    <aside epub:type="footnote" id="fn-80-2"><p><a href="#fnref-80-2">2</a> NOTE-EPUB-TEXT-ALPHA</p></aside>
    <aside role="doc-footnote" id="fn-aria"><p><a href="#fnref-aria">3</a> NOTE-ARIA-TEXT-BETA <em>emphasised</em></p><script>window.parent.NOTE_SCRIPT_RAN = true;</script><img src="data:," onerror="window.parent.NOTE_IMG_ONERROR_RAN = true" alt="NOTE-IMG-SHOULD-BE-DROPPED"/><p onclick="window.parent.NOTE_HANDLER_RAN = true">NOTE-HANDLER-PARAGRAPH</p></aside>
  </section>
</body>
</html>''')

        epub.writestr('ch2.xhtml', '''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en" xml:lang="en">
<head><title>Target Chapter</title></head>
<body>
  <h1>NOTEREF-SECTION-2</h1>
  <p>The second document of the fixture.</p>
  <section class="footnotes" epub:type="footnotes">
    <aside epub:type="footnote" id="fn-cross"><p><a href="ch1.xhtml#fnref-cross">4</a> NOTE-CROSS-TEXT-GAMMA</p></aside>
  </section>
</body>
</html>''')

    size = output_path.stat().st_size
    print(f"  \u2713 Created ({size:,} bytes)")


def create_nested_toc_epub(output_path: Path, *, ncx_only: bool = False,
                           nav_outside_package: bool = False) -> None:
    """
    Build a book whose table of contents is three levels deep (#2253).

    Part One holds Chapter One and Chapter Two; Chapter One holds Late Section,
    which is a fragment (`ch1.xhtml#late-section`) placed several pages into
    its chapter, so a reader that opens the chapter instead of the fragment
    lands on the wrong page. Afterword is a second top-level entry.

    `ncx_only=False` ships an EPUB 3 nav document; `ncx_only=True` ships the
    same outline as an EPUB 2 NCX, the other TOC shape epub.js parses.

    `nav_outside_package=True` puts the package in OEBPS/ and the nav document
    at the root (manifest href `../nav.xhtml`, entries `OEBPS/ch1.xhtml`), the
    layout of the converted Gutenberg books in the local-dev library, where
    TOC hrefs are not relative to the package document the spine is keyed by.
    """
    print(f"Creating nested-TOC EPUB: {output_path.name}")

    variant = 'ncx' if ncx_only else ('nav-outside' if nav_outside_package else 'nav')
    pkg = 'OEBPS/' if nav_outside_package else ''
    nav_href = '../nav.xhtml' if nav_outside_package else 'nav.xhtml'
    filler = ''.join(
        f'  <p>Filler paragraph {n} of chapter one. It exists only to push the late '
        f'section several pages further into the chapter, so opening the chapter at '
        f'its first page cannot also show the late section.</p>\n'
        for n in range(1, 61)
    )

    def doc(title: str, body: str) -> str:
        return (
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" lang="en" xml:lang="en">\n'
            f'<head><title>{title}</title></head>\n<body>\n{body}</body>\n</html>'
        )

    if ncx_only:
        toc_item = '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        spine_open = '<spine toc="ncx">'
        version, modified = '2.0', ''
    else:
        toc_item = f'<item id="nav" href="{nav_href}" media-type="application/xhtml+xml" properties="nav"/>'
        spine_open = '<spine>'
        version = '3.0'
        modified = '<meta property="dcterms:modified">2025-01-01T00:00:00Z</meta>'

    with zipfile.ZipFile(output_path, 'w', zipfile.ZIP_DEFLATED) as epub:
        epub.writestr('mimetype', 'application/epub+zip',
                      compress_type=zipfile.ZIP_STORED)

        epub.writestr('META-INF/container.xml', '''<?xml version="1.0" encoding="UTF-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="PKGcontent.opf" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>'''.replace('PKG', pkg))

        epub.writestr(f'{pkg}content.opf', f'''<?xml version="1.0" encoding="UTF-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="{version}" unique-identifier="bookid">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:identifier id="bookid">test-nested-toc-{variant}</dc:identifier>
    <dc:title>Nested TOC Sample</dc:title>
    <dc:creator>CWA Test Suite</dc:creator>
    <dc:language>en</dc:language>
    {modified}
  </metadata>
  <manifest>
    {toc_item}
    <item id="part1" href="part1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
    <item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
    <item id="after" href="after.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  {spine_open}
    <itemref idref="part1"/>
    <itemref idref="ch1"/>
    <itemref idref="ch2"/>
    <itemref idref="after"/>
  </spine>
</package>''')

        if ncx_only:
            epub.writestr('toc.ncx', '''<?xml version="1.0" encoding="UTF-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head><meta name="dtb:uid" content="test-nested-toc-ncx"/></head>
  <docTitle><text>Nested TOC Sample</text></docTitle>
  <navMap>
    <navPoint id="np-part1" playOrder="1">
      <navLabel><text>Part One</text></navLabel><content src="part1.xhtml"/>
      <navPoint id="np-ch1" playOrder="2">
        <navLabel><text>Chapter One</text></navLabel><content src="ch1.xhtml"/>
        <navPoint id="np-late" playOrder="3">
          <navLabel><text>Late Section</text></navLabel><content src="ch1.xhtml#late-section"/>
        </navPoint>
      </navPoint>
      <navPoint id="np-ch2" playOrder="4">
        <navLabel><text>Chapter Two</text></navLabel><content src="ch2.xhtml"/>
      </navPoint>
    </navPoint>
    <navPoint id="np-after" playOrder="5">
      <navLabel><text>Afterword</text></navLabel><content src="after.xhtml"/>
    </navPoint>
  </navMap>
</ncx>''')
        else:
            epub.writestr('nav.xhtml', ('''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">
<head><title>Contents</title></head>
<body>
  <nav epub:type="toc" id="toc">
    <ol>
      <li><a href="part1.xhtml">Part One</a>
        <ol>
          <li><a href="ch1.xhtml">Chapter One</a>
            <ol>
              <li><a href="ch1.xhtml#late-section">Late Section</a></li>
            </ol>
          </li>
          <li><a href="ch2.xhtml">Chapter Two</a></li>
        </ol>
      </li>
      <li><a href="after.xhtml">Afterword</a></li>
    </ol>
  </nav>
</body>
</html>''').replace('href="', f'href="{pkg}'))

        epub.writestr(f'{pkg}part1.xhtml', doc('Part One', '  <h1>PART-ONE-OPENING</h1>\n'))
        epub.writestr(f'{pkg}ch1.xhtml', doc('Chapter One', (
            '  <h1 id="chapter-one">CHAPTER-ONE-OPENING</h1>\n' + filler +
            '  <h2 id="late-section">LATE-SECTION-HEADING</h2>\n'
            '  <p>The late section of chapter one.</p>\n')))
        epub.writestr(f'{pkg}ch2.xhtml', doc('Chapter Two', '  <h1>CHAPTER-TWO-OPENING</h1>\n'))
        epub.writestr(f'{pkg}after.xhtml', doc('Afterword', '  <h1>AFTERWORD-OPENING</h1>\n'))

    size = output_path.stat().st_size
    print(f"  ✓ Created ({size:,} bytes)")


def main():
    """Main entry point."""
    print("=" * 70)
    print("CWA Synthetic Test File Generator")
    print("Creating minimal and edge-case test files")
    print("=" * 70)
    
    # Get output directory
    script_dir = Path(__file__).parent
    output_dir = script_dir / "sample_books"
    output_dir.mkdir(exist_ok=True)
    
    print(f"\n📂 Output directory: {output_dir}\n")
    
    # Generate all synthetic files
    files_created = []
    
    try:
        # 1. Minimal valid EPUB (smallest possible)
        path = output_dir / "test_minimal_valid.epub"
        create_minimal_epub(path)
        files_created.append(path)
        
        # 2. Corrupted EPUB (looks like ZIP but isn't)
        path = output_dir / "test_corrupted.epub"
        create_corrupted_epub(path)
        files_created.append(path)
        
        # 3. Empty file (0 bytes)
        path = output_dir / "test_empty.epub"
        create_empty_file(path)
        files_created.append(path)
        
        # 4. Huge filename (tests truncation)
        create_huge_filename_epub(output_dir)
        # Files created inside function
        
        # 5. Special characters in filename
        create_special_chars_epub(output_dir)
        # May fail on some filesystems
        
        # 6. International/unicode characters (German, French, Spanish, Polish, etc.)
        create_international_chars_epub(output_dir)
        # Critical for international users
        
        # 7. Missing mimetype (invalid EPUB)
        path = output_dir / "test_no_mimetype.epub"
        create_missing_mimetype_epub(path)
        files_created.append(path)
        
        # 8. Rich metadata (for parsing tests)
        path = output_dir / "test_rich_metadata.epub"
        create_epub_with_metadata(path)
        files_created.append(path)

        # 9. Right-to-left spine (#1303 — RTL page-turn direction)
        path = output_dir / "test_rtl_vertical.epub"
        create_rtl_epub(path)
        files_created.append(path)

        # 10. Left-to-right control for the same test (#1303)
        path = output_dir / "test_ltr_horizontal.epub"
        create_ltr_epub(path)
        files_created.append(path)

        # 11. In-book links: noteref markers, cross-document and external links
        path = output_dir / "test_noteref_links.epub"
        create_noteref_epub(path)
        files_created.append(path)

        # 11b. Notes pages away from their markers, files in a subfolder (#2607)
        path = output_dir / "test_long_footnotes.epub"
        create_footnotes_epub(path)
        files_created.append(path)

        # 12. Multi-level table of contents, EPUB 3 nav and EPUB 2 NCX (#2253)
        path = output_dir / "test_nested_toc.epub"
        create_nested_toc_epub(path)
        files_created.append(path)
        path = output_dir / "test_nested_toc_ncx.epub"
        create_nested_toc_epub(path, ncx_only=True)
        files_created.append(path)
        path = output_dir / "test_nested_toc_nav_outside.epub"
        create_nested_toc_epub(path, nav_outside_package=True)
        files_created.append(path)

    except Exception as e:
        print(f"\n❌ Error creating files: {e}")
        return 1
    
    # Summary
    print("\n" + "=" * 70)
    print("📊 Generation Summary")
    print("=" * 70)
    
    all_files = sorted(output_dir.glob("test_*.epub")) + sorted(output_dir.glob("test_*.txt"))
    print(f"✓ Created {len(all_files)} synthetic test files:\n")
    
    total_size = 0
    for f in all_files:
        size = f.stat().st_size
        total_size += size
        print(f"  - {f.name:<60} {size:>10,} bytes")
    
    print(f"\n💾 Total size: {total_size:,} bytes ({total_size / 1024:.2f} KB)")
    
    print("\n✅ Generation complete!")
    print("\nThese files can be used in tests:")
    print("  - test_minimal_valid.epub        → Fast positive tests")
    print("  - test_corrupted.epub            → Error handling tests")
    print("  - test_empty.epub                → Edge case tests")
    print("  - test_international_*.epub      → Unicode/international chars")
    print("  - test_rich_metadata.epub        → Metadata parsing tests")
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
