'use client';

/**
 * The portal screen: two cards (Office, Labs), "Enter <last>" on top, a
 * "go straight next time" checkbox and the redirect on load. The static HTML
 * already contains both cards, so it works before hydration and without JS.
 */
import { useEffect, useState } from 'react';
import { ArrowRight, BookOpen, FileText, Info, Languages } from 'lucide-react';

import { Wordmark } from '@/components/Wordmark';
import { decide, readChoice, saveAuto, saveLast } from '@/lib/choice.mjs';
import { fill, localePrefix, t, type Locale } from '@/lib/i18n';
import { LABS_URL, LEARN_URL, OFFICE_URL, SALES_URL, SITE_URL } from '@/lib/urls';

type AppId = 'office' | 'labs';

const ORIGIN: Record<AppId, string> = { office: OFFICE_URL, labs: LABS_URL };

function links(app: AppId, locale: Locale) {
  const es = locale === 'es' ? '/es' : '';
  return {
    open: ORIGIN[app],
    learn: `${LEARN_URL}${es}/${app}`,
    docs: app === 'office' ? `${SITE_URL}${es}/docs/office` : `${SITE_URL}${es}/docs`,
  };
}

export default function PortalView({ locale }: { locale: Locale }) {
  const s = t(locale);
  const [last, setLast] = useState<AppId | null>(null);
  const [auto, setAuto] = useState(false);
  const [redirecting, setRedirecting] = useState<AppId | null>(null);

  useEffect(() => {
    const saved = readChoice(window.localStorage);
    setAuto(saved.auto);
    const d = decide({ search: window.location.search, last: saved.last, auto: saved.auto });
    if (d.action === 'redirect') {
      setLast(d.app);
      setRedirecting(d.app);
      window.location.replace(ORIGIN[d.app]);
    } else {
      setLast(d.last);
    }
  }, []);

  const choose = (app: AppId) => saveLast(window.localStorage, app);
  const toggleAuto = (v: boolean) => {
    setAuto(v);
    saveAuto(window.localStorage, v);
  };
  const other = locale === 'es' ? '/' : '/es/';
  const name = (a: AppId) => s.apps[a].name;

  return (
    <div className="mx-auto flex min-h-screen w-full max-w-4xl flex-col px-4 py-6 sm:px-6 sm:py-10">
      <header className="flex items-center justify-between">
        <a href={SITE_URL} aria-label="mymlflow.com">
          <Wordmark variant="lockup" size={34} />
        </a>
        <a
          href={`${other}?choose=1`}
          lang={locale === 'es' ? 'en' : 'es'}
          className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm text-ink-600 hover:bg-canvas"
        >
          <Languages size={16} aria-hidden /> {s.language}
        </a>
      </header>

      <main className="flex-1 py-10 sm:py-14">
        <h1 className="text-3xl font-semibold tracking-tight text-ink-900 sm:text-4xl">{s.heading}</h1>
        <p className="mt-3 text-base text-ink-600">{s.intro}</p>

        {redirecting && (
          <div role="status" className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-line bg-canvas px-4 py-3 text-sm text-ink-700">
            <span>{fill(s.redirecting, { app: name(redirecting) })}</span>
            <a className="font-medium text-accent-700 underline" href={`${localePrefix(locale) || '/'}?choose=1`}>
              {s.stay}
            </a>
          </div>
        )}

        {last && !redirecting && (
          <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl border border-accent-200 bg-accent-50 px-4 py-3">
            <a
              href={ORIGIN[last]}
              onClick={() => choose(last)}
              className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-accent-600 px-4 text-sm font-medium text-white hover:bg-accent-700"
            >
              {fill(s.enterLast, { app: name(last) })} <ArrowRight size={16} aria-hidden />
            </a>
            <span className="text-sm text-ink-600">{s.lastHint}</span>
          </div>
        )}

        <div className="mt-6 grid gap-4">
          {(['office', 'labs'] as const).map((app) => {
            const l = links(app, locale);
            const main = app === 'office';
            return (
              <section
                key={app}
                className={
                  main
                    ? 'flex flex-col rounded-2xl border-2 border-accent-600 bg-surface p-6 shadow-md sm:p-8'
                    : 'flex flex-col rounded-2xl border border-line bg-surface p-5 shadow-sm sm:p-6'
                }
              >
                <p className="text-xs font-medium uppercase tracking-wide text-accent-700">
                  {main ? s.mainApp : s.extension} · {s.apps[app].tagline}
                </p>
                <h2 className={main ? 'mt-1 text-2xl font-semibold text-ink-900 sm:text-3xl' : 'mt-1 text-lg font-semibold text-ink-900'}>
                  {name(app)}
                </h2>
                <p className={main ? 'mt-3 text-base leading-relaxed text-ink-700' : 'mt-2 text-sm leading-relaxed text-ink-600'}>
                  {s.apps[app].body}
                </p>
                {s.apps[app].pitch && <p className="mt-2 text-sm font-medium text-ink-800">{s.apps[app].pitch}</p>}
                <a
                  href={l.open}
                  onClick={() => choose(app)}
                  className={
                    main
                      ? 'mt-6 inline-flex min-h-12 items-center justify-center gap-2 rounded-lg bg-accent-600 px-5 text-base font-medium text-white hover:bg-accent-700'
                      : 'mt-5 inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-accent-600 px-4 text-sm font-medium text-accent-700 hover:bg-accent-50'
                  }
                >
                  {fill(s.open, { app: s.apps[app].short })} <ArrowRight size={16} aria-hidden />
                </a>
                <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-sm">
                  <a href={l.learn} className="inline-flex min-h-8 items-center gap-1.5 text-ink-600 hover:text-accent-700">
                    <BookOpen size={15} aria-hidden /> {s.learn}
                  </a>
                  <a href={l.docs} className="inline-flex min-h-8 items-center gap-1.5 text-ink-600 hover:text-accent-700">
                    <FileText size={15} aria-hidden /> {s.docs}
                  </a>
                </div>
              </section>
            );
          })}
        </div>

        <label className="mt-6 flex min-h-11 cursor-pointer items-start gap-3 text-sm text-ink-700">
          <input
            type="checkbox"
            checked={auto}
            onChange={(e) => toggleAuto(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-[#2563eb]"
          />
          <span>
            {s.goDirect}
            <span className="block text-xs text-ink-500">{s.goDirectHint}</span>
          </span>
        </label>

        <p className="mt-4 flex gap-2 rounded-xl bg-canvas px-4 py-3 text-sm text-ink-600">
          <Info size={16} className="mt-0.5 shrink-0" aria-hidden />
          {s.notice}
        </p>
      </main>

      <footer className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line pt-5 text-sm text-ink-500">
        <a href={SITE_URL} className="hover:text-accent-700">{s.website}</a>
        <a href={SALES_URL} className="hover:text-accent-700">{s.sales}</a>
        <a href="?choose=1" className="hover:text-accent-700">{s.backToPortal}</a>
        <a href={`${SITE_URL}${locale === 'es' ? '/es' : ''}/legal/privacy/`} className="hover:text-accent-700">{locale === 'es' ? 'Privacidad' : 'Privacy'}</a>
        <a href={`${SITE_URL}${locale === 'es' ? '/es' : ''}/legal/terms/`} className="hover:text-accent-700">{locale === 'es' ? 'Términos' : 'Terms'}</a>
        <span className="sm:ml-auto">{s.footer}</span>
      </footer>
    </div>
  );
}
