/** Presentation <-> API conversion for custom-column values.
 *
 *  The backend contract is unchanged: a multi-value custom column crosses the
 *  API as ONE comma-separated string (`cps/api/edit.py::_custom_column_value`
 *  joins with ", " and `edit_cc_data` splits on ","). A textarea, however, has
 *  to show one value per line, and converting on every keystroke would collapse
 *  the newline the user just typed and disturb the caret. The form therefore
 *  keeps multi-value fields in the newline presentation while editing and calls
 *  these helpers only at the load and save boundaries.
 *
 *  Delimiter limitation: a comma INSIDE one stored value is indistinguishable
 *  from the multi-value separator in this contract. That ambiguity predates
 *  this UI and is not changed here; values containing commas should be treated
 *  as unsupported rather than silently re-escaped.
 */

/** API string -> textarea text for a multi-value column. */
export function apiValueToEditorLines(value: string): string {
  return value.split(',').map((part) => part.trim()).join('\n');
}

/** Textarea text -> API string for a multi-value column.
 *
 *  Trims each line, drops empty lines and preserves order, matching the
 *  server's own trimming. An empty textarea becomes '', which clears the
 *  column. */
export function editorLinesToApiValue(value: string): string {
  return value
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean)
    .join(', ');
}

/** True when the editor should use a multiline textarea.
 *
 *  `hierarchical` is only sent by the server for text columns, so a flat
 *  column's dotted value (`778.3`) keeps its ordinary control unless the
 *  column is independently multi-value. */
export function isMultilineCustomColumn(column: {
  is_multiple: boolean;
  hierarchical?: boolean;
}): boolean {
  return column.is_multiple || column.hierarchical === true;
}

/** Initial form state: only multi-value API strings become line-oriented. */
export function customValuesForForm(
  columns: { key: string; is_multiple: boolean; value: string }[],
): Record<string, string> {
  return Object.fromEntries(columns.map((column) => [
    column.key,
    column.is_multiple ? apiValueToEditorLines(column.value) : column.value,
  ]));
}

/** Save payload: convert multi-value textarea text back to the API contract.
 *
 *  Single-value fields, including a single-value hierarchical path, are sent
 *  unchanged: a newline there is part of one value, never a second value. */
export function customValuesForSave(
  custom: Record<string, string>,
  columns: { key: string; is_multiple: boolean }[],
): Record<string, string> {
  const result: Record<string, string> = {};
  for (const column of columns) {
    const value = custom[column.key] ?? '';
    result[column.key] = column.is_multiple
      ? editorLinesToApiValue(value)
      : value;
  }
  return result;
}

/** Current textarea text -> the picker's selected values.
 *
 *  Multi-value fields are line-oriented; a single-value field (including a
 *  hierarchical one) stays exactly one value. The Set removes duplicates while
 *  preserving first-seen order. */
export function pickerValues(value: string, multiple: boolean): string[] {
  const parts = multiple ? value.split(/\r?\n/) : [value];
  return [...new Set(parts.map((part) => part.trim()).filter(Boolean))];
}

/** Picker selection -> textarea text (newlines for multi, one value otherwise). */
export function pickerApply(picked: Iterable<string>, multiple: boolean): string {
  const values = Array.from(picked);
  return multiple ? values.join('\n') : (values[0] ?? '');
}
