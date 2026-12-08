import { Fragment } from 'react';
import { Link } from 'wouter';
import type { CustomColumn } from '../lib/api';
import { ccNodeHref } from '../lib/ccPath';
import styles from './HierarchicalMetadataValue.module.css';

/** Assigned values of one hierarchical custom column, one row per value.
 *
 *  The server sends the trail for each value (`breadcrumbs`, computed by
 *  hierarchy.py) exactly so this component never has to split a dotted string
 *  itself: empty segments such as `Computers..` keep the helper's meaning, and
 *  a flat column's Dewey-style dots are never mistaken for a hierarchy. */
export function HierarchicalMetadataValue({ column, linkClassName }: {
  column: CustomColumn;
  linkClassName?: string;
}) {
  return (
    <ul className={styles.values}>
      {column.values.map((entry, index) => (
        <li key={`${String(entry.value)}-${index}`}>
          {(entry.breadcrumbs ?? []).map((node, nodeIndex) => (
            <Fragment key={node.path}>
              {nodeIndex > 0 && (
                <span className={styles.separator} aria-hidden="true">&gt;</span>
              )}
              <Link href={ccNodeHref(column.id, node.path)} className={linkClassName}>
                {node.name}
              </Link>
            </Fragment>
          ))}
        </li>
      ))}
    </ul>
  );
}
