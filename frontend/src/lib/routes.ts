/**
 * Canonical SPA route table. App.tsx renders these exact patterns and the
 * post-auth redirect classifier matches against the same values, so a classic
 * route can never drift into being treated as a client-side route.
 */
export const SPA_ROUTES = {
  reader: '/read/:id',
  nativeReader: '/view/:id/:format',
  editBook: '/book/:id/edit',
  coverPicker: '/book/:id/cover',
  annotations: '/book/:id/annotations',
  importHighlights: '/import-highlights',
  highlights: '/highlights',
  book: '/book/:id',
  authors: '/authors',
  author: '/authors/:id',
  seriesList: '/series',
  series: '/series/:id',
  tags: '/tags',
  tagGroup: '/tag-group',
  tag: '/tags/:id',
  publishers: '/publishers',
  publisher: '/publishers/:id',
  languages: '/languages',
  language: '/languages/:id',
  ratings: '/ratings',
  rating: '/ratings/:id',
  ccList: '/cc',
  cc: '/cc/:id',
  formats: '/formats',
  format: '/formats/:id',
  shelves: '/shelves',
  shelfNew: '/shelves/new',
  shelfEdit: '/shelf/:id/edit',
  shelf: '/shelf/:id',
  hot: '/hot',
  discover: '/discover',
  rated: '/rated',
  favorites: '/favorites',
  archived: '/archived',
  search: '/search',
  global: '/global',
  connectedDevice: '/device/:id',
  account: '/account',
  libraryRule: '/account/library-rule',
  notifications: '/account/notifications',
  deviceDetail: '/account/devices/:id',
  devices: '/account/devices',
  keptBooks: '/on-this-device',
  readingYear: '/my-year',
  upload: '/upload',
  admin: '/admin',
  adminDevices: '/admin/devices',
  adminServer: '/admin/server',
  adminAutomation: '/admin/automation',
  adminLibrary: '/admin/library',
  adminUser: '/admin/users/:id',
  adminLogs: '/admin/logs',
  adminTools: '/admin/tools',
  adminBackups: '/admin/backups',
  adminStatistics: '/admin/statistics',
  adminLibraryLocation: '/admin/library-location',
  adminWrite: '/admin/email-users',
  adminHardcover: '/admin/hardcover',
  adminAcquisition: '/admin/acquisition',
  adminValueMaps: '/admin/metadata-cleanup',
  adminUserLibrary: '/admin/users/:id/library',
  adminUserLibraryRule: '/admin/users/:id/library/rule',
  findBooks: '/find-books',
  whatsNew: '/whats-new',
  about: '/about',
  tasks: '/tasks',
  table: '/table',
  duplicates: '/duplicates',
  magicNew: '/magic/new',
  magicEdit: '/magic/:id/edit',
  magicView: '/magic/:id',
  magic: '/magic',
  library: '/',
} as const;

export const AUTH_ROUTES = {
  login: '/login',
  magicLink: '/magic-link',
} as const;

export const SPA_ROUTE_PATTERNS = Object.values(SPA_ROUTES);

export type AppRoutePattern =
  | (typeof SPA_ROUTES)[keyof typeof SPA_ROUTES]
  | (typeof AUTH_ROUTES)[keyof typeof AUTH_ROUTES];

export type SpaRouteName = keyof typeof SPA_ROUTES;
