import type { Book, ListCustomColumnDefinition } from './api';
import { formatCustomColumnDate } from './customColumnDisplay';

/** "Name: value" for each chosen custom column the book has a value in. */
export function customFieldLines(book: Book, definitions: ListCustomColumnDefinition[], locale: string) {
  return definitions.flatMap((column) => {
    const value = book.custom_columns?.[String(column.id)]?.[0]?.value;
    if (value === null || value === undefined || value === '') return [];
    let display = String(value);
    if (column.datatype === 'datetime' && typeof value === 'string') {
      display = formatCustomColumnDate(value, locale);
    } else if ((column.datatype === 'int' || column.datatype === 'float') && typeof value === 'number') {
      display = new Intl.NumberFormat(undefined, { maximumFractionDigits: column.datatype === 'float' ? 2 : 0 }).format(value);
    }
    if (!display) return [];
    return [{ id: column.id, text: `${column.name}: ${display}` }];
  });
}
