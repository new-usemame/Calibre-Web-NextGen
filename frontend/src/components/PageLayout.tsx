import { forwardRef, type ReactNode } from 'react';
import { ChevronLeft, type LucideIcon } from 'lucide-react';
import { Link } from 'wouter';
import styles from './PageLayout.module.css';

/** `wide` for grids and tables, `text` for forms and reading, `full` for a table
 *  that uses every pixel it can get. The title starts at the same place in all three. */
export type PageWidth = 'wide' | 'text' | 'full';

interface PageFrameProps {
  width?: PageWidth;
  /** `chevron: false` when the label already carries its own arrow. */
  back?: { href: string; label: ReactNode; chevron?: false };
  /** The floating bulk bar is open: leave room for it under the last row. */
  bulkBarOpen?: boolean;
  id?: string;
  'data-testid'?: string;
  children?: ReactNode;
}

interface PageHeaderProps {
  title: ReactNode;
  /** From PAGE_ICONS, or a smart shelf's own emoji. */
  icon: LucideIcon | string;
  /** Beside the title: a number, a badge, a rename form. */
  count?: ReactNode;
  /** At the end of the title row. */
  actions?: ReactNode;
  /** One or two muted lines under the title. */
  hint?: ReactNode;
  titleTestId?: string;
  titleFocusable?: boolean;
  /** Something else stands in for the title, such as its rename form. */
  titleHidden?: boolean;
  ownTitle?: false;
}

/** The book page shows its title next to the cover, inside its own content. */
interface OwnTitleProps {
  ownTitle: true;
}

export type PageLayoutProps = PageFrameProps & (PageHeaderProps | OwnTitleProps);

/** Every page in the app shell renders inside this (#1415). It owns the width, the
 *  outer padding and the header, so a title is always in the same place at the same
 *  size. Loading, empty and error states render inside it too, so nothing moves when
 *  the answer arrives. page-layout.spec.ts checks every route. */
export const PageLayout = forwardRef<HTMLDivElement, PageLayoutProps>(function PageLayout(props, ref) {
  const { width = 'wide', back, bulkBarOpen, id, children } = props;
  const backLink = back && (
    <Link href={back.href} className={styles.back}>
      {back.chevron !== false && <ChevronLeft size={16} aria-hidden="true" focusable={false} />}
      <span>{back.label}</span>
    </Link>
  );
  return (
    <div ref={ref} id={id} data-page-layout={width} data-testid={props['data-testid']}
      className={[styles.page, styles[width], bulkBarOpen && styles.bulkBarOpen].filter(Boolean).join(' ')}>
      {props.ownTitle
        ? backLink && <div className={styles.header}>{backLink}</div>
        : <PageHeader {...props} back={backLink} />}
      <div className={styles.body} data-page-body>{children}</div>
    </div>
  );
});

function PageHeader({
  title, icon: Icon, count, actions, hint, back, titleTestId, titleFocusable, titleHidden,
}: Omit<PageHeaderProps, 'ownTitle'> & { back?: ReactNode }) {
  return (
    <div className={styles.header}>
      {back}
      <div className={styles.row}>
        <div className={styles.heading}>
          <span className={styles.icon} data-page-icon aria-hidden="true">
            {typeof Icon === 'string' ? Icon : <Icon size={22} focusable={false} />}
          </span>
          <div className={styles.titles}>
            <h1 className={titleHidden ? 'sr-only' : styles.title} data-testid={titleTestId}
              tabIndex={titleFocusable ? -1 : undefined}>{title}</h1>
            {typeof count === 'number' ? <span className={`${styles.count} ${styles.number}`}>{count}</span>
              : typeof count === 'string' ? <span className={styles.count}>{count}</span> : count}
          </div>
        </div>
        {actions && <div className={styles.actions}>{actions}</div>}
      </div>
      {hint && <div className={styles.hint}>{hint}</div>}
    </div>
  );
}
