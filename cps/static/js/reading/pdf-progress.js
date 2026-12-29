/* SPDX-License-Identifier: GPL-3.0-or-later
 *
 * Keeps the reader's page of a PDF in their account (#3315). pdf.js remembers
 * it by itself, but only in one browser. Both interfaces show this viewer, so
 * this covers both. The bookmark is the page number, counted from 1.
 */
(function () {
  'use strict';
  var data = document.currentScript.dataset;
  var saved = parseInt(data.bookmark, 10) || 0;
  // A link to a page or a search (#page=12) says where to open.
  var linked = window.location.hash.length > 1;
  var ready = false;
  var current = saved;
  var waiting = null;
  var timer = null;

  function send() {
    clearTimeout(timer);
    timer = null;
    if (!waiting) return;
    var body = new URLSearchParams(waiting);
    body.set('csrf_token', data.csrf);
    waiting = null;
    fetch(data.bookmarkUrl, { method: 'POST', credentials: 'same-origin', keepalive: true, body: body })
      .then(function (response) { if (!response.ok) throw new Error(String(response.status)); })
      .catch(function (error) { console.error('Could not save the page', error); });
  }

  function keep(app, page) {
    if (!ready || page === (current || 1) || !app.pagesCount) return;
    current = page;
    waiting = { bookmark: String(page), percentage: String((page / app.pagesCount) * 100) };
    if (!timer) timer = setTimeout(send, 800);
  }

  function rememberedPage(app) {
    try {
      var id = app.pdfDocument.fingerprints[0];
      var files = JSON.parse(localStorage.getItem('pdfjs.history')).files;
      return files.filter(function (file) { return file.fingerprint === id; })[0].page;
    } catch (_error) { return null; }
  }

  function attach() {
    var app = window.PDFViewerApplication;
    if (!app || !app.initializedPromise) { setTimeout(attach, 50); return; }
    app.initializedPromise.then(function () {
      app.eventBus.on('pagechanging', function (event) { keep(app, event.pageNumber); });
      // Opens on this page instead of the one pdf.js remembered in this browser.
      if (!linked && saved > 0) app.initialBookmark = 'page=' + saved;
      app.eventBus.on('documentloaded', function () {
        // The same page: pdf.js also knows the exact scroll position and zoom.
        if (!linked && saved > 0 && rememberedPage(app) === saved) app.initialBookmark = null;
      });
      app.eventBus.on('documentinit', function () {
        ready = true;
        // Following a link is not reading on: the place moves with the next page turn.
        if (linked) current = app.page;
        else keep(app, app.page);
      });
    });
  }

  window.addEventListener('pagehide', send);
  attach();
})();
