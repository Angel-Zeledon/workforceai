/**
 * Typed `t()` keys: a key that is not in the English catalogue of the
 * namespace is a compile error (`npm run typecheck`).
 */
import 'i18next';
import type { en } from '@/i18n/resources';

declare module 'i18next' {
  interface CustomTypeOptions {
    defaultNS: 'common';
    resources: typeof en;
    returnNull: false;
  }
}
