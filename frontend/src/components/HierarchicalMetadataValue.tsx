import { Fragment } from 'react';
import { Link } from 'wouter';
import type { CustomColumn } from '../lib/api';
import { ccNodeHrefIfBrowsable } from '../lib/ccPath';
import styles from './HierarchicalMetadataValue.module.css';

/** Assigned values of one hierarchical custom column, one row per value.
 *
 *  The server sends the trail for each value (`breadcrumbs`, computed by
 *  hierarchy.py) exactly so this component never has to split a dotted string
 *  itself: empty segments such as `Computers..` keep the helper's meaning, and
 *  a flat column's Dewey-style dots are never mistaken for a hierarchy.
 *
 *  `browsable` is a separate permission: when it is not explicitly true the
 *  nodes render as plain text, because the browse page would refuse them. */
export function HierarchicalMetadataValue({ column, linkClassName, browsable }: {
  column: CustomColumn;
  linkClassName?: string;
  browsable: boolean;
}) {
  return (
    <ul className={styles.values}>
      {column.values.map((entry, index) => (
        <li key={`${String(entry.value)}-${index}`}>
          {entry.breadcrumbs?.length ? entry.breadcrumbs.map((node, nodeIndex) => {
            const href = ccNodeHrefIfBrowsable(column.id, node.path, browsable);
            return (
              <Fragment key={node.path}>
                {nodeIndex > 0 && (
                  <span className={styles.separator} aria-hidden="true">&gt;</span>
                )}
                {href ? (
                  <Link href={href} className={linkClassName}>{node.name}</Link>
                ) : (
                  <span>{node.name}</span>
                )}
              </Fragment>
            );
          }) : String(entry.value ?? '')}
        </li>
      ))}
    </ul>
  );
}
