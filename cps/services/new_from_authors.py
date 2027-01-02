# SPDX-License-Identifier: GPL-3.0-or-later
"""Weekly Open Library search for works by authors already on the shelves."""
from collections import OrderedDict, defaultdict
from datetime import datetime, timedelta, timezone
import re
from threading import Lock
import time
import unicodedata
from urllib.parse import urlsplit

import requests

HEADERS = {"User-Agent": "Calibre-Web-NextGen (library software)"}
FIELDS = "key,title,author_name,first_publish_year,language,edition_count,cover_i,editions,editions.title"
NOBODY = ("unknown", "various", "various authors", "anonymous", "unbekannt", "inconnu", "desconocido", "anonym", "anonyme", "anónimo")
JUNK = re.compile(
    r"\b(untitled|large print|box(ed)? set|omnibus|collection|collector|deluxe|anniversary|edition|"
    r"edición|gift|illustrated|reissue|pop-up|summary|study guide|workbook|calendar|journal|coloring|"
    r"books? \d|best of|sampler|novels?\b.*\bset|press)\b", re.I)


def normal(text):
    folded = unicodedata.normalize("NFKD", text.casefold())
    return re.sub(r"[\W_]+", " ", "".join(c for c in folded if not unicodedata.combining(c))).strip()


def same_author(left, right):
    a, b = normal(left).split(), normal(right).split()
    if len(a) > len(b):
        a, b = b, a
    return bool(a) and (a == b or (len(a) == 2 and len(b) > 2 and a == [b[0], b[-1]]))


def title_forms(title):
    bare = re.sub(r":\s*a novel\s*$", "", title, flags=re.I)
    return {normal(bare), normal(re.sub(r"^the\s+", "", bare, flags=re.I))} - {""}


def owned_titles(rows):
    titles = defaultdict(set)
    for name, title in rows:
        # "Threshing Day: Empyrean 4" and "Threshing Day (Empyrean)" are owned as "Threshing Day".
        for form in title_forms(re.split(r": | \(", title)[0]):
            titles[form].add(name.replace("|", ","))
        for start in [0] + [m.end() for m in re.finditer(r"(?: - |: )", title)]:
            for form in title_forms(title[start:]):
                titles[form].add(name.replace("|", ","))
    return titles


def owned(titles, author, title):
    return any(same_author(author, name) for form in title_forms(title) for name in titles.get(form, ()))


_generation = 0
TRIES = 5


class Search:
    def __init__(self, deadline=None):
        self.deadline = deadline
        self.next_request = 0
        self.generation = _generation

    def request(self, params, path="search"):
        # A big library asks hundreds of times, so sit out a short outage (two and a half minutes).
        tries = 2 if self.deadline else TRIES
        for attempt in range(tries):
            time.sleep(max(0, self.next_request - time.monotonic()))
            if not self.deadline and self.generation != _generation:
                raise RuntimeError("Lookup disabled")
            timeout = self.deadline - time.monotonic() if self.deadline else 30
            if timeout <= 0:
                raise TimeoutError()
            self.next_request = time.monotonic() + 1
            try:
                response = requests.get(f"https://openlibrary.org/{path}.json", headers=HEADERS,
                                        timeout=timeout, params=params, allow_redirects=False)
            except (requests.ConnectionError, requests.Timeout):
                if attempt == tries - 1:
                    raise
            else:
                if response.status_code not in (429, 500, 502, 503, 504) or attempt == tries - 1:
                    response.raise_for_status()
                    return response.json()
            if not self.deadline:
                time.sleep(5 * (attempt + 1) ** 2)

    def pages(self, query, fields=FIELDS):
        offset = 0
        while True:
            data = self.request({"q": query, "fields": fields, "limit": 100, "offset": offset})
            yield from data["docs"]
            offset += len(data["docs"])
            if offset >= min(data["numFound"], 2000):
                return
            if not data["docs"]:
                raise ValueError("Incomplete Open Library search")

    def earlier(self, author, title, year):
        query = f'author:"{quote(author)}" title:"{quote(title)}" first_publish_year:[1000 TO {year - 1}]'
        return any(normal(doc["title"]) == normal(title) for doc in self.pages(query, "title,first_publish_year"))


    def cover(self, doc):
        """Open Library's pick for a book can be a translation's cover. Its edition then has another title,
        and asking for the book by its own title names the edition that has it."""
        edition = next(iter(doc.get("editions", {}).get("docs", [])), None)
        if doc.get("cover_i") and edition and not normal(edition["title"]).startswith(normal(doc["title"])):
            found = self.request({"q": f'key:"{doc["key"]}" title:"{quote(doc["title"])}"', "limit": 1,
                                  "fields": "key,editions,editions.title,editions.cover_i"})["docs"]
            for other in found[0].get("editions", {}).get("docs", []) if found else []:
                if other.get("cover_i") and normal(other["title"]).startswith(normal(doc["title"])):
                    return other["cover_i"]
        return doc.get("cover_i")


def quote(value):
    return value.replace('"', '').replace("\\", "")


def eligible(doc):
    if JUNK.search(doc["title"]):
        return False
    codes = doc.get("language", [])
    return doc.get("edition_count", 0) > 1 or bool(codes and doc.get("cover_i"))


_cache_lock = Lock()
_searches = OrderedDict()
_pictures = OrderedDict()


def language_code(code):
    from ..isoLanguages import canonical_lang_code, get
    code = re.split("[-_]", code or "")[0].lower()
    try:
        return code if len(code) == 2 else get(part3=canonical_lang_code(code)).part1
    except (KeyError, AttributeError):
        return None


OMNIBUS = re.compile(r"\b(trilog\w*|tetralogy|quartet|complete (series|works|novels|stories)|award stories|\d+ books|\d+mx\w*)\b", re.I)
AND = {"and", "und", "et", "y", "e", "en"}


def _clean(title):
    title = re.sub(r"(?:\s*(?:\([^()]*\)|\[[^\]]*\]|\.|:\s*a novel))+$", "", title.strip(), flags=re.I)
    title = re.sub(r"\s+", " ", title)
    return title[:1].upper() + title[1:]


def _latin(title):
    return bool(re.search("[a-z]", normal(title)))


def _same_title(title):
    """"Die Heimkehr" and "Heimkehr" are one book."""
    return re.sub(r"^(the|an?|der|die|das|le|la|les|l|el|los|las|il|lo|gli|de|het|een|os?|as) (?=.)", "", normal(title))


def _works(author, language, deadline):
    """An author can have several records, and the full one can be under 村上春樹 instead of Haruki Murakami."""
    search = Search(deadline)
    people = search.request(dict(q=quote(author), sort="work_count desc", limit=20), "search/authors")["docs"]
    keys = [person["key"] for person in people if person.get("work_count") and any(
        same_author(author, name) for name in [person["name"], *(person.get("alternate_names") or [])])][:5]
    if not keys:
        return []
    found = search.request(dict(
        q=f'author_key:({" OR ".join(keys)})', sort="editions", limit=200, lang=language,
        fields=FIELDS + ",author_key,editions.language,editions.cover_i"))["docs"]
    works = []
    for doc in found:
        authors = doc.get("author_key", [])
        # A collection by many people is nobody's missing book.
        if not (set(authors[:1]) & set(keys) or len(authors) < 4 and set(authors[:2]) & set(keys)) or not eligible(doc):
            continue
        codes = {language_code(code) for code in doc.get("language", [])}
        edition = next(iter(doc.get("editions", {}).get("docs", [])), {})
        original, translated = _clean(doc["title"]), _clean(edition.get("title", ""))
        if (doc.get("edition_count", 0) < 2 or OMNIBUS.search(original) or OMNIBUS.search(translated)
                or f" {normal(author)} " in f" {normal(original)} "):
            continue
        local = bool(translated) and not JUNK.search(edition["title"]) and {
            language_code(code) for code in edition.get("language", [])} == {language}
        works.append(dict(key=doc["key"], editions=doc["edition_count"], codes=codes, original=original, translated=translated, local=local,
                          same=normal(original) == normal(translated), year=doc.get("first_publish_year"),
                          cover=doc.get("cover_i"), edition_cover=edition.get("cover_i")))
    # Without any work in this language, Open Library doesn't know better.
    works = [w for w in works if language in w["codes"]] or works
    solid = [w for w in works if w["editions"] > 2]
    return solid if len(solid) > 9 else works


def _candidates(author, language, deadline):
    works = _works(author, language, deadline)
    local = [w for w in works if w["local"]]
    # Who is mostly published under the original titles writes in this language: then "And Then There Were None", not "Ten Little Indians".
    native = sum(w["editions"] * (1 if w["same"] else -1) for w in local) > 0
    script = next((_latin(w["translated"]) for w in local), True)
    rows = []
    for w in works:
        translation = w["local"] and not native and not w["same"]
        if not w["local"] and _latin(w["original"]) != script:
            continue
        cover = w["edition_cover"] if translation or w["same"] else None
        rows.append((dict(work=w["key"], title=w["translated"] if translation else w["original"], year=w["year"],
                          cover_id=cover or w["cover"]), w["original"], w["translated"]))
    return rows


def _combined(title, known):
    words = normal(title).split()
    starts = {0}
    for end in range(1, len(words) + 1):
        if (words[end-1] in AND and end - 1 in starts - {0}
                or any((start or end < len(words)) and " ".join(words[start:end]) in known for start in starts)):
            starts.add(end)
    return len(words) in starts


def missing(author, language, titles):
    language = language_code(language) or "en"
    key = author, language
    with _cache_lock:
        entry = _searches.get(key)
    if not entry or entry[0] <= time.monotonic():
        deadline = time.monotonic() + 20
        rows = _candidates(author, language, deadline)
        if time.monotonic() >= deadline:
            raise TimeoutError()
        entry = time.monotonic() + 86400, rows, set()
        with _cache_lock:
            _searches[key] = entry
            _searches.move_to_end(key)
            if len(_searches) > 200:
                _searches.popitem(last=False)
    _, rows, covers = entry
    known = {title for title, names in titles.items() if any(same_author(author, n) for n in names)}
    have = {_same_title(title) for title in known}
    known.update(normal(t) for _, original, translated in rows for t in (original, translated) if t)
    books = {}
    for book, original, translated in rows:
        if have & {_same_title(t) for t in (original, translated, book["title"]) if t}:
            continue
        if _combined(original, known) or _combined(book["title"], known):
            continue
        books.setdefault(_same_title(book["title"]), book.copy())
        if len(books) == 40:
            break
    with _cache_lock:
        covers.update(b["cover_id"] for b in books.values() if b["cover_id"])
    return list(books.values())


def missing_cover(cover_id):
    with _cache_lock:
        now = time.monotonic()
        if not any(now < expires and cover_id in covers for expires, _, covers in _searches.values()):
            return None
        if cover_id in _pictures:
            _pictures.move_to_end(cover_id)
            return _pictures[cover_id]
    picture = fetch_cover(cover_id)
    if picture:
        with _cache_lock:
            _pictures[cover_id] = picture
            size = sum(len(body) for body, _ in _pictures.values())
            while len(_pictures) > 300 or size > 20 * 1024 * 1024:
                size -= len(_pictures.popitem(last=False)[1][0])
    return picture


def lookup(authors, languages, titles):
    """`languages`: for each author id, those the library has that author's books in."""
    today = datetime.now(timezone.utc)
    # Open Library knows only the year. After June, last year's books are no longer new.
    first = today.year - (today.month <= 6)
    search = Search()
    works = {}
    seen = defaultdict(set)
    for start in range(0, len(authors), 20):
        batch = authors[start:start + 20]
        names = " OR ".join(f'author:"{quote(name)}"' for _, name in batch)
        docs = search.pages(f"({names}) first_publish_year:[{first} TO {today.year + 1}]")
        for doc in sorted(docs, key=lambda item: item["first_publish_year"], reverse=True):
            if doc["key"] in works or not eligible(doc):
                continue
            title = doc["title"]
            for author_id, name in batch:
                if not any(same_author(name, n) for n in doc.get("author_name", [])):
                    continue
                if doc.get("language") and not languages[author_id].intersection(doc["language"]):
                    continue
                if len(seen[author_id]) >= 2 or normal(title) in seen[author_id]:
                    continue
                if owned(titles, name, title) or any(owned(titles, a, title) for a in doc["author_name"]):
                    break
                if search.earlier(name, title, doc["first_publish_year"]):
                    continue
                seen[author_id].add(normal(title))
                works[doc["key"]] = dict(work_key=doc["key"], author_id=author_id, author=name,
                                         title=title, year=doc["first_publish_year"], cover_id=search.cover(doc))
                break
    return sorted(works.values(), key=lambda row: -row["year"])


def book_rows(session):
    from .. import db
    return session.query(db.Authors.name, db.Books.title).select_from(db.Books).join(db.Books.authors)


def library_data():
    from .. import config, db
    from ..isoLanguages import ISO6392B_TO_T, get_lang3
    from sqlalchemy import func

    library = db.CalibreDB(expire_on_commit=False, init=True)
    with library.session as session:
        rows = (session.query(db.Authors.id, db.Authors.name).select_from(db.Books).join(db.Books.authors)
                .filter(func.lower(db.Authors.name).notin_(NOBODY))
                .group_by(db.Authors.id).order_by(func.count().desc(), db.Authors.id).limit(5000))
        authors = [(key, name.replace("|", ",")) for key, name in rows]
        by_author = defaultdict(set)
        for key, code in (session.query(db.Authors.id, db.Languages.lang_code).select_from(db.Books)
                          .join(db.Books.authors).join(db.Books.languages).distinct()):
            by_author[key].add(code)
            by_author[key].update(b for b, t in ISO6392B_TO_T.items() if t == code)
        # A book without a language tells nothing; neither does a library of them.
        everything = set().union(*by_author.values()) or {get_lang3(config.config_default_locale or "en")}
        languages = {key: by_author.get(key) or everything for key, _ in authors}
        return authors, languages, owned_titles(book_rows(session))


_running = Lock()
_switch = Lock()


def set_enabled(enabled):
    from .. import config, ub
    global _generation
    with _switch:
        config.save_fields(config_new_from_authors=enabled)
        if not enabled:
            _generation += 1
            with ub.owned_session() as session:
                session.query(ub.NewBook).delete()
                session.query(ub.NewBookLookup).delete()
                session.commit()


def due():
    from .. import ub
    with ub.owned_session() as session:
        state = session.get(ub.NewBookLookup, 1)
        if not state:
            return True
        interval = timedelta(days=1 if state.last_error else 7)
        return datetime.now(timezone.utc) >= state.last_run.replace(tzinfo=timezone.utc) + interval


def save(books, error):
    from .. import ub
    with ub.owned_session() as session:
        if not error:
            had = {key: dict(cover=cover, cover_type=kind) for key, cover, kind in session.query(
                ub.NewBook.work_key, ub.NewBook.cover, ub.NewBook.cover_type).filter(ub.NewBook.cover_type.isnot(None))}
            session.query(ub.NewBook).delete()
            session.add_all(ub.NewBook(**row, **had.get(row["work_key"], {})) for row in books)
        session.merge(ub.NewBookLookup(id=1, last_run=datetime.now(timezone.utc), last_error=error))
        session.commit()


COVERS = 100  # Nobody sees more than 24 books; this leaves room for readers who may see fewer authors.


def fetch_cover(cover_id):
    """(picture, type), or None when Open Library has none that we can show."""
    url = f"https://covers.openlibrary.org/b/id/{int(cover_id)}-M.jpg?default=false"
    # Pictures often come from an Internet Archive machine, two redirects away.
    for _ in range(4):
        with requests.get(url, headers=HEADERS, stream=True, timeout=30, allow_redirects=False) as response:
            if response.is_redirect:
                url = response.headers["Location"]
                target = urlsplit(url)
                if target.scheme != "https" or not f".{target.hostname}".endswith(".archive.org"):
                    return None
                continue
            if response.status_code == 404:
                return None
            response.raise_for_status()
            kind = response.headers.get("Content-Type", "").split(";")[0].lower()
            if kind not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
                return None
            body = b""
            for chunk in response.iter_content(32768):
                body += chunk
                if len(body) > 2 * 1024 * 1024:
                    return None
            return body, kind
    return None


def fill_covers(generation):
    """Fetch what is still missing. What fails is tried again an hour later."""
    from .. import ub
    with ub.owned_session() as session:
        first = session.query(ub.NewBook.id, ub.NewBook.cover_id, ub.NewBook.cover_type).order_by(
            ub.NewBook.year.desc(), ub.NewBook.id).limit(COVERS).all()
    for book_id, cover_id, kind in first:
        if not cover_id or kind:
            continue
        if generation != _generation:
            return
        try:
            picture = fetch_cover(cover_id)
        except requests.RequestException:
            continue
        values = dict(cover=picture[0], cover_type=picture[1]) if picture else dict(cover_id=None)
        with ub.owned_session() as session:
            session.query(ub.NewBook).filter_by(id=book_id).update(values)
            session.commit()
        time.sleep(1)


def refresh():
    from .. import config
    if not _running.acquire(blocking=False):
        return
    try:
        generation = _generation
        if not config.config_new_from_authors:
            return
        if due():
            look(generation)
        fill_covers(generation)
    finally:
        _running.release()


def look(generation):
    from .. import logger
    try:
        data = library_data()
        if generation != _generation:
            return
        books = lookup(*data)
        with _switch:
            if generation == _generation:
                save(books, None)
    except Exception as error:
        # Request exceptions may include library names in the URL.
        logger.create().warning("New book lookup failed (%s)", type(error).__name__)
        with _switch:
            if generation == _generation:
                save([], "Lookup failed. Will try again tomorrow.")


def looking():
    return _running.locked()
