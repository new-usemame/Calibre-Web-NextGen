/* Opens the books kept on this device when the library can't be reached.
 *
 * The page registers it with the first kept book and removes it with the last
 * (frontend/src/lib/keptBooks.ts), so a browser without one never runs it. The
 * page alone fills the caches. This only asks the network first and hands out the
 * kept copy when there is no answer, so an upgrade of the server shows at once. */
const BOOKS = 'cwng-kept-books';
const APP = 'cwng-kept-app';
const HOME = new URL(self.registration.scope).pathname; // <prefix>/app
const PREFIX = HOME.replace(/\/app\/?$/, '');
const PATIENCE = 6000; // ms: a train's one bar of signal is no connection
const SHORT = 700; // ms, right after a wait that was in vain
let silentAt = 0;
const patience = () => (Date.now() - silentAt < 15000 ? SHORT : PATIENCE);

// What reading a book asks for. Everything else goes past untouched.
const READING = new RegExp('^' + PREFIX.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '/(?:'
  + 'api/v1/auth/me|api/v1/i18n/|api/v1/reader/|api/v1/books/\\d+(?:$|/(?:bookmark|page-bookmarks|reading-sources)$)'
  + '|annotations/\\d+/data\\.json$|show/\\d+/|cover/\\d+/|static/fonts/)');

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (event) => event.waitUntil(self.clients.claim()));

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin || request.headers.has('range')) return;
  if (request.mode === 'navigate') {
    if (url.pathname === HOME || url.pathname.startsWith(HOME + '/')) event.respondWith(shell(request));
  } else if (request.cache === 'reload') {
    // The page is fetching the copy to keep.
  } else if (url.pathname.startsWith(PREFIX + '/static/app/')) {
    event.respondWith(appFile(request));
  } else if (READING.test(url.pathname)) {
    event.respondWith(reading(event, url));
  }
});

/** The network's answer, or an error when the library behind it can't be reached. */
async function ask(request, limit) {
  let timer;
  try {
    const answer = await Promise.race([fetch(request), new Promise((_, reject) => {
      if (limit) timer = setTimeout(() => { silentAt = Date.now(); reject(new TypeError('No answer in time')); }, limit);
    })]);
    // A proxy speaking for a server that is off or out of reach.
    if ([502, 503, 504].includes(answer.status) || (answer.status >= 520 && answer.status <= 530)) {
      throw Object.assign(new TypeError('Not reachable'), { answer });
    }
    silentAt = 0;
    return answer;
  } finally { clearTimeout(timer); }
}

async function shell(request) {
  const kept = await caches.match(HOME, { cacheName: APP });
  try { return await ask(request, kept && patience()); }
  catch (error) { return kept || error.answer || Promise.reject(error); }
}

async function appFile(request) {
  // Named by their content: a kept one can't be out of date.
  return (await caches.match(request.url, { cacheName: APP, ignoreVary: true })) || fetch(request);
}

async function reading(event, url) {
  const { request } = event;
  // Not caches.open(): that would bring the store back after signing out emptied it.
  const cover = url.pathname.startsWith(PREFIX + '/cover/');
  const key = cover ? url.pathname.replace(/(\/cover\/\d+)\/.*/, '$1/kept') : request.url;
  const find = () => caches.match(key, { cacheName: BOOKS, ignoreVary: true });
  const kept = await find();
  if (!kept) return fetch(request);
  if (url.pathname.startsWith(PREFIX + '/show/') || url.pathname.startsWith(PREFIX + '/static/fonts/')) return kept;
  let answer;
  try { answer = await ask(request, patience()); }
  catch {
    const headers = new Headers(kept.headers);
    headers.set('X-Kept-On-Device', '1');
    return new Response(kept.body, { status: 200, headers });
  }
  if (!cover && answer.ok && answer.type === 'basic' && !answer.redirected) {
    const fresh = answer.clone();
    event.waitUntil((async () => { if (await find()) await (await caches.open(BOOKS)).put(key, fresh); })());
  } else if (answer.status === 401 && url.pathname === PREFIX + '/api/v1/auth/me') {
    // Signed out from here or from another browser: the books stay shut until
    // somebody signs in again.
    event.waitUntil((async () => { if (await find()) await (await caches.open(BOOKS)).delete(key, { ignoreVary: true }); })());
  }
  return answer;
}
