import { lazy, Suspense, useEffect, type ReactNode } from 'react';
import { setDateRegion } from './lib/dateFormat';
import { Router, Route as WouterRoute, Switch, useLocation, useSearch, type RouteProps } from 'wouter';
import { Notice } from './lib/a11y/announcer';
import { RouteA11y } from './lib/a11y/useRouteA11y';
import { BASE_PREFIX, type AdvancedSearchParams } from './lib/api';
import { bodyFontStack, displayFontStack } from './lib/fonts';
import { resolveTheme } from './lib/themes';
import { useMe, useLogout } from './lib/queries';
import { Login } from './pages/Login';
import { MagicLink } from './pages/MagicLink';
import { Catalog } from './pages/Catalog';
import { BookDetail } from './pages/BookDetail';
import { BrowseList } from './pages/BrowseList';
import { TagsBrowse, TagGroup } from './pages/TagsBrowse';
import { FindBooksOff, NotFound } from './pages/NotFound';
import { Shelves } from './pages/Shelves';
import { ConnectedDevice } from './pages/ConnectedDevice';
import { canUseKindleUsb } from './lib/permissions';
import { ShelfEditor } from './pages/ShelfEditor';
import { MagicShelves } from './pages/MagicShelves';
import { Shelf } from './pages/Shelf';
import { AdvancedSearch } from './pages/AdvancedSearch';
import { Account } from './pages/Account';
import { Devices } from './pages/Devices';
import { DeviceDetail } from './pages/DeviceDetail';
import { EditBook } from './pages/EditBook';
import { CoverPicker } from './pages/CoverPicker';
import { Upload } from './pages/Upload';
import { Admin } from './pages/Admin';
import { AdminDevices } from './pages/AdminDevices';
import { AdminAcquisition } from './pages/AdminAcquisition';
import { AdminServer } from './pages/AdminServer';
import { AdminAutomation } from './pages/AdminAutomation';
import { AdminLibrary } from './pages/AdminLibrary';
import { AdminLibraryLocation } from './pages/AdminLibraryLocation';
import { AdminUser } from './pages/AdminUser';
import { AdminLogs } from './pages/AdminLogs';
import { AdminHardcover } from './pages/AdminHardcover';
import { AdminStatistics } from './pages/AdminStatistics';
import { AdminTools } from './pages/AdminTools';
import { AdminBackups } from './pages/AdminBackups';
import { AdminWrite } from './pages/AdminWrite';
import { AdminValueMaps } from './pages/AdminValueMaps';
import { LibraryRule } from './pages/LibraryRule';
import { Notifications } from './pages/Notifications';
import { ManagedLibrary } from './pages/ManagedLibrary';
import { FindBooks } from './pages/FindBooks';
import { About } from './pages/About';
import { Tasks } from './pages/Tasks';
import { Table } from './pages/Table';
import { Duplicates } from './pages/Duplicates';
import { CcBrowse } from './pages/CcBrowse';
import { Annotations } from './pages/Annotations';
import { Highlights } from './pages/Highlights';
import { WhatsNew } from './pages/WhatsNew';
import { MagicShelf } from './pages/MagicShelf';
import { MagicShelfView } from './pages/MagicShelfView';
import { GlobalLibrary } from './pages/GlobalLibrary';
import { ImportHighlights } from './pages/ImportHighlights';
import { KeptBooks } from './pages/KeptBooks';
import { ReadingYear } from './pages/ReadingYear';
import { YearCard } from './components/YearCard';
import { OfflineGate, useKeptBooksUpkeep } from './components/OfflineGate';
import { AppShell } from './components/AppShell';
import { RoutedErrorBoundary } from './components/ErrorBoundary';
import { SpinnerCentered } from './components/Spinner';
import { I18nProvider } from './lib/i18n';
import { usePostAuthRedirect } from './lib/authRedirect';
import { AUTH_ROUTES, SPA_ROUTES, type AppRoutePattern } from './lib/routes';
import { recordOrigin } from './lib/backLink';

// The reader pulls in epub.js (large) — load it only when a book is opened so it
// stays out of the initial bundle.
const Reader = lazy(() => import('./pages/Reader').then((m) => ({ default: m.Reader })));
// Native multi-format reader (PDF/audio/text) — also lazy, full-screen.
const NativeReader = lazy(() => import('./pages/NativeReader').then((m) => ({ default: m.NativeReader })));

// A page's path has to come from the route table: page-layout.spec.ts walks that
// table to check that every page sits in the shared layout (#1415).
const Route = WouterRoute as <P extends AppRoutePattern>(props: RouteProps<undefined, P>) => ReactNode;

// The SPA is mounted at <prefix>/app — where <prefix> is the reverse-proxy mount
// path (empty at the domain root). wouter needs the full base so client-side
// links resolve to <prefix>/app/… rather than a prefix-less /app/….
const ROUTER_BASE = BASE_PREFIX + '/app';

// #855: a render error anywhere under the router used to unmount the entire SPA,
// leaving an empty #root — a black screen with no way back. This boundary keeps
// the crash contained and recoverable, and clears itself when the user navigates
// away, so a single bad route never strands the session. It sits INSIDE <Router>
// so it can read the current location as its reset key.
function RouteBoundary({ children }: { children: ReactNode }) {
  const [location] = useLocation();
  return (
    <RoutedErrorBoundary location={location} homeHref={ROUTER_BASE || '/'}>
      {children}
    </RoutedErrorBoundary>
  );
}

function OriginTracker() {
  const [location] = useLocation();
  const search = useSearch();
  useEffect(() => { recordOrigin(location, search); }, [location, search]);
  return null;
}

// A saved default view (#498) FILTERS the library; it does not replace it with
// the search page. Swapping the component here cost the library heading, actions
// and Discover strip and retitled the home page "Advanced search" (#928).
function Library({ defaultFilter }: { defaultFilter?: AdvancedSearchParams }) {
  return <Catalog defaultFilter={defaultFilter} />;
}

function AuthenticatedAuthLanding() {
  const redirectAfterAuth = usePostAuthRedirect();
  useEffect(() => { redirectAfterAuth(); }, [redirectAfterAuth]);
  return <SpinnerCentered size={40} />;
}

function LibraryLanding({
  isGuest,
  defaultFilter,
}: {
  isGuest: boolean;
  defaultFilter?: AdvancedSearchParams;
}) {
  const search = useSearch();
  const hasPostAuthDestination = !!new URLSearchParams(search).get('next');
  if (hasPostAuthDestination) {
    return isGuest ? <Login /> : <AuthenticatedAuthLanding />;
  }
  return <>{!isGuest && <YearCard />}<Library defaultFilter={defaultFilter} /></>;
}

export function App() {
  const { data: me, isLoading } = useMe();
  const logout = useLogout();
  // Anonymous browsing (#1023): /me answers with the Guest identity rather than
  // 401ing, so `me != null` means "we know who you are", not "you signed in".
  const isGuest = !!me?.role?.anonymous;
  // #3462: set while rendering, not in an effect, so the pages below format with it first time.
  setDateRegion(me?.date_region);
  useKeptBooksUpkeep(me);

  // #701 — apply the user's UI font presets by overriding the design tokens
  // (--font-body / --font-display) on the document root. The stored value is a
  // preset key; lib/fonts.ts resolves it to a CSS stack (empty → clear the
  // override so the theme default from tokens.css applies). Reset on logout.
  useEffect(() => {
    const root = document.documentElement;
    const body = bodyFontStack(me?.ui_font_body);
    const display = displayFontStack(me?.ui_font_display);
    if (body) root.style.setProperty('--font-body', body);
    else root.style.removeProperty('--font-body');
    if (display) root.style.setProperty('--font-display', display);
    else root.style.removeProperty('--font-display');
  }, [me?.ui_font_body, me?.ui_font_display]);

  // Apply the user's saved palette after authentication. The pre-boot script
  // handles the logged-out/loading tree; this keeps it current once `me` loads.
  useEffect(() => {
    const stored = me?.theme || 'dark';
    localStorage.setItem('cwng.theme', stored);
    document.documentElement.setAttribute('data-theme', resolveTheme(stored));

    if (stored !== 'system') return;

    const media = window.matchMedia('(prefers-color-scheme: light)');
    const onChange = () => {
      document.documentElement.setAttribute('data-theme', resolveTheme('system'));
    };
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, [me?.theme]);

  // #609: the classic UI puts the configured instance title in <title> on every
  // page. Per-page titling + route focus is handled by <RouteA11y> below
  // (SC 2.4.2 / 2.4.3); index.html ships the stock name as the pre-boot fallback.

  if (isLoading) {
    return <SpinnerCentered size={40} />;
  }

  if (!me) {
    // Logged-out tree is routed too, so the magic-link page gets a real URL and
    // Login can navigate to it via wouter. On success the me-cache flips and the
    // authenticated tree below mounts.
    return (
      <Router base={ROUTER_BASE}>
        <RouteA11y />
        <RouteBoundary>
          <Switch>
            <Route path={AUTH_ROUTES.magicLink}>{() => <MagicLink />}</Route>
            <Route>{() => <Login />}</Route>
          </Switch>
        </RouteBoundary>
      </Router>
    );
  }

  return (
    <I18nProvider locale={me.locale}>
    <Router base={ROUTER_BASE}>
      <RouteA11y instanceName={me.instance_name} />
      <Notice />
      <OriginTracker />
      <RouteBoundary>
      <Switch>
        {/* Full-screen reader — outside the app shell (no sidebar/topbar). */}
        <Route path={SPA_ROUTES.reader}>
          {(p) => (
            <Suspense fallback={<SpinnerCentered size={40} />}>
              {/* Keyed by book id: a different book is a different reading
                  session, so it must get a fresh component instance. Without
                  this, wouter reuses the element across an id change and the
                  reader's refs (last CFI, last percentage, pending save timer)
                  survive into the next book — which would post one book's
                  position under another book's id (#324). A format switch on
                  the SAME book keeps the key and reuses the instance, which is
                  the behaviour the rendition-rebuild effect already expects. */}
              <Reader key={p.id} id={p.id} />
            </Suspense>
          )}
        </Route>

        {/* Native non-EPUB reader (PDF / audio / text) — full screen */}
        <Route path={SPA_ROUTES.nativeReader}>
          {(p) => (
            <Suspense fallback={<SpinnerCentered size={40} />}>
              <NativeReader id={p.id} format={p.format} />
            </Suspense>
          )}
        </Route>

        {/* Everything else lives inside the shell. */}
        <Route>
          <OfflineGate>
          <AppShell userName={me.name} instanceName={me.instance_name} onLogout={() => logout.mutate()}>
            <Switch>
          {/* #1023: with anonymous browsing on, `me` is populated for a visitor
              who has not signed in, so these routes can no longer assume an
              authenticated session. Bouncing a guest off /login would leave them
              with no way to sign in through the SPA at all. */}
          <Route path={AUTH_ROUTES.login}>{() => isGuest ? <Login /> : <AuthenticatedAuthLanding />}</Route>
          <Route path={AUTH_ROUTES.magicLink}>{() => isGuest ? <MagicLink /> : <AuthenticatedAuthLanding />}</Route>
          <Route path={SPA_ROUTES.editBook}>{(p) => <EditBook key={p.id} id={p.id} />}</Route>
          <Route path={SPA_ROUTES.coverPicker}>{(p) => <CoverPicker id={p.id} />}</Route>
          <Route path={SPA_ROUTES.annotations}>{(p) => <Annotations id={p.id} />}</Route>
          <Route path={SPA_ROUTES.readingYear}>{() => <ReadingYear />}</Route>
          <Route path={SPA_ROUTES.highlights}>{() => <Highlights />}</Route>
          <Route path={SPA_ROUTES.importHighlights}>{() => <ImportHighlights />}</Route>
          <Route path={SPA_ROUTES.book} component={BookDetail} />

          {/* Browse: entity lists + per-entity filtered catalog */}
          <Route path={SPA_ROUTES.authors}>{() => <BrowseList plural="authors" title="Authors" />}</Route>
          <Route path={SPA_ROUTES.author}>
            {(p) => <Catalog entityKind="author" entityId={decodeURIComponent(p.id)} />}
          </Route>

          <Route path={SPA_ROUTES.seriesList}>{() => <BrowseList plural="series" title="Series" />}</Route>
          <Route path={SPA_ROUTES.series}>
            {(p) => <Catalog entityKind="series" entityId={decodeURIComponent(p.id)} />}
          </Route>

          <Route path={SPA_ROUTES.tags}>{() => <TagsBrowse />}</Route>
          <Route path={SPA_ROUTES.tagGroup}>{() => <TagGroup />}</Route>
          <Route path={SPA_ROUTES.tag}>
            {(p) => <Catalog entityKind="tag" entityId={decodeURIComponent(p.id)} />}
          </Route>

          <Route path={SPA_ROUTES.publishers}>{() => <BrowseList plural="publishers" title="Publishers" />}</Route>
          <Route path={SPA_ROUTES.publisher}>
            {(p) => <Catalog entityKind="publisher" entityId={decodeURIComponent(p.id)} />}
          </Route>

          <Route path={SPA_ROUTES.languages}>{() => <BrowseList plural="languages" title="Languages" />}</Route>
          <Route path={SPA_ROUTES.language}>
            {(p) => <Catalog entityKind="language" entityId={decodeURIComponent(p.id)} />}
          </Route>

          <Route path={SPA_ROUTES.ratings}>{() => <BrowseList plural="ratings" title="Ratings" />}</Route>
          <Route path={SPA_ROUTES.rating}>
            {(p) => <Catalog entityKind="rating" entityId={decodeURIComponent(p.id)} />}
          </Route>

          <Route path={SPA_ROUTES.formats}>{() => <BrowseList plural="formats" title="Formats" />}</Route>
          <Route path={SPA_ROUTES.format}>
            {(p) => <Catalog entityKind="format" entityId={decodeURIComponent(p.id)} />}
          </Route>

          {/* Custom columns (tag-like text/enumeration; a hierarchical one
              renders as a tree, a flat one as a plain list of atomic values) —
              SPA parity with the classic /custom_column views. */}
          <Route path={SPA_ROUTES.ccList}>{() => <CcBrowse />}</Route>
          <Route path={SPA_ROUTES.cc}>{(p) => <CcBrowse id={p.id} />}</Route>

          {/* Shelves */}
          <Route path={SPA_ROUTES.shelfNew}>{() => <ShelfEditor />}</Route>
          <Route path={SPA_ROUTES.shelfEdit}>{(p) => <ShelfEditor key={p.id} id={p.id} />}</Route>
          <Route path={SPA_ROUTES.connectedDevice}>
            {(p) => canUseKindleUsb(me) ? <ConnectedDevice key={p.id} id={p.id} /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.shelves}>{() => <Shelves />}</Route>
          <Route path={SPA_ROUTES.shelf}>{(p) => <Shelf id={p.id} />}</Route>

          {/* Discovery views (fixed server-side ?filter= categories) */}
          <Route path={SPA_ROUTES.hot}>{() => <Catalog view="hot" />}</Route>
          <Route path={SPA_ROUTES.discover}>{() => <Catalog view="discover" />}</Route>
          <Route path={SPA_ROUTES.rated}>{() => <Catalog view="rated" />}</Route>
          <Route path={SPA_ROUTES.favorites}>{() => <Catalog view="favorites" />}</Route>
          <Route path={SPA_ROUTES.archived}>{() => <Catalog view="archived" />}</Route>

          {/* Advanced search */}
          <Route path={SPA_ROUTES.search}>{() => <AdvancedSearch />}</Route>
          <Route path={SPA_ROUTES.global}>{() => <GlobalLibrary />}</Route>

          {/* Account / settings */}
          <Route path={SPA_ROUTES.account}>{() => <Account />}</Route>
          <Route path={SPA_ROUTES.deviceDetail}>{(p) => <DeviceDetail publicId={p.id} />}</Route>
          <Route path={SPA_ROUTES.devices}>{() => <Devices />}</Route>
          <Route path={SPA_ROUTES.keptBooks}>{() => <KeptBooks />}</Route>

          {/* Upload */}
          <Route path={SPA_ROUTES.upload}>{() => <Upload />}</Route>

          {/* Admin */}
          <Route path={SPA_ROUTES.adminDevices}>
            {() => me.role?.admin ? <AdminDevices /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminServer}>
            {() => me.role?.admin ? <AdminServer /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminAutomation}>
            {() => me.role?.admin ? <AdminAutomation /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminLibrary}>
            {() => me.role?.admin ? <AdminLibrary /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminAcquisition}>
            {() => me.role?.admin ? <AdminAcquisition /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminValueMaps}>
            {() => me.role?.admin ? <AdminValueMaps /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.libraryRule}>{() => <LibraryRule />}</Route>
          <Route path={SPA_ROUTES.notifications}>{() => <Notifications />}</Route>
          <Route path={SPA_ROUTES.adminUserLibraryRule}>
            {({ id }) => me.role?.admin ? <LibraryRule key={id} userId={Number(id)} /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminUserLibrary}>
            {({ id }) => me.role?.admin ? <ManagedLibrary key={id} userId={Number(id)} /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminLogs}>
            {() => me.role?.admin ? <AdminLogs /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminLibraryLocation}>
            {() => me.role?.admin ? <AdminLibraryLocation /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminStatistics}>
            {() => me.role?.admin ? <AdminStatistics /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminTools}>
            {() => me.role?.admin ? <AdminTools /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminBackups}>
            {() => me.role?.admin ? <AdminBackups /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminHardcover}>
            {() => me.role?.admin ? <AdminHardcover /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminWrite}>
            {() => me.role?.admin ? <AdminWrite /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.adminUser}>
            {({ id }) => me.role?.admin ? <AdminUser key={id} userId={Number(id)} /> : <NotFound />}
          </Route>
          <Route path={SPA_ROUTES.admin}>{() => <Admin />}</Route>

          {/* Virtual library — hidden entirely unless the server says this
              account may use it (feature on AND granted). */}
          <Route path={SPA_ROUTES.findBooks}>
            {() => me.acquisition_access ? <FindBooks /> : <FindBooksOff admin={!!me.role?.admin} />}
          </Route>

          {/* Info pages */}
          <Route path={SPA_ROUTES.whatsNew}>{() => <WhatsNew />}</Route>
          <Route path={SPA_ROUTES.about}>{() => <About />}</Route>
          <Route path={SPA_ROUTES.tasks}>{() => <Tasks />}</Route>
          <Route path={SPA_ROUTES.table}>{() => <Table />}</Route>
          <Route path={SPA_ROUTES.duplicates}>{() => <Duplicates />}</Route>
          <Route path={SPA_ROUTES.magicNew}>{() => <MagicShelf />}</Route>
          <Route path={SPA_ROUTES.magicEdit}>{(p) => <MagicShelf key={p.id} editId={p.id} />}</Route>
          <Route path={SPA_ROUTES.magicView}>{(p) => <MagicShelfView id={p.id} />}</Route>
          <Route path={SPA_ROUTES.magic}>{() => <MagicShelves />}</Route>

          <Route path={SPA_ROUTES.library}>{() => (
            <LibraryLanding
              isGuest={isGuest}
              defaultFilter={me.catalog?.default_filter ?? undefined}
            />
          )}</Route>

          {/* Graceful 404 for any unmatched in-shell route (no blank page). */}
          <Route>{() => <NotFound />}</Route>
            </Switch>
          </AppShell>
          </OfflineGate>
        </Route>
      </Switch>
      </RouteBoundary>
    </Router>
    </I18nProvider>
  );
}
