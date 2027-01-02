import { useId, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Plus, Users } from 'lucide-react';
import { Link } from 'wouter';
import {
  approveAcquisitionJob,
  rejectAcquisitionJob,
  getAcquisitionConnection,
  editAcquisitionConnection,
  deleteAcquisitionConnection,
  createAcquisitionConnection,
  getAcquisitionApprovalQueue,
  getAcquisitionConnections,
  getAcquisitionSettings,
  probeAcquisitionConnection,
  setAcquisitionConnectionEnabled,
  setAcquisitionSettings,
  getRequestedBooks,
  declineBookWish,
  type AcquisitionConnectionInput,
  type AcquisitionProbe,
} from '../lib/acquisition';
import { useAcquisitionErrorText, useRuntimeReasonText } from '../lib/acquisitionCopy';
import {
  acquisitionRequesterLabel,
  acquisitionSectionView,
  connectionSwitchDisabled,
  isRowPending,
} from '../lib/acquisitionViewState';
import { ApiError } from '../lib/api';
import { useT } from '../lib/i18n';
import { useAnnouncer } from '../lib/a11y/announcer';
import { SpinnerCentered } from '../components/Spinner';
import { SectionError } from '../components/SectionError';
import { REQUESTED_BOOKS, useFewRequests } from '../components/BookWishes';
import { PasswordInput } from '../components/PasswordInput';
import { PageLayout } from '../components/PageLayout';
import { PAGE_ICONS } from '../lib/pageIcons';
import { useAcquisitionGrants, useSetAcquisitionGrant } from '../lib/useAcquisitionGrants';
import styles from './AdminAcquisition.module.css';

function errorCode(error: unknown): string | undefined {
  if (error instanceof ApiError && error.detail && typeof error.detail.code === 'string') {
    return error.detail.code;
  }
  return undefined;
}

const EMPTY_CONNECTION: AcquisitionConnectionInput & { label: string } = {
  label: '', endpoint: '', auth_kind: 'none', username: '', secret: '',
  allow_private_network: false, allow_mobi: false, category: '7020', client_id: '', preset: 'newznab',
  remote_path: '', local_path: '', download_origins: [],
};

const CLIENT_ADAPTERS = ['sabnzbd', 'nzbget', 'qbittorrent', 'transmission'];
const PRODUCT_NAMES: Record<string, string> = {
  shelfmark: 'Shelfmark', sabnzbd: 'SABnzbd', nzbget: 'NZBGet', qbittorrent: 'qBittorrent', transmission: 'Transmission',
};
const GUTENBERG = { label: 'Project Gutenberg', endpoint: 'https://www.gutenberg.org/ebooks/search.opds/' };

/** An address only the server's own network knows: a container name, a .local
 *  or .lan name, or a private IP. */
function isLocalAddress(endpoint: string): boolean {
  let host: string;
  try { host = new URL(endpoint.trim()).hostname.toLowerCase(); } catch { return false; }
  return (!!host && !host.includes('.') && !host.startsWith('['))
    || /\.(local|lan|home|internal|home\.arpa)$/.test(host)
    || /^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)[\d.]+$/.test(host)
    || /^\[f[cd]/.test(host);
}

/** The name a connection gets when the administrator leaves it empty. */
function defaultName(adapter: string, preset: string | undefined, endpoint: string): string {
  if (PRODUCT_NAMES[adapter]) return PRODUCT_NAMES[adapter];
  if (adapter === 'newznab' && preset === 'prowlarr') return 'Prowlarr';
  if (adapter === 'newznab' && preset === 'jackett') return 'Jackett';
  try { return new URL(endpoint.trim()).hostname.replace(/^www\./, ''); } catch { return endpoint.trim(); }
}

/** What the address of each connection type usually looks like. */
function endpointExample(adapter: string, preset?: string) {
  switch (adapter) {
    case 'shelfmark': return 'http://shelfmark:8084';
    case 'sabnzbd': return 'http://sabnzbd:8080/api';
    case 'nzbget': return 'http://nzbget:6789/jsonrpc';
    case 'qbittorrent': return 'http://qbittorrent:8080/';
    case 'transmission': return 'http://transmission:9091/transmission/rpc';
    case 'newznab':
      if (preset === 'prowlarr') return 'http://prowlarr:9696/1/api';
      if (preset === 'jackett') return 'http://jackett:9117/api/v2.0/indexers/all/results/torznab/api';
      return 'https://indexer.example/api';
    default: return 'https://…';
  }
}

/** Where a failed action's message belongs. Each one is rendered beside the
 *  control that caused it: a message at the top of the page for a switch far
 *  down it is a message the administrator does not connect to what they did. */
type ActionScope = 'feature' | 'connection' | 'grant' | 'queue' | 'books';

export function AdminAcquisition() {
  const t = useT();
  const announce = useAnnouncer();
  const queryClient = useQueryClient();
  const formId = useId();
  const reasonText = useRuntimeReasonText();
  const protocolErrorText = useAcquisitionErrorText();

  const [draft, setDraft] = useState(EMPTY_CONNECTION);
  const [adapter, setAdapter] = useState('opds');
  const isClient = CLIENT_ADAPTERS.includes(adapter);
  const passwordClient = ['nzbget', 'qbittorrent', 'transmission'].includes(adapter);
  const [editing, setEditing] = useState<string | null>(null);
  const [loadedPolicy, setLoadedPolicy] = useState<{ endpoint: string; local: boolean; revision: number } | null>(null);
  const [downloadOrigins, setDownloadOrigins] = useState('');
  const [trackerOrigins, setTrackerOrigins] = useState('');
  const [deleting, setDeleting] = useState<string | null>(null);
  const formHeading = useRef<HTMLHeadingElement>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [actionErrors, setActionErrors] = useState<Partial<Record<ActionScope, string>>>({});
  // Until the administrator decides it, the address does.
  const [localChosen, setLocalChosen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const rowId = (id: string) => `${formId}-row-${id}`;
  const showRow = (id: string) => requestAnimationFrame(() =>
    document.getElementById(rowId(id))?.scrollIntoView({ block: 'center' }));
  const [probes, setProbes] = useState<Record<string, AcquisitionProbe | { error: string }>>({});

  const failed = (scope: ActionScope, message: string) =>
    setActionErrors((current) => ({ ...current, [scope]: message }));
  const succeeded = (scope: ActionScope) =>
    setActionErrors((current) => {
      if (!(scope in current)) return current;
      const next = { ...current };
      delete next[scope];
      return next;
    });

  const settings = useQuery({ queryKey: ['acquisition', 'admin', 'settings'], queryFn: getAcquisitionSettings });
  const connections = useQuery({ queryKey: ['acquisition', 'admin', 'connections'], queryFn: getAcquisitionConnections });

  const enabled = !!settings.data?.enabled;
  const migration = settings.data?.migration_status;

  // The grants and approval endpoints answer 404 while the feature is off, so
  // don't ask for them until it is on.
  const grants = useAcquisitionGrants(enabled);
  const queue = useQuery({
    queryKey: ['acquisition', 'admin', 'queue'],
    queryFn: getAcquisitionApprovalQueue,
    enabled,
    refetchInterval: enabled ? 10000 : false,
  });

  const requested = useQuery({
    queryKey: REQUESTED_BOOKS, queryFn: getRequestedBooks, enabled, refetchInterval: enabled ? 10000 : false,
  });
  const requestedRows = requested.data?.wishes ?? [];
  const fewRequested = useFewRequests(requestedRows);

  const refresh = (...keys: string[]) => {
    for (const key of keys) void queryClient.invalidateQueries({ queryKey: ['acquisition', 'admin', key] });
  };

  const toggleFeature = useMutation({
    mutationFn: setAcquisitionSettings,
    onSuccess: (state, change) => {
      succeeded('feature');
      queryClient.setQueryData(['acquisition', 'admin', 'settings'], state);
      refresh('grants', 'queue', 'connections');
      // The nav gate and the user page both read /me and the user bootstrap.
      void queryClient.invalidateQueries({ queryKey: ['me'] });
      void queryClient.invalidateQueries({ queryKey: ['acquisition', 'bootstrap'] });
      announce(change.enabled === undefined ? t('Saved.') : state.enabled ? t('Book sources are on.') : t('Book sources are off.'));
    },
    onError: (error) => {
      failed('feature', errorCode(error) === 'needs_review'
        ? t('Legacy acquisition permissions need review before this can be switched on.')
        : t('The setting could not be changed.'));
      // The switch is drawn from server state, so re-read it rather than leave
      // the checkbox showing a change that did not happen.
      refresh('settings');
    },
  });

  const resetForm = () => {
    setDraft(EMPTY_CONNECTION);
    setEditing(null); setLoadedPolicy(null); setDownloadOrigins(''); setTrackerOrigins('');
    setAdapter('opds'); setFormError(null); setLocalChosen(false); setMoreOpen(false);
  };

  // What an administrator does next with every new connection: test it, and
  // switch it on when it works. One that fails stays off and says why.
  const tryOut = useMutation({
    mutationFn: async ({ id, adapter: kind, switchOn }: { id: string; adapter: string; switchOn: boolean }) => {
      setProbes(({ [id]: _old, ...rest }) => rest);
      await queryClient.invalidateQueries({ queryKey: ['acquisition', 'admin', 'connections'] });
      showRow(id);
      let result: AcquisitionProbe;
      try {
        result = await probeAcquisitionConnection(id);
      } catch (error) {
        setProbes((current) => ({ ...current, [id]: { error: probeErrorText(errorCode(error), { adapter: kind }) } }));
        return;
      }
      setProbes((current) => ({ ...current, [id]: result }));
      if (switchOn) await setAcquisitionConnectionEnabled(id, true);
      announce(switchOn ? t('Connection works and is switched on.') : t('Connection works.'));
    },
    onError: () => failed('connection', t('The catalog could not be changed.')),
    // Its answer made the row taller; keep all of it on the screen.
    onSettled: (_result, _error, { id }) => { refresh('connections'); showRow(id); },
  });

  // Free books in one press: the catalog, its test and the feature itself.
  const addGutenberg = useMutation({
    mutationFn: async () => {
      if (!enabled && !settings.data?.enabled_managed) await toggleFeature.mutateAsync({ enabled: true });
      return createAcquisitionConnection(GUTENBERG.label, {
        endpoint: GUTENBERG.endpoint, auth_kind: 'none', username: '', secret: '',
        allow_private_network: false, allow_mobi: false,
      });
    },
    onSuccess: (row) => { succeeded('connection'); tryOut.mutate({ id: row.id, adapter: 'opds', switchOn: true }); },
    onError: () => failed('connection', t('The catalog could not be changed.')),
  });

  const addConnection = useMutation({
    mutationFn: async () => {
      const value: Partial<AcquisitionConnectionInput> = {
        endpoint: draft.endpoint.trim(), auth_kind: draft.auth_kind,
        username: draft.auth_kind === 'basic' ? draft.username : '',
      };
      if (!editing || loadedPolicy?.local !== draft.allow_private_network || loadedPolicy?.endpoint !== draft.endpoint.trim()) {
        value.allow_private_network = draft.allow_private_network;
      }
      if (!editing || draft.secret) value.secret = (adapter === 'opds' || adapter === 'transmission') && draft.auth_kind === 'none' ? '' : draft.secret;
      if (adapter === 'opds' || adapter === 'shelfmark' || isClient) value.allow_mobi = draft.allow_mobi === true;
      if (adapter === 'newznab') Object.assign(value, { category: draft.category, client_id: draft.client_id, preset: draft.preset, download_origins: downloadOrigins.split(',').map((item) => item.trim()).filter(Boolean), tracker_origins: trackerOrigins.split(',').map((item) => item.trim()).filter(Boolean) });
      if (isClient) Object.assign(value, { category: draft.category, remote_path: draft.remote_path, local_path: draft.local_path });
      const label = draft.label.trim() || defaultName(adapter, draft.preset, draft.endpoint);
      if (editing) {
        const wasOn = !!connections.data?.connections.find((row) => row.id === editing)?.enabled;
        await editAcquisitionConnection(editing, label, value, loadedPolicy?.revision);
        return { id: editing, adapter, switchOn: wasOn };
      }
      const row = await createAcquisitionConnection(label, value as AcquisitionConnectionInput, adapter);
      return { id: row.id, adapter, switchOn: true };
    },
    onSuccess: (saved) => {
      resetForm();
      refresh('connections');
      if (saved.id) tryOut.mutate(saved);
    },
    onError: (error) => {
      const code = errorCode(error);
      if (code === 'credential_required_for_new_origin') {
        setFormError(t('Re-enter the credential when changing the connection to a different server.'));
      } else if (code === 'connection_changed') {
        setFormError(t('Connection changed. Reload its settings before saving.'));
      } else if (code === 'conflict') {
        setFormError(t('Finish or cancel outstanding requests before editing this connection.'));
      } else if (code === 'needs_review') {
        setFormError(t('Legacy acquisition permissions need review before a catalog can be added.'));
      } else if (code === 'private_network_not_allowed') {
        setFormError(t('That address cannot be reached on a local network. Loopback, link-local and cloud metadata addresses are never allowed.'));
      } else {
        setFormError(t('Check the address and the sign-in details.'));
      }
    },
  });

  const loadConnection = useMutation({
    mutationFn: getAcquisitionConnection,
    onSuccess: (row) => {
      succeeded('connection');
      setEditing(row.id); setAdapter(row.adapter); setFormError(null);
      setLoadedPolicy({ endpoint: row.config.endpoint, local: !!row.config.private_origins?.length, revision: row.revision });
      setDownloadOrigins(row.config.download_origins?.join(', ') ?? '');
      setTrackerOrigins(row.config.tracker_origins?.join(', ') ?? '');
      setDraft({ ...EMPTY_CONNECTION, ...row.config, label: row.label, secret: '',
        allow_private_network: !!row.config.private_origins?.length });
      setLocalChosen(true);
      setMoreOpen(!!row.config.allow_mobi || !!row.config.download_origins?.length || !!row.config.tracker_origins?.length);
      requestAnimationFrame(() => { formHeading.current?.focus(); formHeading.current?.scrollIntoView({ block: 'center' }); });
    },
    onError: () => failed('connection', t('The connection settings could not be loaded.')),
  });
  const removeConnection = useMutation({
    mutationFn: deleteAcquisitionConnection,
    onSuccess: () => { setDeleting(null); refresh('connections'); announce(t('Connection deleted.')); },
    onError: () => failed('connection', t('The connection could not be deleted. Finish or cancel outstanding requests first.')),
  });
  const reject = useMutation({
    mutationFn: rejectAcquisitionJob,
    onSuccess: () => { succeeded('queue'); refresh('queue'); void queryClient.invalidateQueries({ queryKey: ['me'] }); announce(t('Request rejected.')); },
    onError: () => { failed('queue', t('The request could not be rejected. It may have already moved on.')); refresh('queue'); },
  });

  const decline = useMutation({
    mutationFn: declineBookWish,
    onSuccess: () => { succeeded('books'); void queryClient.invalidateQueries({ queryKey: ['me'] }); announce(t('Request rejected.')); },
    onError: () => failed('books', t('The request could not be rejected. It may have already moved on.')),
    onSettled: () => refresh('wishes'),
  });

  const toggleConnection = useMutation({
    mutationFn: (variables: { id: string; enabled: boolean }) =>
      setAcquisitionConnectionEnabled(variables.id, variables.enabled),
    onSuccess: () => { succeeded('connection'); refresh('connections'); },
    onError: (error) => {
      const code = errorCode(error);
      failed('connection',
        // Switching a catalog on re-checks the migration, so this is the
        // likeliest refusal, not a missing row.
        code === 'needs_review' ? t('Legacy acquisition permissions need review before a catalog can be made available.')
          : code === 'not_found' ? t('That catalog no longer exists.')
            : t('The catalog could not be changed.'));
      refresh('connections');
    },
  });

  const probeErrorText = (code: string | undefined, connection?: { adapter: string }) => {
    const kind = connection?.adapter ?? '';
    switch (code) {
      case 'needs_auth':
        if (kind === 'opds') return t('The other server asks for a sign-in, or did not accept this one. Edit the connection and check the username and password or the token.');
        if (kind === 'sabnzbd') return t('SABnzbd refused the request. Check the API key. If it is right, add the host name from the address to host_whitelist, in SABnzbd under Config → Special.');
        return t('The other server did not accept the API key or password. Edit the connection and enter it again.');
      case 'network_not_allowed': return t('This connection is not allowed to reach that address. If it is on your own network, edit the connection and turn on “This connection is on my home or local network”.');
      case 'source_unreachable':
      case 'transfer_timeout': return t('Nothing answered at that address. Check the address and the port, and that the other server is running.');
      case 'not_a_catalog': return t('That address answered, but not with an OPDS catalog. Many servers keep theirs at an address ending in /opds.');
      case 'wrong_endpoint': return t('That address answered, but not the way this connection type should. The address usually looks like {example}', { example: endpointExample(kind) });
      case 'client_test_failed': return t('The indexer works, but its download client did not pass its test. Test the download client to see why.');
      case 'client_category_unavailable': return t('The download client has no category with that name. Create it there, or edit the connection and enter one that exists.');
      case 'client_path_mapping_mismatch': return t('The download client saves this category to a different folder. Edit the connection and check “Completed folder as the download client sees it”.');
      case 'completed_path_unreadable': return t('CWNG cannot open the folder entered under “Same completed folder inside CWNG”. Mount the download client’s completed folder into the CWNG container and enter that path.');
      case 'source_unavailable': return t('The connection did not answer with a response we can read.');
      case undefined: return t('The connection test failed.');
      default: return protocolErrorText(code);
    }
  };

  const probe = useMutation({
    mutationFn: probeAcquisitionConnection,
    onSuccess: (result, id) => {
      setProbes((current) => ({ ...current, [id]: result }));
      announce(t('Connection works.'));
    },
    onError: (error, id) => {
      setProbes((current) => ({
        ...current,
        [id]: { error: probeErrorText(errorCode(error), connections.data?.connections.find((row) => row.id === id)) },
      }));
    },
  });

  const grant = useSetAcquisitionGrant();
  const changeGrant = (variables: { id: number; access: boolean; auto_approve: boolean }) => grant.mutate(variables, {
    onSuccess: () => succeeded('grant'),
    // Every AdmissionError flattens to invalid_request on the wire, so the
    // client cannot tell "auto-approve without access" (which is never sent)
    // from "the feature was switched off underneath you" — which is the one
    // that actually happens. Don't assert a cause the response does not carry.
    onError: () => failed('grant', t('That permission could not be changed. Check that book sources are still switched on, then try again.')),
  });

  const approve = useMutation({
    mutationFn: approveAcquisitionJob,
    onSuccess: () => { succeeded('queue'); refresh('queue'); void queryClient.invalidateQueries({ queryKey: ['me'] }); announce(t('Request approved.')); },
    onError: (error) => {
      const code = errorCode(error);
      failed('queue',
        code === 'forbidden' ? t('That account is no longer allowed to request books.')
          : code === 'not_found' ? t('That request is no longer waiting.')
            : code === 'conflict' ? t('That request has already moved on.')
              : t('The request could not be approved.'));
      refresh('queue');
    },
  });

  const layout = {
    width: 'text', title: t('Book sources'), icon: PAGE_ICONS.bookSources,
    back: { href: '/admin', label: t('Admin') },
    hint: t('Let people find books in a catalog, or through an indexer and a download client, and request them. A requested book is added to this library.'),
  } as const;
  if (settings.isLoading) return <PageLayout {...layout}><SpinnerCentered /></PageLayout>;

  // Without the settings payload every control below is drawn from `undefined`
  // — the feature reads as off, the migration reads as not-ready, and every
  // switch is disabled. That is indistinguishable from a correctly configured
  // server with the feature deliberately off, so say what happened instead of
  // showing a page that quietly lies about the state of the instance.
  //
  // Only when there is nothing to draw, though. A refresh-on-focus that fails
  // behind a page the administrator is already using must not replace it: the
  // settings it is showing are stale, not absent, and that case is handled
  // below with a message that leaves the page standing.
  // `hasData` is tested on the payload, never on `isSuccess`. query-core sets
  // `status: 'error'` on a background failure while deliberately keeping the
  // previous `data` — so `isSuccess` goes false with perfectly good settings
  // still in hand, and keying off it would tear the page down for exactly the
  // transient failure this branch exists to survive.
  const settingsView = acquisitionSectionView({
    isLoading: settings.isLoading,
    isError: settings.isError,
    hasData: settings.data !== undefined,
    isEmpty: false,
  });

  if (settingsView.body === 'error') {
    return (
      <PageLayout {...layout}>
        <SectionError
          message={errorCode(settings.error) === 'forbidden'
            ? t('This account is no longer an administrator.')
            : t('These settings could not be loaded, so nothing on this page can be trusted yet.')}
          onRetry={() => void settings.refetch()}
          retrying={settings.isFetching}
        />
      </PageLayout>
    );
  }

  const runtime = settings.data?.runtime;
  const rows = connections.data?.connections ?? [];
  const needsClient = adapter === 'newznab' && !rows.some((row) => CLIENT_ADAPTERS.includes(row.adapter));
  const connectionsView = acquisitionSectionView({
    isLoading: connections.isLoading,
    isError: connections.isError,
    hasData: connections.data !== undefined,
    isEmpty: rows.length === 0,
  });

  const grantRows = grants.data?.users ?? [];
  const grantsView = acquisitionSectionView({
    enabled,
    isLoading: grants.isLoading,
    isError: grants.isError,
    hasData: grants.data !== undefined,
    isEmpty: grantRows.length === 0,
  });

  const queueRows = queue.data?.jobs ?? [];
  const queueView = acquisitionSectionView({
    enabled,
    isLoading: queue.isLoading,
    isError: queue.isError,
    hasData: queue.data !== undefined,
    isEmpty: queueRows.length === 0,
  });

  // Only an actual directory is evidence about who exists. Built from the
  // payload rather than from the map being non-empty, so the queue — which
  // loads independently and can answer first — cannot report a live account as
  // deleted while the directory is still on its way. A stale-but-present
  // directory still answers the question better than a guess does.
  const ownerNames = new Map(grantRows.map((user) => [user.id, user.name]));

  return (
    <PageLayout {...layout}>
      {/* Reached only with settings still on screen from an earlier, good
          read. The page stays up — losing it to a transient refresh failure
          would cost the administrator more than the staleness does — but the
          switches below are no longer confirmed by the server, so say so. */}
      {settingsView.showError && (
        <SectionError
          message={t('These settings could not be refreshed, so what is shown may be out of date.')}
          onRetry={() => void settings.refetch()}
          retrying={settings.isFetching}
        />
      )}

      {/* Shown when there is something to approve OR when we could not find
          out. The old condition was "more than zero rows", and a failed read
          produces zero rows — so a 502 on this endpoint silently removed the
          entire approval queue and the administrator was never told that
          people were waiting. An genuinely empty queue stays hidden. */}
      {enabled && (queueView.body === 'ready' || queueView.showError) && (
        <section className={styles.card} aria-labelledby={`${formId}-queue`}>
          <h2 id={`${formId}-queue`}>{t('Waiting for approval')}</h2>
          {actionErrors.queue && <p className={styles.bad} role="alert">{actionErrors.queue}</p>}
          {queueView.showError && (
            <SectionError
              message={t('The approval queue could not be loaded, so requests may be waiting unseen.')}
              onRetry={() => void queue.refetch()}
              retrying={queue.isFetching}
            />
          )}
          <ul className={styles.grants} role="list">
            {queueRows.map((job) => {
              // Approving is a decision about a person as much as a book, so
              // name the requester. The grants list is the only place their
              // display name exists, and it is a separate request that can
              // still be in flight — so "we do not know yet" is kept distinct
              // from "this account is gone". Claiming the latter about a live
              // user is a statement an administrator may act on.
              const requester = acquisitionRequesterLabel({
                ownerId: job.owner_id, names: ownerNames, resolved: grants.data !== undefined,
              });
              return (
                <li key={job.id} className={styles.grantRow}>
                  <span className={styles.queueName}>
                    {job.title || t('Untitled book')}
                    <span className={styles.queueRequester}>
                      {requester.kind === 'named'
                        ? t('Requested by {name}', { name: requester.name })
                        : requester.kind === 'removed'
                          ? t('Requested by a removed account')
                          : grants.isError
                            ? t('Could not look up who asked')
                            : t('Looking up who asked…')}
                    </span>
                  </span>
                  <button
                    type="button"
                    className={styles.primary}
                    disabled={isRowPending(approve.isPending, approve.variables, job.id) || isRowPending(reject.isPending, reject.variables, job.id)}
                    onClick={() => approve.mutate(job.id)}
                  >
                    {t('Approve')}
                  </button>
                  <button type="button" className={styles.secondary}
                    disabled={isRowPending(approve.isPending, approve.variables, job.id) || isRowPending(reject.isPending, reject.variables, job.id)}
                    onClick={() => reject.mutate(job.id)}>{t('Reject')}</button>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {enabled && (requestedRows.length > 0 || requested.isError || actionErrors.books) && (
        <section className={styles.card} aria-labelledby={`${formId}-books`}>
          <h2 id={`${formId}-books`}>{t('Requested books')}</h2>
          <p className={styles.hint}>{t('CWNG looks for these books every day.')}</p>
          {actionErrors.books && <p className={styles.bad} role="alert">{actionErrors.books}</p>}
          {requested.isError && <SectionError
            message={t('The approval queue could not be loaded, so requests may be waiting unseen.')}
            onRetry={() => void requested.refetch()} retrying={requested.isFetching} />}
          <ul className={styles.grants} role="list">
            {fewRequested.shown.map((wish) => (
              <li key={wish.id} className={styles.grantRow}>
                <span className={styles.queueName}>
                  {wish.title}
                  {wish.author && <span className={styles.queueRequester}>{wish.author}</span>}
                  <span className={styles.queueRequester}>
                    {[wish.requested_by ? t('Requested by {name}', { name: wish.requested_by }) : t('Requested by a removed account'),
                      wish.job_id ? t('The last file failed') : wish.searched_at !== null && (wish.found ? t('Files found: {count}', { count: wish.found }) : t('Not found yet'))]
                      .filter(Boolean).join(' · ')}
                  </span>
                </span>
                <span className={styles.queueActions}>
                  <Link href={`/find-books?wish=${wish.id}`} className={wish.searched_at && !wish.found ? styles.secondary : styles.primary}>
                    {wish.searched_at && !wish.found ? t('Search now') : t('Choose a file')}
                  </Link>
                  <button type="button" className={styles.secondary} disabled={isRowPending(decline.isPending, decline.variables, wish.id)}
                    onClick={() => decline.mutate(wish.id)}>{t('Reject')}</button>
                </span>
              </li>
            ))}
            {fewRequested.more > 0 && <li><button type="button" className={styles.secondary} onClick={fewRequested.showAll}>
              {t('Show all {n}', { n: fewRequested.more })}</button></li>}
          </ul>
        </section>
      )}

      {migration === 'needs_review' && (
        <div className={styles.notice} role="status">
          <AlertTriangle size={16} aria-hidden="true" focusable={false} />
          <p>{t('This database carries permissions from the old experimental Store. They need review before book sources can be switched on.')}</p>
        </div>
      )}
      {migration === 'unavailable' && (
        <div className={styles.notice} role="status">
          <AlertTriangle size={16} aria-hidden="true" focusable={false} />
          <p>{t('The acquisition tables are not ready. Restart the server, then reload this page.')}</p>
        </div>
      )}

      <section className={styles.card} aria-labelledby={`${formId}-feature`}>
        <h2 id={`${formId}-feature`}>{t('Feature')}</h2>
        <label className={styles.switchRow}>
          <input
            type="checkbox"
            checked={enabled}
            disabled={settings.data?.enabled_managed || migration !== 'ready' || toggleFeature.isPending}
            onChange={(event) => toggleFeature.mutate({ enabled: event.target.checked })}
          />
          <span>
            <span className={styles.switchLabel}>{t('Allow requests from book sources')}</span>
            <span className={styles.hint}>{settings.data?.enabled_managed ? t('Set in the config file') : t('Off by default. Nothing is fetched and no permission changes until you turn this on.')}</span>
          </span>
        </label>

        {enabled && <label className={styles.switchRow}>
          <input
            type="checkbox"
            checked={!!settings.data?.book_requests}
            disabled={toggleFeature.isPending}
            onChange={(event) => toggleFeature.mutate({ book_requests: event.target.checked })}
          />
          <span>
            <span className={styles.switchLabel}>{t('People request a book, you choose the file')}</span>
            <span className={styles.hint}>{t('For everyone who needs approval. They no longer see the files a source has for a book.')}</span>
          </span>
        </label>}

        {actionErrors.feature && <p className={styles.bad} role="alert">{actionErrors.feature}</p>}

        {runtime && (runtime.available ? enabled && (
          <p className={styles.status} data-ok={true}>{t('Ready to run requests.')}</p>
        ) : (
          <div className={styles.status} data-ok={false}>
            <p>{t('Requests cannot run yet:')}</p>
            {/* The administrator is the person who can actually fix these, so
                they get the sentence, not the machine code they used to get.
                role="list" is explicit because the global reset sets
                list-style:none, which drops list semantics in Safari/VoiceOver
                and would announce these as loose text. */}
            <ul className={styles.reasons} role="list">
              {runtime.reasons.map((reason) => <li key={reason}>{reasonText(reason)}</li>)}
            </ul>
          </div>
        ))}
      </section>

      <section className={styles.card} aria-labelledby={`${formId}-connections`}>
        <h2 id={`${formId}-connections`}>{t('Catalogs and download clients')}</h2>

        {settings.data?.file_warnings?.map((warning) => (
          <p key={warning} className={`${styles.bad} ${styles.fileWarning}`} role="alert">{t('Check the config file')} · {warning}</p>
        ))}
        {actionErrors.connection && <p className={styles.bad} role="alert">{actionErrors.connection}</p>}

        {connectionsView.showError && (
          <SectionError
            message={t('The catalogs could not be loaded.')}
            onRetry={() => void connections.refetch()}
            retrying={connections.isFetching}
          />
        )}

        {connectionsView.body === 'loading' ? <SpinnerCentered size={24} />
          : connectionsView.body === 'empty' ? (
          <p className={styles.hint}>
            {t('No catalogs yet.')}{' '}
            {t('Start with free books: more than 70,000 from Project Gutenberg, no account needed.')}
            <button type="button" className={styles.secondary}
              disabled={migration !== 'ready' || addGutenberg.isPending}
              onClick={() => addGutenberg.mutate()}>
              <Plus size={15} aria-hidden="true" focusable={false} /> {t('Add Project Gutenberg')}
            </button>
          </p>
        ) : connectionsView.body === 'ready' ? (
          <ul className={styles.connections} role="list">
            {rows.map((connection) => {
              const result = probes[connection.id];
              return (
                <li key={connection.id} id={rowId(connection.id)} className={styles.connection}>
                  <div className={styles.connectionMain}>
                    <p className={styles.connectionLabel}>{connection.label}</p>
                    <p className={styles.hint}>{connection.adapter.toUpperCase()}</p>
                    {connection.file_managed && <p className={styles.hint}>{t('Set in the config file')}</p>}
                    {isRowPending(tryOut.isPending, tryOut.variables?.id, connection.id) && !result ? (
                      <p className={styles.hint} role="status">{t('Testing the connection…')}</p>
                    ) : result && 'error' in result ? (
                      // A failed test announces, the same way a successful one
                      // does. Without this the administrator who is listening
                      // rather than looking hears confirmation of success and
                      // silence on failure.
                      <p className={styles.bad} role="alert">{result.error}</p>
                    ) : result ? (
                      <p className={styles.ok}>
                        <CheckCircle2 size={14} aria-hidden="true" focusable={false} />
                        {t('{title} — {protocol}{search}', {
                          title: result.title || t('Untitled catalog'),
                          protocol: result.protocol.toUpperCase(),
                          search: result.search_advertised ? t(', search supported') : '',
                        })}
                      </p>
                    ) : (
                      <p className={styles.hint}>{t('Not tested in this session.')}</p>
                    )}
                  </div>
                  <div className={styles.connectionActions}>
                    <button type="button" className={styles.secondary}
                      aria-label={t('Edit {name}', { name: connection.label })}
                      disabled={connection.file_managed || loadConnection.isPending}
                      onClick={() => loadConnection.mutate(connection.id)}>{t('Edit')}</button>
                    <button type="button" className={styles.secondary}
                      aria-label={t('Delete {name}', { name: connection.label })}
                      disabled={connection.file_managed} onClick={() => setDeleting(connection.id)}>{t('Delete')}</button>
                    <button
                      type="button"
                      className={styles.secondary}
                      // Only this catalog's test, not every catalog's.
                      disabled={isRowPending(probe.isPending, probe.variables, connection.id)}
                      onClick={() => probe.mutate(connection.id)}
                    >
                      {t('Test connection')}
                    </button>
                    <label className={styles.inlineSwitch}>
                      <input
                        type="checkbox"
                        checked={connection.enabled}
                        // Withdrawing a catalog is a safety control: the server
                        // refuses only the enable direction while the migration
                        // is unresolved, so only that direction is blocked here.
                        disabled={connection.file_managed || connectionSwitchDisabled({
                          currentlyEnabled: connection.enabled,
                          migrationStatus: migration,
                          pending: isRowPending(
                            toggleConnection.isPending, toggleConnection.variables?.id, connection.id,
                          ),
                        })}
                        onChange={(event) => toggleConnection.mutate({ id: connection.id, enabled: event.target.checked })}
                      />
                      <span>{['sabnzbd', 'nzbget', 'qbittorrent', 'transmission'].includes(connection.adapter) ? t('Enabled') : t('Available to users')}</span>
                    </label>
                  </div>
                  {!connection.file_managed && deleting === connection.id && <div className={styles.connectionActions}>
                    <p>{t('Delete this connection and its saved credentials? Request history is kept.')}</p>
                    <button type="button" className={styles.secondary} disabled={removeConnection.isPending}
                      onClick={() => removeConnection.mutate(connection.id)}>{t('Confirm deletion')}</button>
                    <button type="button" className={styles.secondary} onClick={() => setDeleting(null)}>{t('Keep connection')}</button>
                  </div>}
                </li>
              );
            })}
          </ul>
        ) : null}

        {enabled && rows.some((row) => row.enabled && !CLIENT_ADAPTERS.includes(row.adapter)) && (
          <p className={styles.hint}>
            {t('Ready to use.')} <Link href="/find-books">{t('Open Find books')}</Link>
          </p>
        )}

        <form
          className={styles.form}
          onSubmit={(event) => { event.preventDefault(); addConnection.mutate(); }}
        >
          <h3 ref={formHeading} tabIndex={-1}>{editing ? t('Edit connection') : t('Add a connection')}</h3>
          {editing && <p className={styles.hint}>{t('Leave the credential blank to keep it. Saving tests the connection again. People who had search results open have to search again.')}</p>}
          {needsClient && <p className={styles.hint} role="status">
            {t('An indexer finds books, and a download client fetches them. Add your download client first.')}
          </p>}
          {adapter === 'shelfmark' && <p className={styles.hint}>
            {t('Shelfmark finds and downloads the book, and CWNG fetches the finished file from it. Needs Shelfmark 1.5 or newer.')}
          </p>}
          <div className={styles.fields}>
            <label className={styles.field}>
              <span>{t('Connection type')}</span>
              <select aria-invalid={formError ? true : undefined} aria-describedby={formError ? `${formId}-error` : undefined} value={adapter} disabled={!!editing} onChange={(event) => {
                setAdapter(event.target.value); setLocalChosen(false);
                setDraft({ ...EMPTY_CONNECTION, label: draft.label, endpoint: '', category: ['opds', 'newznab'].includes(event.target.value) ? '7020' : 'books', auth_kind: ['nzbget', 'qbittorrent', 'transmission'].includes(event.target.value) ? 'basic' : event.target.value === 'shelfmark' ? 'bearer' : 'none',
                  // A download client nearly always runs next to CWNG.
                  allow_private_network: CLIENT_ADAPTERS.includes(event.target.value) });
              }}>
                <option value="opds">{t('OPDS catalog')}</option>
                <option value="newznab">{t('Newznab / Torznab indexer')}</option>
                <option value="shelfmark">Shelfmark</option>
                <option value="sabnzbd">{t('SABnzbd download client')}</option>
                <option value="nzbget">{t('NZBGet download client')}</option>
                <option value="qbittorrent">{t('qBittorrent download client')}</option>
                <option value="transmission">{t('Transmission download client')}</option>
              </select>
            </label>
            <label className={styles.field}>
              <span>{t('Name')}</span>
              <input
                aria-invalid={formError ? true : undefined}
                aria-describedby={formError ? `${formId}-error` : undefined}
                value={draft.label}
                maxLength={200}
                placeholder={PRODUCT_NAMES[adapter] ?? t('Optional')}
                onChange={(event) => setDraft({ ...draft, label: event.target.value })}
              />
            </label>
            <label className={styles.field}>
              <span>{adapter === 'opds' ? t('Catalog address') : adapter === 'shelfmark' ? t('Shelfmark address') : t('API endpoint')}</span>
              <input
                aria-invalid={formError ? true : undefined}
                aria-describedby={formError ? `${formId}-error` : undefined}
                type="url"
                inputMode="url"
                value={draft.endpoint}
                required
                placeholder={endpointExample(adapter, draft.preset)}
                onChange={(event) => setDraft({ ...draft, endpoint: event.target.value,
                  allow_private_network: localChosen ? draft.allow_private_network
                    : isClient || isLocalAddress(event.target.value) })}
              />
            </label>
            {adapter === 'newznab' && <>
              <label className={styles.field}><span>{t('Indexer preset')}</span>
                <select aria-invalid={formError ? true : undefined} aria-describedby={formError ? `${formId}-error` : undefined} value={draft.preset} onChange={(event) => setDraft({ ...draft, preset: event.target.value as AcquisitionConnectionInput['preset'] })}>
                  <option value="newznab">Newznab</option><option value="torznab">Torznab</option>
                  <option value="prowlarr">Prowlarr</option><option value="jackett">Jackett</option>
                </select>
              </label>
              <label className={styles.field}><span>{t('Download client')}</span>
                <select aria-invalid={formError ? true : undefined} aria-describedby={formError ? `${formId}-error` : undefined} value={draft.client_id} required onChange={(event) => setDraft({ ...draft, client_id: event.target.value })}>
                  <option value="">{t('Choose a download client connection')}</option>
                  {rows.filter((row) => ['sabnzbd', 'nzbget', 'qbittorrent', 'transmission'].includes(row.adapter)).map((row) => <option key={row.id} value={row.id}>{row.label}</option>)}
                </select>
              </label>
            </>}
            {adapter !== 'opds' && adapter !== 'shelfmark' && <label className={styles.field}><span>{isClient ? t('Client category or label') : t('Book category ID')}</span>
              <input aria-invalid={formError ? true : undefined} aria-describedby={formError ? `${formId}-error` : undefined} value={draft.category} required onChange={(event) => setDraft({ ...draft, category: event.target.value })} />
            </label>}
            {isClient && <>
              <label className={styles.field}><span>{t('Completed folder as the download client sees it')}</span>
                <input aria-invalid={formError ? true : undefined} aria-describedby={formError ? `${formId}-error` : undefined} value={draft.remote_path} required placeholder="/downloads/complete" onChange={(event) => setDraft({ ...draft, remote_path: event.target.value })} />
              </label>
              <label className={styles.field}><span>{t('Same completed folder inside CWNG')}</span>
                <input aria-invalid={formError ? true : undefined} aria-describedby={formError ? `${formId}-error` : undefined} value={draft.local_path} required placeholder="/downloads/complete" onChange={(event) => setDraft({ ...draft, local_path: event.target.value })} />
              </label>
            </>}
            {(adapter === 'opds' || adapter === 'transmission') && <label className={styles.field}>
              <span>{t('Sign-in')}</span>
              <select
                value={draft.auth_kind}
                onChange={(event) => setDraft({
                  ...draft,
                  auth_kind: event.target.value as AcquisitionConnectionInput['auth_kind'],
                })}
              >
                <option value="none">{t('None')}</option>
                <option value="basic">{t('Username and password')}</option>
                {adapter === 'opds' && <option value="bearer">{t('Token')}</option>}
              </select>
            </label>}
            {draft.auth_kind === 'basic' && (
              <label className={styles.field}>
                <span>{t('Username')}</span>
                <input
                aria-invalid={formError ? true : undefined}
                aria-describedby={formError ? `${formId}-error` : undefined}
                  value={draft.username}
                  autoComplete="off"
                  onChange={(event) => setDraft({ ...draft, username: event.target.value })}
                />
              </label>
            )}
            {((adapter !== 'opds' && !passwordClient) || draft.auth_kind !== 'none') && (
              <div className={styles.field}>
                <label htmlFor={`${formId}-secret`}>{adapter !== 'opds' && !passwordClient ? t('API key') : draft.auth_kind === 'basic' ? t('Password') : t('Token')}</label>
                <PasswordInput
                  id={`${formId}-secret`}
                  aria-invalid={formError ? true : undefined}
                  aria-describedby={formError ? `${formId}-error` : undefined}
                  value={draft.secret}
                  autoComplete="new-password"
                  onChange={(event) => setDraft({ ...draft, secret: event.target.value })}
                />
                {adapter === 'shelfmark' && <span className={styles.hint}>{t('The SHELFMARK_API_KEY set on Shelfmark’s container. Leave it empty if your Shelfmark has no sign-in.')}</span>}
              </div>
            )}
          </div>
          <label className={styles.switchRow}>
            <input
                aria-invalid={formError ? true : undefined}
                aria-describedby={formError ? `${formId}-error` : undefined}
              type="checkbox"
              checked={draft.allow_private_network ?? false}
              onChange={(event) => { setLocalChosen(true); setDraft({
                ...draft, allow_private_network: event.target.checked,
              }); }}
            />
            <span>
              <span className={styles.switchLabel}>
                {t('This connection is on my home or local network')}
              </span>
              <span className={styles.hint}>
                {t('Turn this on for a connection running on your own network, such as a catalog, indexer or download client on a 192.168 or 10.x address. It applies to this connection only. Loopback, link-local and cloud metadata addresses are never allowed.')}
              </span>
            </span>
          </label>
          <details className={styles.more} open={moreOpen} onToggle={(event) => setMoreOpen(event.currentTarget.open)}>
            <summary>{t('More options')}</summary>
            {adapter === 'newznab' && <div className={styles.fields}>
              <label className={styles.field}><span>{t('Additional local download origins')}</span>
                <input value={downloadOrigins}
                  placeholder="http://indexer:8090"
                  aria-describedby={`${formId}-origins-hint`}
                  onChange={(event) => setDownloadOrigins(event.target.value)} />
                <span id={`${formId}-origins-hint`}>{t('If Prowlarr redirects to another source on your local network, list its exact origin here. Separate origins with commas. Credentials stay scoped to their original origin.')}</span>
              </label>
              <label className={styles.field}><span>{t('Allowed torrent tracker origins')}</span>
                <input value={trackerOrigins} placeholder="https://tracker.example, udp://tracker.example:6969" aria-invalid={formError ? true : undefined} aria-describedby={`${formId}-trackers-hint${formError ? ` ${formId}-error` : ''}`} onChange={(event) => setTrackerOrigins(event.target.value)} />
                <span id={`${formId}-trackers-hint`}>{t('List the exact HTTP, HTTPS or UDP tracker origins you trust, separated by commas. Torrents using other trackers are blocked. Source credentials are never sent to trackers.')}</span>
              </label>
            </div>}
          {adapter === 'opds' && <label className={styles.switchRow}>
            <input type="checkbox" aria-label={t('Allow direct DRM-free MOBI 6 books')}
              aria-describedby={`${formId}-mobi-hint`}
              checked={draft.allow_mobi === true}
              onChange={(event) => setDraft({ ...draft, allow_mobi: event.target.checked })} />
            <span>
              <span className={styles.switchLabel}>{t('Allow direct DRM-free MOBI 6 books')}</span>
              <span id={`${formId}-mobi-hint`} className={styles.hint}>
                {t('Applies only to this catalog. The server upload-format setting must also allow MOBI. Normal conversion settings apply; without conversion, MOBI can be downloaded but cannot be opened in the web reader. Download clients have a separate format opt-in.')}
              </span>
            </span>
          </label>}
          {(isClient || adapter === 'shelfmark') && <label className={styles.switchRow}>
            <input type="checkbox" aria-label={t('Allow completed DRM-free MOBI 6 books')}
              aria-describedby={`${formId}-client-mobi-hint`}
              checked={draft.allow_mobi === true}
              onChange={(event) => setDraft({ ...draft, allow_mobi: event.target.checked })} />
            <span>
              <span className={styles.switchLabel}>{t('Allow completed DRM-free MOBI 6 books')}</span>
              <span id={`${formId}-client-mobi-hint`} className={styles.hint}>
                {t('Applies only to this download client. The server upload-format setting must also allow MOBI. Normal conversion settings apply; without conversion, MOBI can be downloaded but cannot be opened in the web reader.')}
              </span>
            </span>
          </label>}
          </details>
          {isClient && <p className={styles.hint}>{t('CWNG copies completed books allowed by this connection and the server format settings. It does not move files, delete client jobs, or change seeding limits. NZBGet needs credentials that can read configuration, queue and history. qBittorrent needs an existing category. Transmission uses the configured folder and label.')}</p>}
          {formError && <p id={`${formId}-error`} className={styles.bad} role="alert">{formError}</p>}
          <p className={styles.hint}>
            {t('It is tested as soon as you save it. A new one is switched on when the test passes.')}
          </p>
          <button
            type="submit"
            className={styles.primary}
            disabled={addConnection.isPending || migration !== 'ready'
              || !draft.endpoint.trim() || needsClient}
          >
            <Plus size={15} aria-hidden="true" focusable={false} />
            <span>{editing ? t('Save connection') : t('Add connection')}</span>
          </button>
          {editing && <button type="button" className={styles.secondary} onClick={resetForm}>{t('Cancel editing')}</button>}
        </form>
      </section>

      <section className={styles.card} aria-labelledby={`${formId}-access`}>
        <h2 id={`${formId}-access`}>
          <Users size={16} aria-hidden="true" focusable={false} />
          {t('Who can use it')}
        </h2>
        {actionErrors.grant && <p className={styles.bad} role="alert">{actionErrors.grant}</p>}
        {grantsView.showError && (
          <SectionError
            message={t('The list of people could not be loaded.')}
            onRetry={() => void grants.refetch()}
            retrying={grants.isFetching}
          />
        )}
        {grantsView.body === 'idle' ? (
          <p className={styles.hint}>{t('Turn the feature on to grant access.')}</p>
        ) : grantsView.body === 'loading' ? <SpinnerCentered size={24} />
          : grantsView.body === 'empty' ? (
            <p className={styles.hint}>{t('There are no other accounts on this server yet.')}</p>
          ) : grantsView.body === 'ready' ? (
            <ul className={styles.grants} role="list">
            {grantRows.map((user) => {
              // One grants mutation serves every row; only the account being
              // changed is busy.
              const busy = isRowPending(grant.isPending, grant.variables?.id, user.id);
              return (
              <li key={user.id} className={styles.grantRow}>
                <span className={styles.grantName}>{user.name}</span>
                <label className={styles.inlineSwitch}>
                  <input
                    type="checkbox"
                    checked={user.access}
                    disabled={busy}
                    onChange={(event) => changeGrant({
                      id: user.id, access: event.target.checked, auto_approve: user.auto_approve,
                    })}
                  />
                  <span>{t('Can browse and request')}</span>
                </label>
                <label className={styles.inlineSwitch}>
                  <input
                    type="checkbox"
                    checked={user.auto_approve}
                    disabled={busy || !user.access}
                    onChange={(event) => changeGrant({
                      id: user.id, access: user.access, auto_approve: event.target.checked,
                    })}
                  />
                  <span>{t('No approval needed')}</span>
                </label>
              </li>
              );
            })}
            </ul>
          ) : null}
      </section>
    </PageLayout>
  );
}
