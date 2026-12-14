import { afterEach, describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';
import { Trans, useTranslation } from 'react-i18next';
import { LANGUAGE_STORAGE_KEY, currentLanguage, i18n, setLanguage } from '@/i18n';
import { en, es, NAMESPACES } from '@/i18n/resources';
import {
  EMPTY_VALUE,
  formatBytes,
  formatDate,
  formatDuration,
  formatFixed,
  formatInteger,
  formatNumber,
  formatPercent,
  formatRelativeTime,
  intlLocale,
} from '@/i18n/format';
import { expectNoRawLiterals, findRawLiterals, pseudo, renderPseudo } from '@/i18n/testing';

type Tree = { [k: string]: string | Tree };

function flatten(tree: Tree, prefix = ''): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(tree)) {
    const key = prefix ? `${prefix}.${k}` : k;
    if (typeof v === 'string') out[key] = v;
    else Object.assign(out, flatten(v, key));
  }
  return out;
}

/** `{{vars}}` and `<tags>` must survive translation unchanged. */
function tokens(s: string): string[] {
  return [...s.matchAll(/\{\{\s*([\w.]+)[^}]*\}\}|<\/?(\w+)\s*\/?>/g)].map((m) => m[0].replace(/\s/g, '')).sort();
}

describe('catalogues', () => {
  it.each(NAMESPACES)('es/%s mirrors en key-for-key with the same placeholders', (ns) => {
    const e = flatten(en[ns] as Tree);
    // Spanish may add a `_many` plural form English does not have.
    const s = Object.fromEntries(
      Object.entries(flatten(es[ns] as Tree)).filter(([k]) => !k.endsWith('_many') || k in e),
    );
    expect(Object.keys(s).sort()).toEqual(Object.keys(e).sort());
    for (const [k, v] of Object.entries(e)) {
      expect(v.trim(), `${ns}:${k} is empty`).not.toBe('');
      expect(tokens(s[k]!), `${ns}:${k} placeholders`).toEqual(tokens(v));
    }
  });
});

describe('language selection', () => {
  const original = Object.getOwnPropertyDescriptor(window.navigator, 'languages');
  afterEach(() => {
    if (original) Object.defineProperty(window.navigator, 'languages', original);
    else delete (window.navigator as { languages?: unknown }).languages;
    localStorage.clear();
  });

  const browser = (langs: string[]) =>
    Object.defineProperty(window.navigator, 'languages', { value: langs, configurable: true });

  it('defaults to the browser language, region stripped', async () => {
    browser(['es-MX', 'en']);
    await i18n.changeLanguage(); // no argument: run detection
    expect(currentLanguage()).toBe('es');
    expect(i18n.t('actions.save')).toBe('Guardar');
  });

  it('falls back to English for an unsupported browser language', async () => {
    browser(['fr-FR']);
    await i18n.changeLanguage();
    expect(currentLanguage()).toBe('en');
  });

  it('an explicit choice beats the browser and is remembered', async () => {
    browser(['en-US']);
    await setLanguage('es');
    expect(localStorage.getItem(LANGUAGE_STORAGE_KEY)).toBe('es');
    await i18n.changeLanguage();
    expect(currentLanguage()).toBe('es');
    expect(document.documentElement.lang).toBe('es');
  });
});

describe('format helpers', () => {
  const when = new Date(Date.UTC(2026, 10, 12, 15, 4));

  it('format numbers and dates per language', async () => {
    expect(formatNumber(1234.5)).toBe('1,234.5');
    expect(formatPercent(0.1234)).toBe('12.3%');
    expect(formatDate(when, { year: 'numeric', month: 'long', timeZone: 'UTC' })).toBe('November 2026');
    await i18n.changeLanguage('es');
    expect(intlLocale().startsWith('es')).toBe(true);
    expect(formatDate(when, { year: 'numeric', month: 'long', timeZone: 'UTC' })).toBe('noviembre de 2026');
    expect(formatInteger(1234567)).toMatch(/^1.234.567$/);
  });

  it('relative time', async () => {
    const now = when.getTime();
    expect(formatRelativeTime(now - 3 * 60_000, now)).toBe('3 minutes ago');
    await i18n.changeLanguage('es');
    expect(formatRelativeTime(now - 3 * 60_000, now)).toBe('hace 3 minutos');
  });

  it('date-only strings never shift a day', () => {
    expect(formatDate('2026-01-15', { year: 'numeric', month: 'short', day: 'numeric' })).toBe('Jan 15, 2026');
  });

  it('fixed decimals, bytes and durations', async () => {
    expect(formatFixed(0.5, 3)).toBe('0.500');
    expect(formatBytes(512)).toBe('512 B');
    expect(formatBytes(1536)).toBe('1.50 KB');
    expect(formatBytes(5 * 1024 * 1024 * 1024)).toBe('5.00 GB');
    expect(formatDuration(850)).toBe('850 ms');
    expect(formatDuration(12_340)).toBe('12.3 s');
    expect(formatDuration(245_000)).toBe('4m 05s');
    expect(formatDuration(7_620_000)).toBe('2h 07m');
    expect(formatDuration(119_600)).toBe('2m 00s');
    expect(formatDuration(3_599_700)).toBe('1h 00m');
    await i18n.changeLanguage('es');
    // es-419 uses a decimal point, es-ES a comma: follow whatever Intl says for the active locale.
    const dec = new Intl.NumberFormat(intlLocale()).format(1.5).charAt(1);
    expect(formatFixed(0.5, 3)).toBe(`0${dec}500`);
    expect(formatBytes(1536)).toBe(`1${dec}50 KB`);
    expect(formatDuration(12_340)).toBe(`12${dec}3 s`);
  });

  it('missing values render as the empty marker', () => {
    expect(formatNumber(null)).toBe(EMPTY_VALUE);
    expect(formatNumber(Number.NaN)).toBe(EMPTY_VALUE);
    expect(formatDate('not a date')).toBe(EMPTY_VALUE);
    expect(formatDate(undefined)).toBe(EMPTY_VALUE);
  });
});

describe('no-raw-literal harness', () => {
  function Good() {
    const { t } = useTranslation('auth');
    return (
      <div>
        <h1 title={t('login.title')}>{t('login.title')}</h1>
        <p>
          <Trans t={t} i18nKey="signup.agree" components={{ terms: <a href="/t" />, privacy: <a href="/p" /> }} />
        </p>
        <span>ann@example.com</span>
      </div>
    );
  }

  it('passes translated text, <Trans> markup and allowed data', () => {
    renderPseudo(<Good />);
    expectNoRawLiterals(document.body, { allow: ['ann@example.com'] });
  });

  it('flags raw text, raw attributes and unknown data', () => {
    const { t } = { t: (s: string) => pseudo(s) };
    render(
      <div>
        <button aria-label="Close dialog">{t('Save')}</button>
        <p>
          {t('Rows')} 12 rows loaded
        </p>
        <span>ann@example.com</span>
        <code data-i18n-ignore>SELECT *</code>
      </div>,
    );
    expect(findRawLiterals()).toEqual(['[aria-label] Close dialog', '12 rows loaded', 'ann@example.com']);
  });
});
