# Task 36 phase A review (5ca28928..b5aeeb36, merged as 67306f45)

Verified: `npm run typecheck` (only 5 errors, all in `components/deploy/BatchPredictPanel.tsx`, a file this phase did not touch, so pre-existing); `i18n.test.tsx` + `shell.i18n.test.tsx` = 35 tests pass. Node probes of `Intl` for es-419 / es-ES / en-US and a TZ=America/Mexico_City date probe.

## Spec Compliance

- i18next 26.5.11, react-i18next 17.1.9 and the language detector 8.2.3 are pinned exactly. The lockfile adds only those three plus `html-parse-stringify`, `void-elements` and `use-sync-external-store` 1.7.0, and the hand-pinned `@babel/runtime` 7.29.2 -> 7.29.10. Matches.
- Synchronous init, bundled catalogues, `fallbackLng: 'en'`, `supportedLngs` plus `nonExplicitSupportedLngs` (es-MX -> es), `pycaret-lang` key, `<html lang>` synced on init and on `languageChanged`. Typed keys through `i18next.d.ts`. All present and tested.
- Shell, auth, /account, cookie notice, 404, Dialog / Pagination / Slider converted. Language picker in the user menu and on /account. Legal pages stay English with a note. ADR and release notes are append-only (new ADR on top per the file's "newest at top" rule, one release-note line appended).
- Gap: `format.ts` has no `formatBytes`, although the brief lists bytes and the guide refers to `formatBytes`. See Important 3.

## Strengths

- Init order is right: `main.tsx` imports `@/i18n` first, `initAsync:false` and `useSuspense:false` give no key flash. `testSetup.ts` resets to `en` after each test, so existing English tests are deterministic.
- `caches: []` plus `setLanguage` means only an explicit pick is persisted. Storage failures are caught.
- Format helpers are pure apart from reading the active language. `Intl` instances are cached by locale and options. NaN / null / undefined / invalid date all return `EMPTY_VALUE`. The browser region is honoured, else en-US / es-419.
- The harness is thoughtful: separate pseudo instance (no global leakage), cross-element text joining for `<Trans>`, `data-i18n-ignore`, whole-segment `allow`, and its own negative test.
- Es parity test checks keys and `{{vars}}` / `<tags>`.
- `PreferencePickers` is shared by both surfaces. Language names are endonyms. Group `aria-label` is translated.
- Spanish is natural and consistent with the glossary (espacio de trabajo, Despliegues, Deriva, Linaje, Monitoreo, tú form).

## Issues

### Critical
None.

### Important

1. **Date-only strings shift a day in the Americas.** `format.ts:55-58` (`toDate`) and `formatDate`: `new Date('2026-11-11')` is UTC midnight, formatted in local time. Probe with TZ=America/Mexico_City printed "Nov 10, 2026". Only `LegalPage` avoids it (it passes `timeZone: 'UTC'`). The guide tells agents to use `formatDateTime(iso)` / `'date'` everywhere, and the primary users are Latin American. Fix: in `toDate`/`formatDate`, detect `/^\d{4}-\d{2}-\d{2}$/` and either format with `timeZone:'UTC'` or construct a local date.
2. **`formatDecimal` drops trailing zeros.** `format.ts:121-123`: only `maximumFractionDigits` is set, so 0.9 -> "0.9" where `toFixed(4)` gave "0.9000". The guide (4.8) says to replace `toFixed()` with `formatDecimal(metric, 4)`, and says English tests must keep passing unchanged. Agents will hit failing assertions or ragged metric columns. Add a `minimumFractionDigits` variant (e.g. `formatFixed(v, d)`), and say in the guide which to use.
3. **No `formatBytes` / `formatDuration` in `format.ts`.** Groups A (datasets size), C (`runResults.helpers` formatBytes/formatDuration) and D (batch files) will each write their own, giving inconsistent units and decimals. Provide one shared helper before phase B diverges, or assign it to one group.
4. **Harness can pass trivially.** `testing.tsx:expectNoRawLiterals` passes on an empty body or a loading spinner. Nothing requires at least one wrapped segment. The guide relies on authors remembering `findByText`. Add a built-in guard (e.g. fail if zero `⟦…⟧` segments are found, or an `{ minSegments }` option). Concrete weak spots in `shell.i18n.test.tsx`: `setup` (L~112) asserts immediately with no wait; "cookie notice and legal chrome" renders only `CookieNotice`, so `LegalPage` / `LegalFooter` are never run under pseudo (the title lies); `AuthGate` only covers the "Restoring" state, not the "Can't reach the server" state.
5. **Legal note rendered in the wrong language to screen readers.** `LegalPage.tsx` wraps everything in `lang="en"`. The `templateNote` block (Spanish text when UI is es) and the `<nav aria-label="Table of contents">` (hard-coded English, not translated) sit in that wrapper. The template note lacks `lang={currentLanguage()}`, so Spanish is announced as English. The TOC label is untranslated English while its sibling heading "Contenido" is Spanish. Decide intentionally and make both consistent.
6. **Guide section 6 grep misses most prop-based literals.** `(aria-label|title|placeholder)="[A-Za-z]"` does not catch `header="Profile"`, `subtitle=`, `label=`, `description=`, `emptyText=` etc., which are how this codebase passes UI copy (Card, PageHeader, Dialog, Field). Those are only caught if the state renders in the test. Broaden the grep (any `[a-z][A-Za-z]*="[A-Z][a-z]` on JSX props) and add template literals / `` `...` `` strings in JSX attributes.

### Minor

1. **No missing-key signal.** `index.ts:30-48`: no `saveMissing` / `missingKeyHandler` / `parseMissingKeyHandler`. A missing key silently shows the key (or the English fallback for es). Typed keys cover static keys, but not `{defaultValue}` or cast keys. In test mode, a handler that throws or `console.error`s would make this deterministic.
2. **Both catalogues are statically imported** (`resources.ts`), so English users download Spanish. Currently 18.9 KB for all JSON, fine. After phase B expect a few hundred KB raw / ~60-90 KB gzip. Acceptable for now (ADR says so); revisit with a dynamic `import()` of the non-active language if the main chunk grows. Say so in the ADR follow-ups.
3. **Pseudo wrapping hides interpolated values.** `testing.tsx:pseudoize` wraps the whole template, so a raw English enum passed as `{{status}}` into `t()` (e.g. `t('x', {status: run.status})`) is never flagged. Mention in the guide: map enums to keys, do not interpolate English.
4. **Harness attribute list is short.** `testing.tsx:ATTRIBUTES` omits `aria-valuetext`, `aria-roledescription`, `aria-placeholder`, `<option label>`, `<input type=submit value>`, and `document.title` (the guide lists document titles as translatable). Add them or note the limit.
5. **`formatRelativeTime`** (`format.ts:90-100`): a delta of 59.6 s rounds to "60 seconds ago" instead of "1 minute ago". Negligible.
6. **`LANGUAGE_STORAGE_KEY='pycaret-lang'`** differs in style from existing `pycaret.cookieNotice.dismissed`. The language is not synced across tabs (no `storage` listener). Acceptable.
7. **`resources.ts` header comment** cites `catalogues.test.ts`; the parity test is in `i18n.test.tsx`. Same file's JSDoc in the guide is right.
8. **Language picker options have no `lang` attribute** (`PreferencePickers.tsx:34`): "Español" is read with the English voice when UI is en. Add `lang={lng}` via the option label.
9. **375px.** All nav labels use `truncate`, so nothing overflows, and the longest nav strings fit the 256 px drawer. The header workspace switcher (`max-w-[200px]`) will truncate the Spanish placeholder "Elige un espacio de trabajo". No test covers a narrow viewport. Cosmetic.
10. **Glossary ambiguity:** "settings -> configuración" is also used for "Setup" ("configuración inicial", `auth.setup`) and "LLM settings" ("Configuración de LLM"). Fine but add "setup -> configuración inicial" to the glossary so groups agree.
11. **Setup password hint says 8, account says 10** (`auth.setup.passwordHint` vs `account.password.new`). Copied from the original English; not a regression.

## Assessment

**Approved** for what shipped. Nothing blocks phase B from running; Important 1-4 and 6 should be fixed on `feat/studio-v2` soon because the phase-B agents will otherwise build on top of them.

## Must-fix list (on feat/studio-v2)

1. `toDate`/`formatDate`: handle date-only strings without shifting the day (`format.ts:55`).
2. Add a fixed-decimals formatter (or `minimumFractionDigits`) and `formatBytes` / `formatDuration` to `format.ts`; update guide 4.8.
3. Make `expectNoRawLiterals` fail when no `⟦…⟧` segment is rendered; add `LegalPage` / `AuthGate` unreachable / waited `Setup` coverage to `shell.i18n.test.tsx`.
4. Give the legal template note a `lang` (and translate or deliberately keep the TOC label).
5. Broaden the leftover grep in guide 6.

## Guide corrections the phase-B agents must be told about now

- `formatDecimal(x, 4)` is NOT a `toFixed(4)` replacement (trailing zeros dropped). Until fixed, use `formatNumber(x, { minimumFractionDigits: d, maximumFractionDigits: d })`.
- Date-only strings (`YYYY-MM-DD`) render one day early in negative-offset time zones; until fixed, pass `{ dateStyle: 'medium', timeZone: 'UTC' }` for them.
- There is no `formatBytes`: do not each write one. Wait for the shared helper (or let group C own it and the others import it).
- Use `npm run typecheck` (`tsc -b --noEmit`), not `npx tsc -p tsconfig.app.json --noEmit` as written in guide 6.4; and tell agents the 5 existing errors in `BatchPredictPanel.tsx` are not theirs.
- The section 6 grep misses `header=`, `subtitle=`, `label=`, `description=` props; check those by hand.
- Never interpolate an untranslated English enum into `t()`; map it to a key (the harness will not catch it).
- Every no-literal test must first await a wrapped string (`findByText(pseudo(...))`); an assertion against a loading state passes vacuously.
