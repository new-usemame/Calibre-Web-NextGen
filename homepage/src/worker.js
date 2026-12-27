// Home page for calibrewebnextgen.com, served on the apex (www redirects to it).
// It is the project's front door: what CWNG is, how it relates to Calibre-Web and
// CWA, who it is for, and a way into the docs site (wiki.calibrewebnextgen.com),
// which is where the real documentation lives.
// CWNG identity: dark charcoal-blue + amber.
const ORIGIN = "https://calibrewebnextgen.com";
const DOCS = "https://wiki.calibrewebnextgen.com";
const REPO = "https://github.com/new-usemame/Calibre-Web-NextGen";
const IMAGE = "ghcr.io/new-usemame/calibre-web-nextgen:latest";

const DESCRIPTION =
  "Self-hosted ebook library for your Calibre books. A fork of Calibre-Web-Automated " +
  "with a new interface, KOReader and Kobo sync, and community fixes merged as they come in. One Docker image.";

const JSON_LD = JSON.stringify({
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "Calibre-Web NextGen",
  alternateName: "CWNG",
  url: `${ORIGIN}/`,
  description: DESCRIPTION,
  applicationCategory: "Ebook library server",
  operatingSystem: "Docker (Linux, NAS)",
  license: "https://www.gnu.org/licenses/gpl-3.0.html",
  isBasedOn: "https://github.com/crocodilestick/Calibre-Web-Automated",
  codeRepository: REPO,
  softwareHelp: `${DOCS}/`,
  offers: { "@type": "Offer", price: "0", priceCurrency: "USD" },
  sameAs: [REPO, DOCS + "/"],
});

const COMPOSE = `services:
  calibre-web:
    image: ${IMAGE}
    container_name: calibre-web
    environment:
      - PUID=1000
      - PGID=1000
      - TZ=America/New_York   # change to your timezone
    volumes:
      - ./config:/config            # settings, user db, logs
      - ./library:/calibre-library  # books live here
      - ./ingest:/cwa-book-ingest   # drop new books here to import
    ports:
      - 8083:8083
    restart: unless-stopped`;

// Fonts and styles, shared by the home page and the support page.
const LOOK = `<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600&family=Inter:wght@400;500;600&display=swap" rel="stylesheet">
<style>
  :root{
    --bg:#0f1218; --bg2:#151a23; --ink:#eef1f6; --muted:#9aa4b2;
    --accent:#cc7b19; --accent2:#e69a3c; --line:rgba(255,255,255,.08);
  }
  *{box-sizing:border-box}
  html,body{margin:0}
  body{
    background:
      radial-gradient(900px 500px at 80% -10%, rgba(204,123,25,.16), transparent 60%),
      radial-gradient(700px 500px at 0% 40%, rgba(60,90,140,.14), transparent 55%),
      var(--bg);
    background-repeat:no-repeat;
    color:var(--ink); font-family:Inter,system-ui,sans-serif; line-height:1.6;
    -webkit-font-smoothing:antialiased;
  }
  body::before{content:"";position:fixed;inset:0;pointer-events:none;opacity:.035;
    background-image:url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' width='120' height='120'><filter id='n'><feTurbulence type='fractalNoise' baseFrequency='.9' numOctaves='2'/></filter><rect width='100%25' height='100%25' filter='url(%23n)'/></svg>");}
  main{max-width:720px;margin:0 auto;padding:11vh 24px 40px}
  h1{font-family:Fraunces,serif;font-weight:600;font-size:clamp(40px,8vw,72px);line-height:1.02;
    margin:0;letter-spacing:-.02em}
  h1 .nx{color:var(--accent)}
  .lede{font-size:clamp(17px,2.4vw,20px);color:#c3cad5;margin:22px 0 0;max-width:60ch}
  .row{display:flex;flex-wrap:wrap;gap:12px;margin-top:32px}
  a.btn{display:inline-flex;align-items:center;gap:9px;text-decoration:none;font-weight:500;
    padding:12px 19px;border-radius:12px;font-size:15px;transition:.18s transform,.18s background}
  a.btn:hover{transform:translateY(-2px)}
  a.primary{background:linear-gradient(180deg,var(--accent2),var(--accent));color:#1a1206;
    box-shadow:0 8px 26px -8px rgba(204,123,25,.6)}
  a.ghost{background:rgba(255,255,255,.04);color:var(--ink);border:1px solid var(--line)}
  a.ghost:hover{background:rgba(255,255,255,.08)}
  section{margin-top:64px}
  h2{font-family:Fraunces,serif;font-weight:600;font-size:clamp(24px,4vw,30px);line-height:1.2;margin:0 0 14px;letter-spacing:-.01em}
  p{margin:0 0 14px}
  section p, section li{color:#c3cad5}
  ul{margin:0 0 14px;padding-left:22px}
  li{margin:6px 0}
  a{color:var(--accent2)}
  strong{color:var(--ink);font-weight:600}
  code{background:rgba(255,255,255,.06);padding:2px 6px;border-radius:6px;color:var(--accent2);font-size:.9em}
  pre{background:var(--bg2);border:1px solid var(--line);border-radius:12px;padding:16px 18px;overflow-x:auto;
    font-size:13.5px;line-height:1.5;margin:0 0 14px}
  pre code{background:none;padding:0;color:#d8dee8;font-size:inherit}
  .links{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:10px;list-style:none;padding:0}
  .links li{margin:0}
  .links a{display:block;text-decoration:none;padding:12px 14px;border:1px solid var(--line);border-radius:10px;
    background:rgba(255,255,255,.03);color:var(--ink)}
  .links a:hover{background:rgba(255,255,255,.07)}
  .links span{display:block;color:var(--muted);font-size:13.5px}
  footer{max-width:720px;margin:40px auto 0;padding:22px 24px 30px;color:var(--muted);font-size:13px;border-top:1px solid var(--line)}
  footer a{color:var(--muted)}
  svg{width:18px;height:18px;fill:currentColor}
  .ways{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:14px;margin:34px 0 0}
  .way{display:flex;flex-direction:column;gap:14px;padding:22px;border:1px solid var(--line);border-radius:14px;background:rgba(255,255,255,.03)}
  .way h2{font-size:23px;margin:0}
  .way p{margin:0;color:#c3cad5}
  .way a.btn{margin-top:auto;justify-content:center}
  .back{display:inline-block;margin:0 0 22px;color:var(--muted);text-decoration:none;font-size:14px}
  .back:hover{color:var(--ink)}
</style>`;

const HTML = `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calibre-Web NextGen: self-hosted ebook library, a Calibre-Web-Automated fork</title>
<meta name="description" content="${DESCRIPTION}">
<link rel="canonical" href="${ORIGIN}/">
<link rel="icon" href="${DOCS}/favicon.svg" type="image/svg+xml">
<link rel="icon" href="${DOCS}/favicon-32.png" type="image/png" sizes="32x32">
<link rel="apple-touch-icon" href="${DOCS}/apple-touch-icon.png">
<meta property="og:type" content="website">
<meta property="og:site_name" content="Calibre-Web NextGen">
<meta property="og:title" content="Calibre-Web NextGen">
<meta property="og:description" content="${DESCRIPTION}">
<meta property="og:url" content="${ORIGIN}/">
<script type="application/ld+json">${JSON_LD}</script>
${LOOK}
</head>
<body>
<main>
  <h1>Calibre&#8209;Web <span class="nx">NextGen</span></h1>
  <p class="lede">A web app for your Calibre library. Read in the browser, sync books to a Kobo or to KOReader on a Kindle, and drop new books into a folder to have them imported. It runs as one Docker image on your own server or NAS.</p>
  <div class="row">
    <a class="btn primary" href="${DOCS}/quick-start/">Quick start</a>
    <a class="btn ghost" href="${DOCS}/">Documentation</a>
    <a class="btn ghost" href="${REPO}">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 .5C5.7.5.5 5.7.5 12a11.5 11.5 0 0 0 7.9 10.9c.6.1.8-.2.8-.5v-2c-3.2.7-3.9-1.4-3.9-1.4-.5-1.3-1.3-1.7-1.3-1.7-1-.7.1-.7.1-.7 1.2.1 1.8 1.2 1.8 1.2 1 1.8 2.8 1.3 3.4 1 .1-.8.4-1.3.8-1.6-2.6-.3-5.3-1.3-5.3-5.7 0-1.3.4-2.3 1.2-3.1-.1-.3-.5-1.5.1-3.1 0 0 1-.3 3.3 1.2a11.4 11.4 0 0 1 6 0C17.3 4.7 18.3 5 18.3 5c.6 1.6.2 2.8.1 3.1.8.8 1.2 1.8 1.2 3.1 0 4.4-2.7 5.4-5.3 5.7.4.4.8 1.1.8 2.2v3.3c0 .3.2.6.8.5A11.5 11.5 0 0 0 23.5 12C23.5 5.7 18.3.5 12 .5Z"/></svg>
      GitHub
    </a>
  </div>

  <section id="how-it-differs">
    <h2>How it relates to Calibre&#8209;Web and CWA</h2>
    <p><strong>Calibre&#8209;Web</strong> is the original web interface for a Calibre library. <strong>Calibre&#8209;Web&#8209;Automated</strong> (CWA) builds on it with an ingest folder, automatic format conversion and kepub for Kobo. <strong>Calibre&#8209;Web NextGen</strong> (CWNG) is a fork of CWA.</p>
    <p>The main difference is pace. Community pull requests, including ones still waiting in CWA's queue, get reviewed and merged here, and reported bugs get fixed whether or not someone sent a patch. On top of what CWA does, you get:</p>
    <ul>
      <li>A redesigned interface. The classic one is still there if you prefer it.</li>
      <li>A KOReader plugin for Kindles and other e&#8209;readers. It opens on your library's covers, downloads a book when you tap it, and syncs your place and highlights back.</li>
      <li>A web reader that keeps highlights, reads aloud, looks up words, and opens books you kept on the device without a connection.</li>
      <li>Each person can have their own ratings, private reviews and a library picked from the shared one.</li>
      <li>Sharper covers on high&#8209;DPI e&#8209;readers, and a cover designer for books that have none.</li>
    </ul>
    <p>The full list is in <a href="${DOCS}/differences-from-upstream/">Differences from upstream</a> and the <a href="${REPO}/releases">release notes</a>.</p>
  </section>

  <section id="who-its-for">
    <h2>Who it's for</h2>
    <p>People who keep their books in Calibre and want to get at them from anywhere: a browser, a phone, a Kobo, or a Kindle running KOReader. If you share the library with family, everyone gets their own account and their own reading progress.</p>
    <p>You need somewhere that runs Docker. There are step&#8209;by&#8209;step guides for <a href="${DOCS}/install-on-synology/">Synology</a>, <a href="${DOCS}/install-on-unraid/">Unraid</a>, <a href="${DOCS}/install-on-truenas-scale/">TrueNAS SCALE</a>, <a href="${DOCS}/install-on-qnap/">QNAP</a>, <a href="${DOCS}/install-with-portainer/">Portainer</a> and <a href="${DOCS}/install-with-dockge/">Dockge</a>.</p>
  </section>

  <section id="run-it">
    <h2>Run it</h2>
    <p>Make <code>config</code>, <code>library</code> and <code>ingest</code> folders, save this as <code>docker-compose.yml</code> next to them, and run <code>docker compose up -d</code>.</p>
    <pre><code>${COMPOSE}</code></pre>
    <p>Open <code>http://localhost:8083</code> and sign in as <code>admin</code> / <code>admin123</code>, then change the password. <a href="${DOCS}/first-run/">First run</a> walks through the rest of the setup.</p>
  </section>

  <section id="from-cwa">
    <h2>Already running CWA?</h2>
    <p>Change the image line to <code>${IMAGE}</code> and recreate the container. Your library and settings carry over, but back them up first: going back to CWA later means restoring that backup. <a href="${DOCS}/migrating/">Migrating</a> has the steps, also for moving from stock Calibre&#8209;Web.</p>
  </section>

  <section id="docs">
    <h2>Docs</h2>
    <ul class="links">
      <li><a href="${DOCS}/installation/">Installation<span>The full compose file, explained</span></a></li>
      <li><a href="${DOCS}/kobo-sync/">Kobo sync<span>Shelves, kepub, setup on the device</span></a></li>
      <li><a href="${DOCS}/koreader-sync/">KOReader sync<span>The plugin and progress sync</span></a></li>
      <li><a href="${DOCS}/configuration/">Configuration<span>Network shares, reverse proxy, Hardcover</span></a></li>
      <li><a href="${DOCS}/updating/">Updating<span>Keeping the image current</span></a></li>
      <li><a href="${DOCS}/troubleshooting/">Troubleshooting<span>Common problems and fixes</span></a></li>
    </ul>
    <p>Questions or a bug? <a href="${REPO}/issues">Open an issue</a> or ask on <a href="https://discord.gg/B8NXZmcp32">Discord</a>.</p>
  </section>

  <section id="support">
    <h2>Free, and kept going by the people who use it</h2>
    <p>There is no paid version and nothing is locked. If Calibre&#8209;Web NextGen is useful to you, you can help keep it going, once or every month.</p>
    <div class="row" style="margin-top:18px"><a class="btn ghost" href="/support?from=home">Support the project</a></div>
  </section>
</main>
<footer>Calibre&#8209;Web NextGen is community&#8209;maintained, GPL&#8209;3.0, and not affiliated with the Calibre, Calibre&#8209;Web or CWA authors. <a href="${REPO}">Source</a> · <a href="https://discord.gg/B8NXZmcp32">Discord</a> · <a href="/support?from=home">Support</a></footer>
</body>
</html>`;

// Where someone can support the project. Two rules: never the word "donation" or
// "charity" (Stripe has blocked Ko-fi payments over it), and nothing in return:
// no tiers with extras, no early access. The figures come from scripts/funding-stats.sh.
const SPONSORS_URL = "https://github.com/sponsors/new-usemame";
// /tip opens the panel with "One time" and "Membership" side by side; the page itself only shows "Join" on a phone.
const KOFI_URL = "https://ko-fi.com/calibrewebnextgen/tip";
const supportPage = (from) => `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Support Calibre-Web NextGen</title>
<meta name="description" content="Calibre-Web NextGen is free and nothing in it is locked. Help keep it going, once or every month, through GitHub Sponsors or Ko-fi.">
<link rel="canonical" href="${ORIGIN}/support">
<link rel="icon" href="${DOCS}/favicon.svg" type="image/svg+xml">
<meta property="og:title" content="Support Calibre-Web NextGen">
<meta property="og:url" content="${ORIGIN}/support">
${LOOK}
</head>
<body>
<main style="padding-top:7vh">
  <a class="back" href="/">&larr; Calibre&#8209;Web NextGen</a>
  <h1 style="font-size:clamp(34px,6.5vw,54px)">Help keep it going</h1>
  <p class="lede">Calibre&#8209;Web NextGen is free, all of it, for everyone. If it has made your own library nicer to use, a few dollars help pay for the work and the running costs behind it.</p>
  <div class="ways">
    <div class="way">
      <h2>GitHub Sponsors</h2>
      <p>Once or every month. GitHub takes no fee, so all of it arrives. You need a GitHub account.</p>
      <a class="btn primary" rel="nofollow" href="/support/github?from=${from}">Support on GitHub</a>
    </div>
    <div class="way">
      <h2>Ko&#8209;fi</h2>
      <p>Once or every month, by card. You don't need a GitHub account.</p>
      <a class="btn ghost" rel="nofollow" href="/support/ko-fi?from=${from}">Support on Ko&#8209;fi</a>
    </div>
  </div>
  <section>
    <h2>What it goes to</h2>
    <p>Fixing what people report, answering questions, and new versions. Since May 2026 there have been 264 releases, and 867 issues are closed. 209 people are credited by name for what they reported or changed.</p>
    <p>You get nothing extra for supporting it, on purpose: everything is open source, and nobody is asked to pay for a feature.</p>
  </section>
  <section>
    <h2>Other ways to help</h2>
    <ul>
      <li><a href="${REPO}/issues/new/choose">Report what doesn't work.</a> It's the most useful thing you can do, and it costs nothing.</li>
      <li>Tell someone who keeps their books in Calibre.</li>
      <li>Help with a translation or a fix. <a href="${REPO}/blob/main/CONTRIBUTING.md">Contributing</a> explains how.</li>
    </ul>
    <p>Thank you to everyone who has helped so far.</p>
  </section>
</main>
<footer>Calibre&#8209;Web NextGen is community&#8209;maintained, GPL&#8209;3.0, and not affiliated with the Calibre, Calibre&#8209;Web or CWA authors. <a href="/">Home</a> · <a href="${REPO}">Source</a> · <a href="https://discord.gg/B8NXZmcp32">Discord</a></footer>
</body>
</html>`;

// How we learn which links people use: a count per day of what was opened and the
// place the link was in. Nothing about the visitor is kept: no address, no cookie.
const PLACES = new Set(["home", "app", "whats-new", "readme", "docs", "release", "issue", "discord"]);
const BOT = /bot|crawl|spider|slurp|preview|fetch|curl|wget|python|headless|monitor/i;
function count(what, from, request, env, ctx) {
  const agent = request.headers.get("User-Agent") || "";
  if (!env.SUPPORT_COUNTS || request.method !== "GET" || !agent || BOT.test(agent)) return;
  const key = `${new Date().toISOString().slice(0, 10)}/${what}/${from}/${crypto.randomUUID()}`;
  ctx.waitUntil(env.SUPPORT_COUNTS.put(key, "", { expirationTtl: 400 * 86400 }).catch(() => {}));
}

const NOT_FOUND = `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Not found · Calibre-Web NextGen</title><meta name="robots" content="noindex">
<style>body{margin:0;background:#0f1218;color:#eef1f6;font:16px/1.6 Inter,system-ui,sans-serif;display:grid;place-items:center;min-height:100vh;padding:24px}a{color:#e69a3c}</style>
</head><body><p>Nothing here. Try the <a href="${ORIGIN}/">home page</a> or the <a href="${DOCS}/">docs</a>.</p></body></html>`;

// For agents that look for it. Points at the docs rather than copying them, so it
// never goes stale.
const LLMS_TXT = `# Calibre-Web NextGen

> ${DESCRIPTION}

Docker image: ${IMAGE}

## Docs
- [Quick start](${DOCS}/quick-start/)
- [Installation](${DOCS}/installation/)
- [First run](${DOCS}/first-run/)
- [Migrating from CWA or Calibre-Web](${DOCS}/migrating/)
- [Differences from upstream](${DOCS}/differences-from-upstream/)
- [Kobo sync](${DOCS}/kobo-sync/)
- [KOReader sync](${DOCS}/koreader-sync/)
- [Troubleshooting](${DOCS}/troubleshooting/)

## Source
- [GitHub repository](${REPO})
- [Setup guide written for AI assistants](${REPO}/blob/main/AI_README.md)
`;

// Our own robots.txt, so the apex does not depend on Cloudflare's managed injection.
//
// Training policy (operator, 2026-12-07, relayed by the SEO ALIGNMENT session:
// "train on my stuff pls if it gets in th emodels heads !"). This reverses the
// 2026-08-09 ai-train=no stance: every crawler, training ones included, falls
// through to `*`, and the Content-Signal says ai-train=yes. To opt a crawler out
// again, give it its own group ("User-agent: X" + "Disallow: /"); a crawler that
// finds a group naming it ignores `*` entirely, so never name a search crawler.
const ROBOTS = [
  "User-agent: *",
  "Content-Signal: search=yes,ai-train=yes,use=reference",
  "Allow: /",
  "",
  "Sitemap: https://wiki.calibrewebnextgen.com/sitemap.xml",
  "",
].join("\n");

const TEXT = { "/robots.txt": ROBOTS, "/llms.txt": LLMS_TXT };

const SECURITY = { "X-Content-Type-Options": "nosniff" };

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    // One canonical host: www goes to the apex.
    if (url.hostname === "www.calibrewebnextgen.com") {
      url.hostname = "calibrewebnextgen.com";
      return Response.redirect(url.toString(), 301);
    }

    if (url.pathname in TEXT) {
      return new Response(TEXT[url.pathname], {
        headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "public, max-age=3600", ...SECURITY },
      });
    }

    if (url.pathname === "/" || url.pathname === "/index.html") {
      return new Response(HTML, {
        headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "public, max-age=300", ...SECURITY },
      });
    }

    if (url.pathname === "/support" || url.pathname.startsWith("/support/")) {
      const asked = url.searchParams.get("from");
      const from = PLACES.has(asked) ? asked : "other";
      const onward = { "/support/github": SPONSORS_URL, "/support/ko-fi": KOFI_URL }[url.pathname];
      if (onward) {
        count(url.pathname.slice("/support/".length), from, request, env, ctx);
        return new Response(null, {
          status: 302, headers: { Location: onward, "Cache-Control": "no-store", "X-Robots-Tag": "noindex", ...SECURITY },
        });
      }
      if (url.pathname === "/support") {
        count("page", from, request, env, ctx);
        return new Response(supportPage(from), {
          headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store", ...SECURITY },
        });
      }
    }

    // Anything else used to get the home page with a 200, which search engines
    // treat as duplicate pages. Answer honestly.
    return new Response(NOT_FOUND, {
      status: 404,
      headers: { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "public, max-age=300", ...SECURITY },
    });
  },
};
