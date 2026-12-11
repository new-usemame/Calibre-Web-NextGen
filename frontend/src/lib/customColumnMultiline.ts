/** Put each comma-separated value on its own line. Commas remain the API
 * delimiter so a line break already stored inside a value stays part of it. */
export function apiValueToEditorLines(value: string): string {
  return value.split(',').map((part) => part.trim()).join(',\n');
}

/** A hierarchy can need room to wrap even when the column holds one value. */
export function isMultilineCustomColumn(column: {
  is_multiple: boolean;
  hierarchical?: boolean;
}): boolean {
  return column.is_multiple || column.hierarchical === true;
}

export function customValuesForForm(
  columns: { key: string; is_multiple: boolean; value: string }[],
): Record<string, string> {
  return Object.fromEntries(columns.map((column) => [
    column.key,
    column.is_multiple ? apiValueToEditorLines(column.value) : column.value,
  ]));
}

export function pickerValues(value: string, multiple: boolean): string[] {
  const parts = multiple ? value.split(',') : [value];
  return [...new Set(parts.map((part) => part.trim()).filter(Boolean))];
}

export function pickerApply(picked: Iterable<string>, multiple: boolean): string {
  const values = Array.from(picked);
  return multiple ? values.join(',\n') : (values[0] ?? '');
}
