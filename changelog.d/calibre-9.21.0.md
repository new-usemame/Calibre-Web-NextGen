### Security

- **The bundled Calibre is now 9.21.0, up from 9.20.0.** Calibre fixed two bugs
  that a specially made book file could use to read files on the server: an
  EPUB whose cover points outside the book could pull in any JPEG the server can
  read, and a DOCX with linked pictures could copy local files into the
  converted book. A third fix is in the optional Calibre Content Server. If you
  import or convert books from places you don't fully trust, update soon.
