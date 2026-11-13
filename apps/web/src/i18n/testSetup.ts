/**
 * Vitest setup (registered in vite.config.ts): initialises i18n and keeps
 * every test in English, whatever the previous test switched to.
 */
import { afterEach } from 'vitest';
import { i18n } from '@/i18n';

void i18n.changeLanguage('en');
afterEach(() => {
  if (i18n.language !== 'en') void i18n.changeLanguage('en');
});
