/* global $, calibre, EPUBJS, ePubReader */

var reader;

(function() {
    "use strict";

    EPUBJS.filePath = calibre.filePath;
    EPUBJS.cssPath = calibre.cssPath;

    window.reader = reader = ePubReader(calibre.bookArchiveUrl || calibre.bookUrl, {
        // The bundled reader saves its own position on unload when restore is on.
        restore: !calibre.lookupMode,
        bookmarks: calibre.bookmark ? [calibre.bookmark] : []
    });

    if (reader && reader.rendition && reader.rendition.hooks && reader.rendition.hooks.content
        && typeof reader.rendition.hooks.content.register === 'function' && calibre.customFontFaces) {
        reader.rendition.hooks.content.register(function(contents) {
            try {
                contents.addStylesheetCss(calibre.customFontFaces, 'cwa-custom-font-faces');
            } catch (e) {
                // Some content types don't support stylesheet injection; that
                // one piece of content just keeps its fallback font.
            }
        });
    }

    /*
     * epub.js cuts text into words at spaces only and measures the exact
     * character a saved place points at. Where the book's file breaks its
     * lines, a page's first word is saved as the line break before it, which is
     * drawn at the end of the previous page, so the book reopened a page early.
     * Cut at any white space, and measure the first character that is not.
     * The new reader has the same in frontend/src/lib/reader/epubPlaces.ts.
     */
    function keepPlacesOnTheirPage(contents) {
        var proto = Object.getPrototypeOf(contents);
        var locationOf = proto.locationOf;
        if (typeof locationOf === 'function' && !proto.cwngPlaces) {
            proto.cwngPlaces = true;
            proto.locationOf = function (target, ignoreClass) {
                try {
                    var place = /^epubcfi\(/.test(target) && this.range(target, ignoreClass);
                    var node = place && place.startContainer;
                    if (node && node.nodeType === 3) {
                        var skipped = node.data.slice(place.startOffset).search(/\S/);
                        if (skipped >= 0) {
                            var at = place.startOffset + skipped;
                            var character = this.document.createRange();
                            character.setStart(node, at);
                            character.setEnd(node, at + (/[\uD800-\uDBFF]/.test(node.data[at]) ? 2 : 1));
                            var box = character.getBoundingClientRect();
                            if (box.width || box.height) { return { left: box.left, top: box.top }; }
                        }
                    }
                } catch (e) { /* epub.js has its own answer for a place it can't find */ }
                return locationOf.call(this, target, ignoreClass);
            };
        }
        var mapping = reader.rendition.manager && reader.rendition.manager.mapping;
        var words = mapping && Object.getPrototypeOf(mapping);
        if (words && typeof words.splitTextNodeIntoRanges === 'function' && !words.cwngPlaces) {
            words.cwngPlaces = true;
            var split = words.splitTextNodeIntoRanges;
            words.splitTextNodeIntoRanges = function (node) {
                var ranges = [], word, find = /\S+/g;
                while (node.nodeType === 3 && (word = find.exec(node.data))) {
                    var range = node.ownerDocument.createRange();
                    range.setStart(node, word.index);
                    range.setEnd(node, find.lastIndex);
                    ranges.push(range);
                }
                return ranges.length ? ranges : split.apply(this, arguments);
            };
        }
    }
    if (reader && reader.rendition && reader.rendition.hooks && reader.rendition.hooks.content) {
        reader.rendition.hooks.content.register(keepPlacesOnTheirPage);
    }

    function showReaderError(message, error) {
        try {
            console.error(message, error || "");
        } catch (e) {}
        var loader = document.getElementById("loader");
        if (loader) {
            loader.style.display = "none";
        }
        var viewer = document.getElementById("viewer");
        if (viewer) {
            viewer.innerHTML = "<div class=\"reader-error\">" + message + "</div>";
        }
    }

    if (reader && reader.book && typeof reader.book.on === 'function') {
        reader.book.on("openFailed", function(error) {
            showReaderError("Failed to open this EPUB. It may be corrupted or DRM-protected.", error);
        });
        reader.book.on("error", function(error) {
            showReaderError("An error occurred while loading this EPUB.", error);
        });
    }

    if (reader && reader.rendition && typeof reader.rendition.on === 'function') {
        reader.rendition.on("displayerror", function(error) {
            showReaderError("Unable to display this EPUB content.", error);
        });
        reader.rendition.on("loaderror", function(error) {
            showReaderError("Unable to load this EPUB resource.", error);
        });
    }

    /*
     * Land where a jump was aimed. epub.js finds the place inside a chapter it
     * has just loaded before the reader's own text size is applied, so a note,
     * contents entry, highlight or saved position came out pages too early at
     * any size but 100%. By the time display() resolves the size is in place,
     * and the same call again finds the right page.
     */
    if (reader && reader.rendition && typeof reader.rendition.display === 'function') {
        var displayOnce = reader.rendition.display;
        var displayCalls = 0;
        reader.rendition.display = function (target) {
            var rendition = this;
            var call = ++displayCalls;
            var shown = displayOnce.apply(rendition, arguments);
            if (typeof target !== 'string' || !/#|^epubcfi\(/.test(target) ||
                !shown || typeof shown.then !== 'function') { return shown; }
            return shown.then(function (section) {
                return call === displayCalls ? displayOnce.call(rendition, target) : section;
            });
        };
    }

    Object.keys(themes).forEach(function (theme) {
        reader.rendition.themes.register(theme, themes[theme].css_path);
    });

    // Custom fonts are served from immutable, same-origin URLs. epub.js renders
    // each chapter in its own document, so install the validated faces into every
    // newly rendered content document before applying a saved custom family.
    function installUploadedFontFaces(contents) {
        var doc = contents && contents.document;
        if (!doc || doc.getElementById('cwng-reader-font-faces')) { return; }
        var rules = (calibre.readerFonts || []).filter(function (font) {
            return !font.builtin && font.url && /^CWNGUpload_[a-f0-9]{32}$/.test(font.family) &&
                ['woff', 'woff2', 'truetype', 'opentype'].indexOf(font.format) >= 0;
        }).map(function (font) {
            return '@font-face{font-family:' + font.family + ';font-style:normal;font-weight:normal;' +
                'font-display:swap;src:url(' + JSON.stringify(font.url) + ") format('" + font.format + "');}";
        }).join('');
        if (!rules) { return; }
        var style = doc.createElement('style');
        style.id = 'cwng-reader-font-faces';
        style.textContent = rules;
        (doc.head || doc.documentElement).appendChild(style);
    }
    reader.rendition.on('rendered', function () {
        try { (reader.rendition.getContents() || []).forEach(installUploadedFontFaces); }
        catch (e) { /* content can be unavailable while epub.js changes sections */ }
    });

    if (calibre.useBookmarks) {
        reader.on("reader:bookmarked", updateBookmark.bind(reader, "add"));
        reader.on("reader:unbookmarked", updateBookmark.bind(reader, "remove"));
    } else {
        $("#bookmark, #show-Bookmarks").remove();
    }

    // Page navigation by touch: tap the left or right half of the screen to
    // turn pages (split down the centre), or swipe left/right. A movement
    // threshold separates a tap from a swipe, so a stray jitter no longer turns
    // the page, and an active text selection (the highlight gesture) never
    // turns the page. Desktop arrow buttons + keyboard nav are handled by the
    // reader library; this layer adds the touch affordances.
    var TAP_SLOP_PX = 10;     // movement at or under this counts as a tap
    var SWIPE_MIN_PX = 40;    // horizontal travel over this counts as a swipe
    var TAP_MAX_MS = 300;     // a longer press is a long-press/selection, not a tap
    var touchStartX = 0, touchStartY = 0, touchStartT = 0;

    // True when the rendered content holds a non-empty selection — used to
    // suppress page turns while the reader is selecting text to highlight.
    function readerHasSelection() {
        try {
            var contents = reader.rendition.getContents() || [];
            for (var i = 0; i < contents.length; i++) {
                var win = contents[i] && contents[i].window;
                var sel = win && win.getSelection && win.getSelection();
                if (sel && String(sel).length > 0) {
                    return true;
                }
            }
        } catch (e) { /* contents unavailable mid-transition — treat as no selection */ }
        return false;
    }

    function readerIsRtl() {
        try {
            return reader.book.package.metadata.direction === "rtl";
        } catch (e) {
            return false;
        }
    }

    // Adjustable text margin: set the epub content's side padding via the
    // rendition theme (re-applied on every section), so the reader can cut or
    // widen the side whitespace. 0 = full-width text. Exposed on window so the
    // settings-modal slider in read.html can call it.
    window.applyReaderMargin = function (px) {
        if (!reader || !reader.rendition || !reader.rendition.themes) {
            return;
        }
        var val = parseInt(px, 10);
        if (isNaN(val)) { return; }
        try {
            reader.rendition.themes.override('padding-left', val + 'px', true);
            reader.rendition.themes.override('padding-right', val + 'px', true);
        } catch (e) { /* themes not ready yet */ }
    };

    // Shared line-height preference. Apply through the rendition theme so the
    // value follows every spine section, matching the SPA reader contract.
    window.applyReaderLineHeight = function (percent) {
        if (!reader || !reader.rendition || !reader.rendition.themes) {
            return;
        }
        var val = parseInt(percent, 10);
        if (isNaN(val)) { return; }
        try {
            reader.rendition.themes.override('line-height', String(val / 100), true);
        } catch (e) { /* themes not ready yet */ }
    };

    // Suppress the native long-press / right-click context menu inside the
    // reader so the in-app highlight popup is the affordance. Text stays
    // selectable (highlighting needs it); we only swallow `contextmenu` and the
    // iOS long-press callout. NOTE: iOS Safari's text-selection edit menu
    // (Copy / Look Up / Share, shown AFTER a selection) cannot be suppressed via
    // web APIs without disabling selection, so the custom popup coexists with it
    // there. See notes/2026-06-17-reader-native-menu-DESIGN.md.
    // Walk up from an event target to decide whether it is (or sits inside) an
    // image / media element. EPUB images come as HTML <img>, SVG <image> wrapped
    // in <svg>, <picture>, or embedded <canvas>/<video>/<audio>.
    function isReaderMediaTarget(node) {
        while (node && node.nodeType === 1) {
            var name = (node.localName || node.tagName || '').toLowerCase();
            if (name === 'img' || name === 'image' || name === 'picture' ||
                name === 'svg' || name === 'canvas' || name === 'video' ||
                name === 'audio') {
                return true;
            }
            node = node.parentNode;
        }
        return false;
    }
    function suppressMenuOnContents(contents) {
        var doc = contents && contents.document;
        if (!doc || doc.__cwaMenuSuppressed) { return; }
        doc.__cwaMenuSuppressed = true;
        doc.addEventListener('contextmenu', function (ev) {
            // fork #502: keep the browser's native context menu on images/media
            // so readers can "Save image as"; suppress it on text so the in-app
            // highlight popup stays the affordance.
            if (isReaderMediaTarget(ev.target)) { return; }
            ev.preventDefault();
        }, false);
        // fork #502: the global -webkit-touch-callout:none (set so a text
        // long-press opens the highlight popup, not the OS callout) also kills the
        // iOS long-press "Save Image" affordance. Re-enable the callout on media.
        try {
            var st = doc.createElement('style');
            st.textContent = 'img,image,picture,svg,canvas,video,audio' +
                '{-webkit-touch-callout:default !important;}';
            (doc.head || doc.documentElement).appendChild(st);
        } catch (e) { /* head not ready */ }
    }
    window.suppressReaderNativeMenu = function () {
        if (!reader || !reader.rendition) { return; }
        try {
            // Kill the iOS long-press callout for links/images across all sections.
            reader.rendition.themes.override('-webkit-touch-callout', 'none', true);
        } catch (e) { /* themes not ready yet */ }
        var list = [];
        try { list = reader.rendition.getContents() || []; } catch (e) { list = []; }
        list.forEach(suppressMenuOnContents);
    };
    if (reader && reader.rendition && typeof reader.rendition.on === 'function') {
        // Re-apply on every section render (epub.js swaps the iframe document).
        reader.rendition.on('rendered', function () { window.suppressReaderNativeMenu(); });
    }

    /*
     * In-book links: keep them inside the reader.
     *
     * epub.js renders each section into an iframe sandboxed `allow-same-origin`
     * with no `allow-scripts`, and its own interception is `link.onclick = …`.
     * MEASURED 2026-09-12: WebKit (desktop Safari and iOS-class touch alike)
     * dispatches NO DOM events into a scripting-disabled document while still
     * performing the link's native activation, so that onclick never runs and
     * the content frame navigates to `origin + <section path>#id` — a URL this
     * server does not serve, which filled the reader with a page of the app.
     *
     * Two layers, in this order:
     *   1. `target="_blank"`. This sandbox has no `allow-popups`, so the browser
     *      refuses the activation outright. MEASURED: WebKit then stays put.
     *   2. A capture-phase click listener (addEventListener, never onclick) for
     *      the engines that do deliver a click — it routes the link through the
     *      rendition instead, which is what a reader expects a footnote to do.
     *
     * Neither makes a link work in Safari; syncLinkHits below does that.
     */
    function readerAnchorFrom(node) {
        while (node && node.nodeType === 1) {
            if ((node.localName || node.tagName || '').toLowerCase() === 'a' &&
                node.hasAttribute('href')) {
                return node;
            }
            node = node.parentNode;
        }
        return null;
    }
    function interceptReaderLinks(contents) {
        var doc = contents && contents.document;
        if (!doc || doc.__cwaLinksIntercepted) { return; }
        doc.__cwaLinksIntercepted = true;
        var links = doc.querySelectorAll('a[href]');
        for (var i = 0; i < links.length; i++) {
            links[i].setAttribute('target', '_blank');
        }
        doc.addEventListener('click', function (ev) {
            var anchor = readerAnchorFrom(ev.target);
            if (!anchor) { return; }
            ev.preventDefault();
            ev.stopPropagation();
            followReaderLink(anchor);
        }, true);
    }
    function followReaderLink(anchor) {
        var raw = (anchor.getAttribute('href') || '').trim();
        var scheme = /^([a-z][a-z0-9+.-]*):/i.exec(raw);
        if (scheme) {
            // Only web and contact schemes leave; javascript:/data: never do.
            if (/^(https?|mailto|tel|sms)$/i.test(scheme[1])) {
                window.open(raw, '_blank', 'noopener,noreferrer');
            }
            return;
        }
        try {
            var resolved = new URL(anchor.href);
            var documentOnly = reader.book.path.relative(resolved.pathname);
            reader.rendition.display(documentOnly + (resolved.hash || ''))["catch"](function () {
                reader.rendition.display(documentOnly);
            });
        } catch (e) { /* an unresolvable link simply does nothing */ }
    }

    /*
     * Safari never delivers the click above, so on its own that listener leaves
     * every footnote dead there. Activation is therefore also taken in THIS
     * document: an invisible button sits over each link on the visible page.
     * The new reader does the same (syncLinkHits in frontend/src/pages/Reader.tsx).
     */
    var LINK_HIT_MIN_PX = 24;
    var linkLayer = null;
    var linkTimers = [];
    function syncLinkHits() {
        var viewer = document.getElementById('viewer');
        if (!viewer) { return; }
        if (!linkLayer || linkLayer.parentNode !== viewer) {
            linkLayer = document.createElement('div');
            linkLayer.id = 'reader-link-hits';
            viewer.appendChild(linkLayer);
        }
        var page = viewer.getBoundingClientRect();
        var hits = document.createDocumentFragment();
        var list = [];
        try { list = reader.rendition.getContents() || []; } catch (e) { list = []; }
        list.forEach(function (contents) {
            var doc = contents && contents.document;
            var frame = doc && doc.defaultView && doc.defaultView.frameElement;
            if (!frame) { return; }
            var origin = frame.getBoundingClientRect();
            Array.prototype.forEach.call(doc.querySelectorAll('a[href]'), function (anchor) {
                Array.prototype.forEach.call(anchor.getClientRects(), function (rect) {
                    var left = origin.left + rect.left - page.left;
                    var top = origin.top + rect.top - page.top;
                    // The frame holds the whole chapter in columns, so most
                    // links are on another page. Those get no button.
                    if (rect.width <= 0 || rect.height <= 0 ||
                        left + rect.width <= 0 || left >= page.width ||
                        top + rect.height <= 0 || top >= page.height) { return; }
                    var padX = Math.max(0, (LINK_HIT_MIN_PX - rect.width) / 2);
                    var padY = Math.max(0, (LINK_HIT_MIN_PX - rect.height) / 2);
                    var hit = document.createElement('button');
                    hit.type = 'button';
                    hit.className = 'reader-link-hit';
                    hit.setAttribute('aria-label',
                        (anchor.textContent || '').replace(/\s+/g, ' ').trim() ||
                        anchor.getAttribute('title') || anchor.getAttribute('href'));
                    hit.style.left = (left - padX) + 'px';
                    hit.style.top = (top - padY) + 'px';
                    hit.style.width = (rect.width + padX * 2) + 'px';
                    hit.style.height = (rect.height + padY * 2) + 'px';
                    hit.addEventListener('click', function () { followReaderLink(anchor); });
                    hits.appendChild(hit);
                });
            });
        });
        linkLayer.textContent = '';
        linkLayer.appendChild(hits);
    }
    // The page settles over a few frames after a turn or a type change (late
    // fonts and images move it again), so measure a few times, not once. The
    // old buttons go first: they would sit over the wrong words.
    function scheduleLinkSync() {
        linkTimers.forEach(clearTimeout);
        if (linkLayer) { linkLayer.textContent = ''; }
        linkTimers = [30, 200, 600, 1500].map(function (delay) {
            return setTimeout(syncLinkHits, delay);
        });
    }
    if (reader && reader.rendition && typeof reader.rendition.on === 'function') {
        reader.rendition.on('rendered', function () {
            var list = [];
            try { list = reader.rendition.getContents() || []; } catch (e) { list = []; }
            list.forEach(interceptReaderLinks);
        });
        ['rendered', 'relocated', 'resized'].forEach(function (name) {
            reader.rendition.on(name, scheduleLinkSync);
        });
        window.addEventListener('resize', scheduleLinkSync);
        // Turning a page scrolls epub.js's container; scroll events don't bubble.
        document.getElementById('viewer').addEventListener('scroll', scheduleLinkSync, true);
        // Font, size, margin, line height and spread all move the words.
        var settingsModal = document.getElementById('settings-modal');
        ['input', 'change', 'click'].forEach(function (name) {
            if (settingsModal) { settingsModal.addEventListener(name, scheduleLinkSync); }
        });
    }

    if (reader && reader.rendition) {
        reader.rendition.on('touchstart', function(event) {
            var t = event.changedTouches[0];
            touchStartX = t.screenX;
            touchStartY = t.screenY;
            touchStartT = Date.now();
        });
        reader.rendition.on('touchend', function(event) {
            var t = event.changedTouches[0];
            var dx = t.screenX - touchStartX;
            var dy = t.screenY - touchStartY;
            var adx = Math.abs(dx), ady = Math.abs(dy);
            var dt = Date.now() - touchStartT;
            var rtl = readerIsRtl();

            // Never turn the page while text is selected (highlight gesture).
            if (readerHasSelection()) {
                return;
            }

            // A tap on a link is a link activation, not a page turn. Without
            // this, tapping a footnote marker in the right half of the screen
            // also advanced the page underneath the note.
            if (readerAnchorFrom(event.target)) {
                return;
            }

            // Swipe: dominant horizontal movement past the threshold.
            if (adx > SWIPE_MIN_PX && adx > ady) {
                if (dx > 0) {                       // swiped right
                    rtl ? reader.rendition.next() : reader.rendition.prev();
                } else {                            // swiped left
                    rtl ? reader.rendition.prev() : reader.rendition.next();
                }
                return;
            }

            // Tap: little movement, short press → turn by which half was tapped,
            // split down the centre of the viewport.
            if (adx <= TAP_SLOP_PX && ady <= TAP_SLOP_PX && dt <= TAP_MAX_MS) {
                var viewportWidth = window.innerWidth || document.documentElement.clientWidth || 1;
                var tappedLeftHalf = t.screenX < (viewportWidth / 2);
                if (tappedLeftHalf) {
                    rtl ? reader.rendition.next() : reader.rendition.prev();
                } else {
                    rtl ? reader.rendition.prev() : reader.rendition.next();
                }
            }
        });
    }

    /**
     * @param {string} action - Add or remove bookmark
     * @param {string|int} location - Location or zero
     */
    function updateBookmark(action, location) {
        // Lookup mode keeps reader navigation local to this tab. Existing
        // positions still load, but adding/removing a bookmark cannot persist.
        if (calibre.lookupMode) return;
        // Remove other bookmarks (there can only be one)
        if (action === "add") {
            this.settings.bookmarks.filter(function (bookmark) {
                return bookmark && bookmark !== location;
            }).map(function (bookmark) {
                this.removeBookmark(bookmark);
            }.bind(this));
        }

        var csrftoken = $("input[name='csrf_token']").val();

        // Save to database
        $.ajax(calibre.bookmarkUrl, {
            method: "post",
            data: { bookmark: location || "" },
            headers: { "X-CSRFToken": csrftoken }
        }).fail(function (xhr, status, error) {
            alert(error);
        });
    }

    // Restore all settings after DOM and reader are ready
    document.addEventListener("DOMContentLoaded", function() {
        // Declare reflowBox once and reuse
        var reflowBox = document.getElementById('sidebarReflow');
        if (reflowBox && reader && reader.settings) {
            reader.settings.sidebarReflow = reflowBox.checked;
            // Trigger resize after first render to avoid calling resize too early
            if (reader.rendition && typeof reader.rendition.on === 'function') {
                let resizedOnce = false;
                reader.rendition.on('rendered', function() {
                    if (resizedOnce) {
                        return;
                    }
                    resizedOnce = true;
                    if (reader && reader.rendition && typeof reader.rendition.resize === 'function') {
                        try {
                            reader.rendition.resize();
                        } catch (e) {
                            // Avoid breaking the reader when resize isn't available
                        }
                    }
                });
            }
        }
        // Ensure reflow logic is always applied if the class is present
        setTimeout(function() {
            if (reflowBox && document.body.classList.contains('reflow-enabled')) {
                // Trigger change event to re-apply reflow logic
                reflowBox.dispatchEvent(new Event('change', { bubbles: true }));
            }
        }, 0);
        // Theme
        const theme = ReaderSettings.get("theme", "lightTheme");
        if (typeof selectTheme === 'function') selectTheme(theme);

        // Font size
        let savedFontSize = ReaderSettings.get("fontSize", null);
        let fontSizeFader = document.getElementById('fontSizeFader');
        if (savedFontSize && fontSizeFader && reader && reader.rendition && reader.rendition.themes) {
            fontSizeFader.value = savedFontSize;
            reader.rendition.themes.fontSize(`${savedFontSize}%`);
        }

        // Font
        let fontMap = {
            'default': '',
            'Literata': '"Literata", serif',
            'Yahei': '"Microsoft YaHei", sans-serif',
            'SimSun': 'SimSun, serif',
            'KaiTi': 'KaiTi, serif',
            'Arial': 'Arial, Helvetica, sans-serif'
        };
        let savedFont = ReaderSettings.get("font", null);
        if (savedFont && typeof selectFont === 'function') {
            selectFont(savedFont);
            let fontValue = fontMap[savedFont] || '';
            if (savedFont !== 'default' && fontValue && reader && reader.rendition && reader.rendition.themes) {
                reader.rendition.themes.font(fontValue);
            }
        }

        // Spread
        let savedSpread = ReaderSettings.get("spread", null);
        if (savedSpread && typeof spread === 'function') {
            spread(savedSpread);
        }

        // Text margin (side whitespace) — applied as content padding via the
        // rendition theme so it survives chapter changes and is independent of
        // the viewer container CSS.
        let savedMargin = ReaderSettings.get("margin", null);
        if (savedMargin !== null && typeof window.applyReaderMargin === 'function') {
            window.applyReaderMargin(savedMargin);
        }

        // Line height is shared with the SPA reader.
        let savedLineHeight = ReaderSettings.get("lineHeight", null);
        if (savedLineHeight !== null && typeof window.applyReaderLineHeight === 'function') {
            window.applyReaderLineHeight(savedLineHeight);
        }

        // Reflow
        // Use the reflowBox declared earlier in this handler
        var savedReflow = ReaderSettings.get("reflow", null);
        function applyReflow(enabled) {
            if (reader && reader.rendition && typeof reader.rendition.reflow === 'function') {
                reader.rendition.reflow(enabled);
            } else {
                document.body.classList.toggle('reflow-enabled', enabled);
            }
        }
        if (reflowBox) {
            if (savedReflow !== null) {
                reflowBox.checked = savedReflow === true || savedReflow === 'true';
                applyReflow(reflowBox.checked);
            }
            reflowBox.addEventListener("change", function() {
                ReaderSettings.set("reflow", this.checked);
                applyReflow(this.checked);
            });
        }
    });
})();
