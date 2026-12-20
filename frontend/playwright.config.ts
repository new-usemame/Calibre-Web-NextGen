import { defineConfig, devices } from '@playwright/test';
import { randomUUID } from 'node:crypto';

// Playwright serializes config metadata to its workers, giving every ownership
// record from one invocation the same durable run id without a user-facing env.
const E2E_RUN_ID = randomUUID();

/*
 * SPA end-to-end harness — Layer 2 of the verification system (notes/verify/).
 * Drives the real SPA in the running container across the matrix axes a UI
 * change can break (notes/verify/MATRIX.md): viewport (desktop + mobile),
 * default-state, and — via the E2E_SUBPATH rig — reverse-proxy sub-path.
 *
 * Theme behavior and rendered light/dark colors are covered by theme.spec.ts;
 * broad cross-route theme/viewport sweeps remain part of the live visual gate.
 *
 * Server is expected already-running:
 *   local:  cwn-local           at http://localhost:8086   (E2E_BASE_URL default)
 *   subpath: cwn-nginx-571 rig   at http://localhost:8087   (E2E_SUBPATH_URL)
 *   CI:     the job builds the image, runs the container, then invokes this.
 */

const BASE_URL = process.env.E2E_BASE_URL || 'http://localhost:8086';
const SUBPATH_URL = process.env.E2E_SUBPATH_URL;
const STORAGE = 'e2e/.auth/state.json';
const isCI = !!process.env.CI;
const WEBKIT_READER_SPEC = /native-reader-keyboard-scroll\.spec\.ts/;
const READER_TOUCH_SPEC = /reader-touch\.spec\.ts/;
const IPAD_TOUCH_SPECS = /(?:book-card-actions|card-hover-on-touch|mobile|sidebar|sidebar-drawer-a11y|sidebar-pin)\.spec\.ts/;
const CATALOG_LAYOUT_SPEC = /catalog-layout-watchdog\.spec\.ts/;
// In-book link routing is a TOUCH-first surface: the reported failure (#reader
// links) was a tap on a footnote marker in iPhone Safari. Chromium touch
// emulation is not that engine, so the spec runs on both a real WebKit touch
// device and the desktop project.
const READER_LINKS_SPEC = /reader-links\.spec\.ts/;
const CATALOG_WATCHDOG_CLASSIFIER_SPEC = /catalog-layout-watchdog-classifier\.spec\.ts/;
const CATALOG_LAYOUT_SPECS = [CATALOG_LAYOUT_SPEC, CATALOG_WATCHDOG_CLASSIFIER_SPEC];
// Specs that mutate SERVER-WIDE state across every account at once (the My
// Library admin intro card's enable/undo). They can never share an invocation
// with the parallel lanes — the same reason the mobile project single-owns
// default-library-view below ("a race, not a defect") — so the broad projects
// always ignore them and they run only in the env-gated server-state project,
// which CI invokes as a separate, serialized step (E2E_SERVER_STATE=1).
// shelf-count-refresh archives a book for the shared seed login, hiding it from
// every lane's catalog for the length of the spec, so it lives here too.
const SERVER_STATE_SPECS = [
  /my-library-admin-intro\.spec\.ts/,
  /shelf-count-refresh\.spec\.ts/,
  /font-defaults-751\.spec\.ts/,
  /ingest-folder-labels\.spec\.ts/,
];
const VISUAL_REGRESSION_SPEC = /visual-regression\.spec\.ts/;
const hostileLoadEnabled = process.env.E2E_HOSTILE_LOAD === '1';
const visualRegressionEnabled = process.env.E2E_VISUAL_REGRESSION === '1';
const HOSTILE_LOAD_PROFILES = ['css-slow', 'script-slow'] as const;
const serverStateEnabled = process.env.E2E_SERVER_STATE === '1';

export default defineConfig({
  metadata: { cwngE2ERunId: E2E_RUN_ID },
  testDir: './e2e',
  outputDir: './e2e/.results',
  fullyParallel: true,
  forbidOnly: isCI,
  // One CI retry: 6 of 11 green runs (2026-12) had one flaky spec, each a
  // different one, so 0 would fail half of all runs. The github reporter
  // names every flaky spec in the run's "Playwright Run Summary" annotation.
  retries: isCI ? 1 : 0,
  // Every test in the dedicated server-state invocation mutates the same
  // all-account setup state. Separating the invocation from broad tests is
  // insufficient if its own scenarios can still run on two CI workers.
  workers: serverStateEnabled ? 1 : isCI ? 2 : undefined,
  timeout: 45_000,
  expect: {
    timeout: 10_000,
    toHaveScreenshot: {
      animations: 'disabled',
      caret: 'hide',
      maxDiffPixels: 0,
      scale: 'css',
      threshold: 0.1,
    },
  },
  reporter: isCI
    ? [['list'], ['html', { outputFolder: 'e2e/.report', open: 'never' }], ['github']]
    : [['list'], ['html', { outputFolder: 'e2e/.report', open: 'never' }]],
  use: {
    baseURL: BASE_URL,
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: isCI ? 'on-first-retry' : 'off',
  },
  projects: [
    // 1. Log in once; every authed project reuses the saved session.
    { name: 'setup', testMatch: /global\.setup\.ts/ },

    // Focused always-on invariant coverage. The broad projects ignore this
    // spec below so its explicit viewport sweep runs exactly once normally.
    {
      name: 'catalog-layout-chromium',
      testMatch: CATALOG_LAYOUT_SPECS,
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
      dependencies: ['setup'],
    },
    {
      name: 'catalog-layout-webkit',
      testMatch: CATALOG_LAYOUT_SPEC,
      use: { ...devices['Desktop Safari'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
      dependencies: ['setup'],
    },

    // Six curated pixel contracts, opt-in because their Linux baselines must
    // only be produced/compared by local-dev/private-e2e-rig.sh. The rig pins
    // the Chromium image, viewport scale, app image and served bundle bytes.
    ...(visualRegressionEnabled
      ? [{
          name: 'visual-regression-chromium',
          testMatch: VISUAL_REGRESSION_SPEC,
          use: {
            ...devices['Desktop Chrome'],
            viewport: { width: 1440, height: 900 },
            deviceScaleFactor: 1,
            colorScheme: 'dark' as const,
            storageState: STORAGE,
          },
          dependencies: ['setup'],
        }]
      : []),

    // Opt-in hostile-load matrix. Response routing—not CDP throttling—keeps the
    // same deterministic arrival profiles meaningful in Chromium and WebKit.
    ...(hostileLoadEnabled
      ? HOSTILE_LOAD_PROFILES.flatMap((hostileLoadProfile) => ([
          {
            name: `hostile-${hostileLoadProfile}-chromium`,
            testMatch: CATALOG_LAYOUT_SPEC,
            metadata: { hostileLoadProfile },
            use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
            dependencies: ['setup'],
          },
          {
            name: `hostile-${hostileLoadProfile}-webkit`,
            testMatch: CATALOG_LAYOUT_SPEC,
            metadata: { hostileLoadProfile },
            use: { ...devices['Desktop Safari'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
            dependencies: ['setup'],
          },
        ]))
      : []),

    // Opt-in server-state lane. These specs flip settings shared by EVERY
    // account, so they run as their own invocation after the broad suite:
    //   E2E_SERVER_STATE=1 npx playwright test --project=server-state-chromium
    ...(serverStateEnabled
      ? [{
          name: 'server-state-chromium',
          testMatch: SERVER_STATE_SPECS,
          use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
          dependencies: ['setup'],
        }]
      : []),

    // 2. Desktop — the full user flow + a11y (mobile-only specs excluded).
    {
      name: 'desktop',
      use: { ...devices['Desktop Chrome'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
      dependencies: ['setup'],
      testIgnore: [
        /subpath\.spec\.ts/,
        /mobile\.spec\.ts/,
        WEBKIT_READER_SPEC,
        VISUAL_REGRESSION_SPEC,
        ...CATALOG_LAYOUT_SPECS,
        ...SERVER_STATE_SPECS,
      ],
    },

    // 3. Mobile 375×667 (chromium mobile emulation — no webkit dep) — where every
    //    mobile regression (#288/#576/#1411) shipped.
    {
      name: 'mobile',
      use: {
        browserName: 'chromium',
        viewport: { width: 375, height: 667 },
        isMobile: true,
        hasTouch: true,
        storageState: STORAGE,
      },
      dependencies: ['setup'],
      // default-library-view mutates ACCOUNT state (the saved default view) and
      // every project shares one seed login, so running it here in parallel with
      // desktop makes each project clobber the other's writes — a race, not a
      // defect. Desktop owns it until the harness can hand each project its own
      // account; it passes standalone at 375px.
      //
      // series-sort-order and table-inline-title are the same trade one level
      // out: they rewrite CATALOG metadata (a probe series, one book title) and
      // restore it, so two projects running them at once race on each other's
      // fixture rather than on the product. The seed is too small to partition
      // a series plus an editable book per project. Neither spec is about
      // layout — the sort control, the position badge and the inline editor are
      // the same DOM at 375px — so desktop owning them costs no coverage.
      //
      // library-recent-sort is the counter-example, and shows what the trade
      // costs: its fixture is READING HISTORY, so it cannot share an account
      // with anything — including a second project running it. It creates a
      // reader of its own per test instead, and therefore runs here too.
      testIgnore: [
        // Desktop wrapping is covered by desktop and native Safari lanes.
        /catalog-settings-wrap\.spec\.ts/,
        /subpath\.spec\.ts/,
        /default-library-view\.spec\.ts/,
        /series-sort-order\.spec\.ts/,
        /table-inline-title\.spec\.ts/,
        WEBKIT_READER_SPEC,
        VISUAL_REGRESSION_SPEC,
        ...CATALOG_LAYOUT_SPECS,
        ...SERVER_STATE_SPECS,
      ],
    },

    {
      name: 'catalog-settings-webkit', testMatch: /catalog-settings-wrap\.spec\.ts/,
      use: { ...devices['Desktop Safari'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
      dependencies: ['setup'],
    },
    // Shelf dragging uses native desktop drag and a keyboard/tap alternative.
    {
      name: 'shelf-drag-webkit', testMatch: /(?:grid-shelf-drag|shelf-drag-source-scope)\.spec\.ts/,
      use: { ...devices['Desktop Safari'], viewport: { width: 1280, height: 800 }, storageState: STORAGE },
      dependencies: ['setup'],
    },
    {
      name: 'shelf-picker-webkit-phone', testMatch: /(?:grid-shelf-drag|shelf-drag-source-scope)\.spec\.ts/,
      // Trusted touch dragging is exercised through Chromium's input protocol;
      // this lane covers the actual Safari engine's picker, retry and focus.
      grepInvert: /twenty selected/,
      use: { ...devices['iPhone 13'], storageState: STORAGE }, dependencies: ['setup'],
    },

    // 4. iPad-class touch viewport — card actions remain persistent and the
    //    sidebar remains an off-canvas drawer because hover is unavailable.
    {
      name: 'ipad-touch',
      testMatch: IPAD_TOUCH_SPECS,
      use: {
        browserName: 'chromium',
        viewport: { width: 1024, height: 1366 },
        isMobile: true,
        hasTouch: true,
        storageState: STORAGE,
      },
      dependencies: ['setup'],
    },

    // 5. Safari-engine touch coverage. Chromium touch emulation is not WebKit:
    // for card actions the two engines disagree about synthetic hover on first
    // tap, and for in-book links a sandboxed frame delivers no DOM events at
    // all in WebKit while Chromium delivers them normally — which is why the
    // reported iPhone reader-link defect was invisible on the Chromium lanes.
    // Keep these projects focused on their one spec each.
    {
      name: 'webkit-phone-reader-links',
      testMatch: READER_LINKS_SPEC,
      use: {
        browserName: 'webkit',
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
        storageState: STORAGE,
      },
      dependencies: ['setup'],
    },
    {
      name: 'webkit-mobile-touch',
      testMatch: /(?:book-card-actions|card-hover-on-touch)\.spec\.ts/,
      use: {
        browserName: 'webkit',
        viewport: { width: 390, height: 844 },
        isMobile: true,
        hasTouch: true,
        storageState: STORAGE,
      },
      dependencies: ['setup'],
    },
    {
      name: 'webkit-ipad-touch',
      testMatch: /book-card-actions\.spec\.ts/,
      use: {
        browserName: 'webkit',
        viewport: { width: 1024, height: 1366 },
        isMobile: true,
        hasTouch: true,
        storageState: STORAGE,
      },
      dependencies: ['setup'],
    },

    // 7. Focused WebKit coverage for Safari's non-focusable-scroller behavior.
    //    Keep this project narrow: the broad suite remains Chromium-backed.
    {
      name: 'webkit-reader',
      testMatch: [/paused-reading-states\.spec\.ts/, WEBKIT_READER_SPEC, /reader-selection\.spec\.ts/, /reader-native-annotations\.spec\.ts/, /reader-drawer-edit\.spec\.ts/],
      use: {
        ...devices['Desktop Safari'],
        viewport: { width: 1280, height: 800 },
        storageState: STORAGE,
      },
      dependencies: ['setup'],
    },

    {
      name: 'webkit-reader-mobile',
      testMatch: [/paused-reading-states\.spec\.ts/, /reader-selection\.spec\.ts/, /reader-native-annotations\.spec\.ts/, /reader-drawer-edit\.spec\.ts/, READER_TOUCH_SPEC],
      use: { ...devices['iPhone 13'], storageState: STORAGE },
      dependencies: ['setup'],
    },
    ...[
      { name: 'topbar-webkit', profile: devices['Desktop Safari'] },
      { name: 'topbar-webkit-mobile', profile: devices['iPhone 13'] },
    ].map(({ name, profile }) => ({
      name,
      testMatch: /topbar-menu-interaction\.spec\.ts/,
      use: { ...profile, storageState: STORAGE },
      dependencies: ['setup'],
    })),

    // Only WebKit let the narrowed Account selects widen the page; Chromium
    // clipped them. The spec sets its own phone widths.
    {
      name: 'account-form-webkit-mobile',
      testMatch: /account-form-phone-layout\.spec\.ts/,
      use: { ...devices['iPhone 13'], storageState: STORAGE },
      dependencies: ['setup'],
    },

    // 8. Sub-path reverse proxy (opt-in: set E2E_SUBPATH_URL to the nginx rig).
    //    Guards Class 1 subpath breakage (v4.1.1 reader 404, #571 white page).
    ...(SUBPATH_URL
      ? [{
          name: 'subpath',
          testMatch: /subpath\.spec\.ts/,
          use: {
            ...devices['Desktop Chrome'],
            baseURL: `${SUBPATH_URL.replace(/\/$/, '')}/`,
            storageState: STORAGE,
          },
          dependencies: ['setup'],
        }]
      : []),
  ],
});
