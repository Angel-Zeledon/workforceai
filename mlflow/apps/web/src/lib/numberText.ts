/**
 * Numbers typed in a text field. "12,5" is a number for half of our users:
 * `Number("12,5")` is NaN, which used to be saved as "no value" (a budget
 * typed that way became no budget at all).
 */
import { currentLanguage, i18n } from '@/i18n';

const PLAIN = /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i;

/** `null` for an empty field, `NaN` when the text is not a number. */
export function numberFrom(text: string): number | null {
  const s = text.trim();
  if (s === '') return null;
  return PLAIN.test(normalise(s)) ? Number(normalise(s)) : NaN;
}

function normalise(s: string): string {
  const comma = s.lastIndexOf(',');
  const dot = s.lastIndexOf('.');
  if (comma >= 0 && dot >= 0) {
    const [group, decimal] = comma > dot ? ['.', ','] : [',', '.'];
    const whole = s.slice(0, s.lastIndexOf(decimal!));
    if (!grouped(whole, group!)) return s;
    return `${whole.split(group!).join('')}.${s.slice(whole.length + 1)}`;
  }
  const sep = comma >= 0 ? ',' : '.';
  const count = s.split(sep).length - 1;
  if (count > 1) return grouped(s, sep) ? s.split(sep).join('') : s;
  if (sep === ',' && count === 1) {
    const thousands = currentLanguage() === 'en' && /^[+-]?[1-9]\d{0,2},\d{3}$/.test(s);
    return s.replace(',', thousands ? '' : '.');
  }
  return s;
}

const grouped = (s: string, sep: string) =>
  s
    .replace(/^[+-]/, '')
    .split(sep)
    .every((part, i) => (i === 0 ? /^\d{1,3}$/ : /^\d{3}$/).test(part));

/** The field's number, `null` when it is empty; throws a sentence naming the field otherwise. */
export function readNumber(text: string, label: string): number | null {
  const n = numberFrom(text);
  if (n !== null && Number.isNaN(n)) throw new Error(i18n.t('common:notANumber', { field: label }));
  return n;
}

/** The same for a field of whole numbers, where "1.024" and "1,024" can only be 1024. */
export function readWhole(text: string, label: string): number | null {
  const s = text.trim();
  const n = ['.', ','].some((sep) => s.includes(sep) && grouped(s, sep)) ? Number(s.replace(/[.,]/g, '')) : numberFrom(s);
  if (n !== null && !Number.isInteger(n)) throw new Error(i18n.t('common:notWhole', { field: label }));
  return n;
}

const YES = new Set(['true', 'yes', 'y', '1', 'sí', 'si', 's', 'verdadero', 'cierto']);
const NO = new Set(['false', 'no', 'n', '0', 'falso']);

/** A yes/no value typed in words; `null` when it is neither. */
export function booleanFrom(text: string): boolean | null {
  const s = text.trim().toLowerCase();
  return YES.has(s) ? true : NO.has(s) ? false : null;
}

/** "a, b,,c" as its items. */
export const listFrom = (text: string): string[] =>
  text
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
