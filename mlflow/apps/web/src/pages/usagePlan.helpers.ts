/**
 * Quota sizes use the shared binary-unit formatter so every screen shows
 * bytes the same way and follows the interface language.
 */
import { formatFixed } from '@/i18n/format';

export { formatBytes } from '@/i18n/format';

/** GPU hours with one decimal ("2.5" / "2,5"); the unit comes from the catalogue. */
export function formatHours(value: number): string {
  return formatFixed(value, 1);
}
