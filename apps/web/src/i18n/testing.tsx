/**
 * Test harness for the "no raw literal" rule.
 *
 * `renderPseudo(ui)` renders under a pseudo-locale in which every catalogue
 * string is wrapped in PSEUDO_OPEN ... PSEUDO_CLOSE. `expectNoRawLiterals()`
 * then fails if any visible text, or any `aria-label` / `title` /
 * `placeholder` / `alt`, contains letters that did not come through `t()`.
 *
 * Data from the API (names, emails, ids) is legitimately untranslated: pass
 * it in `allow`, or mark a subtree with `data-i18n-ignore` (code blocks,
 * user-authored Markdown).
 *
 * Only `useTranslation()` / `<Trans>` read the pseudo instance; a component
 * calling the global `i18n.t` directly shows up here as English, i.e. as a
 * raw literal. That is intended: use the hook.
 */
import type { ReactElement, ReactNode } from 'react';
import { render, type RenderOptions, type RenderResult } from '@testing-library/react';
import { createInstance, type i18n as I18n } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import { NAMESPACES, en } from '@/i18n/resources';
import { APP_NAME } from '@/config';

export const PSEUDO_OPEN = '⟦';
export const PSEUDO_CLOSE = '⟧';

/** The pseudo-locale rendering of an English catalogue string, for queries: `getByRole('button', { name: pseudo('Sign in') })`. */
export function pseudo(english: string): string {
  return `${PSEUDO_OPEN}${english}${PSEUDO_CLOSE}`;
}

/** Brand / product names that are never translated. */
export const UNTRANSLATABLE = [APP_NAME, 'mlflow', 'PyCaret Studio', 'PyCaret'];

function pseudoize(node: unknown): unknown {
  if (typeof node === 'string') return pseudo(node);
  if (node && typeof node === 'object') {
    return Object.fromEntries(Object.entries(node).map(([k, v]) => [k, pseudoize(v)]));
  }
  return node;
}

let pseudoInstance: I18n | null = null;

/** A separate i18next instance serving the pseudo-locale (English keys, wrapped values). */
export function pseudoI18n(): I18n {
  if (pseudoInstance) return pseudoInstance;
  const inst = createInstance();
  // No initReactI18next: that would make this the global instance for every
  // later render. I18nextProvider hands it to the tree under test only.
  void inst.init({
    // A real language code keeps plural rules working; only the values are pseudo.
    lng: 'en',
    fallbackLng: false,
    ns: NAMESPACES,
    defaultNS: 'common',
    resources: { en: pseudoize(en) as Record<string, Record<string, unknown>> },
    initAsync: false,
    interpolation: { escapeValue: false },
    react: { useSuspense: false },
  });
  pseudoInstance = inst;
  return inst;
}

/** `render()` wrapped in the pseudo-locale provider (composes with `options.wrapper`). */
export function renderPseudo(ui: ReactElement, options: RenderOptions = {}): RenderResult {
  const Outer = options.wrapper;
  const wrapper = ({ children }: { children: ReactNode }) => {
    const inner = <I18nextProvider i18n={pseudoI18n()}>{children}</I18nextProvider>;
    return Outer ? <Outer>{inner}</Outer> : inner;
  };
  return render(ui, { ...options, wrapper });
}

const ATTRIBUTES = ['aria-label', 'title', 'placeholder', 'alt', 'aria-description'];
const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE']);
const SEP = '\u0000';
const LETTER = /\p{L}/u;
const WRAPPED = new RegExp(`${PSEUDO_OPEN}[^${PSEUDO_OPEN}${PSEUDO_CLOSE}]*${PSEUDO_CLOSE}`, 'gu');

export interface NoRawLiteralOptions {
  /**
   * Untranslated values that may appear on their own (API data: names,
   * emails, ids). A string must equal a whole text segment (the text of one
   * element, or what is left next to translated text); a RegExp must match
   * the whole segment.
   */
  allow?: (string | RegExp)[];
}

function isAllowed(segment: string, allow: (string | RegExp)[]): boolean {
  return [...allow, ...UNTRANSLATABLE].some((a) =>
    typeof a === 'string' ? a === segment : new RegExp(`^(?:${a.source})$`, a.flags.replace('g', '')).test(segment),
  );
}

function leftovers(s: string, allow: (string | RegExp)[]): string[] {
  let out = s;
  // Innermost first, repeated for nested t() output inside t() output.
  for (let prev = ''; prev !== out; ) {
    prev = out;
    out = out.replace(WRAPPED, SEP);
  }
  return out
    .split(SEP)
    .map((x) => x.trim())
    .filter((x) => LETTER.test(x) && !isAllowed(x, allow));
}

/** Raw (untranslated) strings found under `root`; empty when clean. */
export function findRawLiterals(
  root: Element = document.body,
  { allow = [] }: NoRawLiteralOptions = {},
): string[] {
  const found: string[] = [];
  const text: string[] = [];
  const walk = (el: Element) => {
    if (SKIP_TAGS.has(el.tagName) || el.hasAttribute('data-i18n-ignore')) return;
    for (const attr of ATTRIBUTES) {
      const v = el.getAttribute(attr);
      if (v) found.push(...leftovers(v, allow).map((x) => `[${attr}] ${x}`));
    }
    for (const child of Array.from(el.childNodes)) {
      if (child.nodeType === Node.TEXT_NODE) text.push(child.textContent ?? '');
      else if (child.nodeType === Node.ELEMENT_NODE) walk(child as Element);
    }
    text.push(SEP);
  };
  walk(root);
  // Text is joined across elements so a <Trans> string split by inline
  // tags still reads as one wrapped segment.
  found.push(...leftovers(text.join(''), allow));
  return [...new Set(found)];
}

/** Assert that everything visible under `root` came from the catalogue. */
export function expectNoRawLiterals(root: Element = document.body, options: NoRawLiteralOptions = {}): void {
  const raw = findRawLiterals(root, options);
  if (raw.length > 0) {
    throw new Error(
      `Untranslated text rendered (wrap it in t() or pass API data via \`allow\`):\n  - ${raw.join('\n  - ')}`,
    );
  }
}
