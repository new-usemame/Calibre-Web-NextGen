import { Link, useLocation } from 'wouter';
import { useT } from '../lib/i18n';
import styles from './NewBooksChoice.module.css';

/** What joins a My Library by itself: nothing, every new book (#2791), or the
 *  books that match a rule (#3271). For the account itself and for an admin. */
export function NewBooksChoice({ autoAdd, rule, rulePage, disabled, everyBookHint, onChoose }: {
  autoAdd: boolean; rule: boolean; rulePage: string; disabled: boolean; everyBookHint: string;
  onChoose: (everyBook: boolean) => void;
}) {
  const t = useT();
  const [, navigate] = useLocation();
  const choose = (everyBook: boolean) => {
    if (rule && !window.confirm(t('Turn off the rule? The books it added stay in the library.'))) return;
    onChoose(everyBook);
  };
  const options = [
    { on: !autoAdd && !rule, label: t('Only books added by hand'), hint: t('New books stay in the global library until someone adds them here.'), pick: () => choose(false) },
    { on: autoAdd && !rule, label: t('Add every new book automatically'), hint: everyBookHint, pick: () => choose(true) },
    { on: rule, label: t('Add books that match a rule'), hint: t('For example every book with “Kids” in one of your Calibre columns.'), pick: () => navigate(rulePage) },
  ];
  return (
    <div role="radiogroup" aria-label={t('New books in My Library')} className={styles.options}>
      {options.map(({ on, label, hint, pick }) => (
        <label key={label} className={styles.option}>
          <input type="radio" checked={on} disabled={disabled} onChange={pick} />
          <span className={styles.text}><strong>{label}</strong><small>{hint}</small></span>
        </label>
      ))}
      {rule && <Link href={rulePage} className={styles.link}>{t('Change the rule')}</Link>}
    </div>
  );
}
