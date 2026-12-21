import { useCallback } from 'react';
import { useAnnouncer } from './a11y/announcer';
import { useT } from './i18n';
import { useCardActionsHidden } from './useCardActionsHidden';
import { useReadingTagsHidden } from './useReadingTagsHidden';
import { useShelfBadgesHidden } from './useShelfBadgesHidden';
import { useShelfDragHandlesHidden } from './useShelfDragHandlesHidden';

/** What every book grid shows on its cards, and the setters View settings uses.
 *  Owned by the page and handed to the menu: a guest's choice lives in the hook
 *  that made it, so a menu with hooks of its own would not change the cards. */
export function useCardDisplay() {
  const t = useT();
  const announce = useAnnouncer();
  const onError = useCallback(() => announce(t('Could not save.'), { assertive: true }), [announce, t]);
  const [actionsHidden, setActionsHidden, actionsSaving] = useCardActionsHidden({ onError });
  const [readingTagsHidden, setReadingTagsHidden, readingTagsSaving] = useReadingTagsHidden({ onError });
  const [shelfTagsHidden, setShelfTagsHidden, shelfTagsSaving] = useShelfBadgesHidden({ onError });
  const [dragHandlesHidden, setDragHandlesHidden, dragHandlesSaving] = useShelfDragHandlesHidden({ onError });
  return {
    actionsHidden, setActionsHidden, actionsSaving,
    readingTagsHidden, setReadingTagsHidden, readingTagsSaving,
    shelfTagsHidden, setShelfTagsHidden, shelfTagsSaving,
    dragHandlesHidden, setDragHandlesHidden, dragHandlesSaving,
  };
}
export type CardDisplay = ReturnType<typeof useCardDisplay>;
