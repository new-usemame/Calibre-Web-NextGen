import { useEffect, useRef } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import type { SidebarLink } from '../lib/api';
import { useT } from '../lib/i18n';
import admin from '../pages/Admin.module.css';
import styles from './SidebarLinksField.module.css';

const MAX_LINKS = 20;

interface Props {
  links: SidebarLink[];
  /** The server refused the list. */
  error: boolean;
  onChange: (links: SidebarLink[]) => void;
}

/** The admin's list of links shown in everyone's sidebar (#1785). */
export function SidebarLinksField({ links, error, onChange }: Props) {
  const t = useT();
  const list = useRef<HTMLUListElement>(null);
  const addButton = useRef<HTMLButtonElement>(null);
  const focusNew = useRef(false);
  const errorText = useRef<HTMLParagraphElement>(null);

  useEffect(() => {
    if (!focusNew.current) return;
    focusNew.current = false;
    list.current?.querySelector<HTMLInputElement>('li:last-child input')?.focus();
  }, [links.length]);

  useEffect(() => {
    if (error) errorText.current?.scrollIntoView({ block: 'center' });
  }, [error]);

  const edit = (index: number, change: Partial<SidebarLink>) =>
    onChange(links.map((link, i) => (i === index ? { ...link, ...change } : link)));

  return (
    <fieldset className={styles.fieldset} aria-describedby="sidebar-links-help">
      <legend className={styles.legend}>{t('Sidebar links')}</legend>
      {links.length > 0 && (
        <ul ref={list} className={styles.rows} role="list">
          {links.map((link, index) => (
            <li key={index} className={styles.row}>
              <label className={admin.field}>
                <span>{t('Name')}</span>
                <input value={link.name} maxLength={60} placeholder="Shelfmark"
                  onChange={(e) => edit(index, { name: e.target.value })} />
              </label>
              <label className={admin.field}>
                <span>{t('Web address')}</span>
                <input value={link.url} maxLength={2048} inputMode="url" autoCapitalize="none" spellCheck={false}
                  placeholder="https://shelfmark.example.com"
                  aria-invalid={error || undefined}
                  aria-describedby={error ? 'sidebar-links-error' : undefined}
                  onChange={(e) => edit(index, { url: e.target.value })} />
              </label>
              <button type="button" className={`${admin.deleteBtn} ${styles.remove}`}
                aria-label={link.name || link.url ? t('Remove {name}', { name: link.name || link.url }) : t('Remove')}
                onClick={() => {
                  onChange(links.filter((_, i) => i !== index));
                  addButton.current?.focus();
                }}>
                <Trash2 size={16} aria-hidden="true" focusable={false} />
              </button>
            </li>
          ))}
        </ul>
      )}
      {error && (
        <p ref={errorText} id="sidebar-links-error" className={admin.fieldError} role="alert">
          {t('Each link needs an address that starts with http://, https:// or /.')}
        </p>
      )}
      <button ref={addButton} type="button" className={styles.add} disabled={links.length >= MAX_LINKS}
        onClick={() => { focusNew.current = true; onChange([...links, { name: '', url: '' }]); }}>
        <Plus size={16} aria-hidden="true" focusable={false} />
        <span>{t('Add link')}</span>
      </button>
      <p id="sidebar-links-help" className={admin.fieldHint}>
        {t('For example to Shelfmark. Everyone who is signed in sees these links in the sidebar. They open in a new tab.')}
      </p>
    </fieldset>
  );
}
