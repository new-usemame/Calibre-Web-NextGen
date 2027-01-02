import type { LucideIcon } from 'lucide-react';
import {
  Archive, BarChart3, Clock, Database, FileText, Files, LayoutList, Mail, Megaphone, Settings, Shield, SlidersHorizontal, Wrench,
} from 'lucide-react';
import { PAGE_ICONS } from './pageIcons';

export interface ContextSidebarItem {
  key: string;
  href: string;
  label: string;
  icon: LucideIcon;
  /** SPA links use Wouter; classic links intentionally perform a full load. */
  spa?: boolean;
  /** A compact disclosure shown on links that leave the SPA for classic UI. */
  classic?: boolean;
  /** Marks the landing item active when no named section hash is selected. */
  defaultForPath?: boolean;
  /** Also active on the pages under this path. */
  under?: string;
}

export interface ContextSidebarGroup {
  key: string;
  label: string;
  items: ContextSidebarItem[];
}

export interface ContextSidebarDefinition {
  key: string;
  label: string;
  matches: (location: string) => boolean;
  groups: ContextSidebarGroup[];
}

const ADMIN_CONTEXT: ContextSidebarDefinition = {
  key: 'admin',
  label: 'Admin navigation',
  matches: (location) => location === '/admin' || location.startsWith('/admin/'),
  groups: [
    {
      key: 'people-devices',
      label: 'People & devices',
      items: [
        {
          key: 'users',
          href: '/admin#user-administration',
          label: 'Users',
          icon: PAGE_ICONS.adminUsers,
          spa: true,
          defaultForPath: true,
          under: '/admin/users/',
        },
        { key: 'write', href: '/admin/email-users', label: 'Email your users', icon: Megaphone, spa: true },
        {
          key: 'devices',
          href: '/admin/devices',
          label: 'Devices',
          icon: PAGE_ICONS.devices,
          spa: true,
        },
      ],
    },
    {
      key: 'configuration',
      label: 'Configuration',
      items: [
        {
          key: 'basic-config',
          href: '/admin/server',
          label: 'Basic settings',
          icon: Settings,
          spa: true,
        },
        {
          key: 'automation',
          href: '/admin/automation',
          label: 'Import and automation',
          icon: PAGE_ICONS.automation,
          spa: true,
        },
        {
          key: 'duplicate-settings',
          href: '/admin/automation#duplicates',
          label: 'Duplicates',
          icon: Files,
          spa: true,
        },
        {
          key: 'scheduled-tasks',
          href: '/admin/automation#scheduled-tasks',
          label: 'Scheduled tasks',
          icon: Clock,
          spa: true,
        },
        {
          key: 'ingest-folder-labels',
          href: '/admin#ingest-folder-labels',
          label: 'Ingest folder labels',
          icon: Settings,
          spa: true,
        },
        {
          key: 'library-settings',
          href: '/admin/library',
          label: 'Library and display',
          icon: SlidersHorizontal,
          spa: true,
        },
        {
          key: 'reader-fonts',
          href: '/admin#reader-fonts',
          label: 'Reader fonts',
          icon: Settings,
          spa: true,
        },
        {
          key: 'cover-flag-repair',
          href: '/admin#cover-flag-repair',
          label: 'Restore missing covers',
          icon: Settings,
          spa: true,
        },
        {
          key: 'moved-files',
          href: '/admin#moved-files',
          label: 'Find moved book files',
          icon: Settings,
          spa: true,
        },
        {
          key: 'email-settings',
          href: '/admin#email-settings',
          label: 'Email server',
          icon: Mail,
          spa: true,
        },
        {
          key: 'security-settings',
          href: '/admin#security-settings',
          label: 'Security',
          icon: Shield,
          spa: true,
        },
        {
          key: 'acquisition-settings',
          href: '/admin/acquisition',
          label: 'Book sources',
          icon: PAGE_ICONS.bookSources,
          spa: true,
        },
        {
          key: 'metadata-cleanup',
          href: '/admin/metadata-cleanup',
          label: 'Metadata clean-up',
          icon: PAGE_ICONS.metadataCleanup,
          spa: true,
        },
      ],
    },
    {
      key: 'server-tools',
      label: 'Server tools',
      items: [
        { key: 'library-location', href: '/admin/library-location', label: 'Library location', icon: Database, spa: true },
        { key: 'statistics', href: '/admin/statistics', label: 'Statistics', icon: BarChart3, spa: true },
        { key: 'logs', href: '/admin/logs', label: 'Logs', icon: FileText, spa: true },
        { key: 'tools', href: '/admin/tools', label: 'Tools', icon: Wrench, spa: true, under: '/admin/hardcover' },
        { key: 'backups', href: '/admin/backups', label: 'Backups', icon: Archive, spa: true },
        { key: 'classic-admin', href: '/admin/view', label: 'More tools', icon: LayoutList, classic: true },
      ],
    },
  ],
};

const CONTEXT_SIDEBARS = [ADMIN_CONTEXT];

export function contextSidebarForLocation(location: string): ContextSidebarDefinition | null {
  return CONTEXT_SIDEBARS.find((context) => context.matches(location)) ?? null;
}
