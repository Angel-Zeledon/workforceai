import { ArrowRight } from 'lucide-react';
import Link from 'next/link';

import { CapabilityIcon } from '@/components/CapabilityIcon';
import { Audiences } from '@/app/(home)/sections/Audiences';
import { SALES_URL } from '@/lib/app-url';
import { CAPABILITY_GROUPS, pick } from '@/lib/capabilities';
import { docHref } from '@/lib/docs/content';
import { labsCopy } from '@/lib/labs-copy';
import { localePrefix, type Locale } from '@/lib/i18n';

const PAGE = {
  en: {
    title: 'Features',
    lead: 'Everything the platform does, grouped by the work you do. Each group links to its documentation. The hosted evaluation has every feature, with volume limits and no GPU.',
    docs: 'Documentation',
    contact: 'Contact sales',
    home: 'Back to the overview',
  },
  es: {
    title: 'Funciones',
    lead: 'Todo lo que hace la plataforma, agrupado por el trabajo que haces. Cada grupo enlaza con su documentación. La evaluación alojada tiene todas las funciones, con límites de volumen y sin GPU.',
    docs: 'Documentación',
    contact: 'Contactar ventas',
    home: 'Volver al resumen',
  },
} as const;

export function featuresMetadata(locale: Locale) {
  const c = PAGE[locale];
  const m = labsCopy(locale).meta;
  const path = `${localePrefix(locale)}/features/`;
  return {
    title: `${c.title} | mymlflow`,
    description: c.lead,
    alternates: { canonical: path, languages: { en: '/features/', es: '/es/features/', 'x-default': '/features/' } },
    openGraph: { title: `${c.title} | mymlflow`, description: m.ogDescription },
  };
}

export function FeaturesPage({ locale }: { locale: Locale }) {
  const c = PAGE[locale];
  const h = labsCopy(locale).features;
  return (
    <>
      <section className="bg-canvas py-14 md:py-20">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="max-w-3xl">
            <h1 className="text-4xl font-semibold tracking-tight text-ink-900 md:text-5xl">{c.title}</h1>
            <p className="mt-4 text-base text-ink-600">{h.intro}</p>
            <p className="mt-2 text-sm text-ink-500">{c.lead}</p>
          </div>
          <nav aria-label={c.title} className="mt-8 flex flex-wrap gap-2 text-sm">
            {CAPABILITY_GROUPS.map((g) => (
              <a
                key={g.id}
                href={`#${g.id}`}
                className="rounded-full border border-line bg-surface px-3 py-1 text-ink-700 hover:border-ink-300"
              >
                {pick(g.title, locale)}
              </a>
            ))}
          </nav>
          <div className="mt-10 space-y-6">
            {CAPABILITY_GROUPS.map((g) => (
              <section
                key={g.id}
                id={g.id}
                className="scroll-mt-20 rounded-2xl border border-line bg-surface p-6 shadow-sm md:p-8"
              >
                <div className="flex items-start gap-4">
                  <span className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-[9px] bg-accent-50 text-accent-600">
                    <CapabilityIcon name={g.icon} className="h-5 w-5" />
                  </span>
                  <div>
                    <h2 className="text-xl font-semibold text-ink-900">{pick(g.title, locale)}</h2>
                    <p className="mt-1 text-sm text-ink-600">{pick(g.summary, locale)}</p>
                  </div>
                </div>
                <ul className="mt-5 grid gap-x-8 gap-y-2 text-sm text-ink-700 md:grid-cols-2">
                  {pick(g.bullets, locale).map((b) => (
                    <li key={b} className="flex gap-2">
                      <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-accent-500" aria-hidden />
                      <span>{b}</span>
                    </li>
                  ))}
                </ul>
                <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
                  <span className="text-ink-500">{c.docs}:</span>
                  {g.docs.map((d) => (
                    <Link
                      key={d.slug}
                      href={docHref(locale, d.slug)}
                      className="font-medium text-accent-700 hover:underline"
                    >
                      {pick(d.label, locale)}
                    </Link>
                  ))}
                </div>
              </section>
            ))}
          </div>
          <div className="mt-10 flex flex-wrap items-center gap-4">
            <a
              href={SALES_URL}
              className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm hover:bg-accent-700"
            >
              {c.contact}
              <ArrowRight className="h-4 w-4" aria-hidden />
            </a>
            <Link href={`${localePrefix(locale)}/`} className="text-sm text-ink-600 hover:text-ink-900">
              {c.home}
            </Link>
          </div>
        </div>
      </section>
      <Audiences locale={locale} />
    </>
  );
}
