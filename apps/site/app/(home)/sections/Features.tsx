import { ArrowRight } from 'lucide-react';
import Link from 'next/link';

import { CapabilityIcon } from '@/components/CapabilityIcon';
import { CAPABILITY_GROUPS, pick } from '@/lib/capabilities';
import { labsCopy } from '@/lib/labs-copy';
import { localePrefix, type Locale } from '@/lib/i18n';

export function Features({ locale }: { locale: Locale }) {
  const c = labsCopy(locale).features;
  return (
    <section id="features" className="scroll-mt-16 bg-canvas py-16 md:py-20">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto max-w-2xl text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            {c.eyebrow}
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            {c.title}
          </h2>
          <p className="mt-4 text-base text-ink-600">{c.intro}</p>
        </div>
        <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {CAPABILITY_GROUPS.map((g) => (
            <div key={g.id} className="rounded-xl border border-line bg-surface p-6 shadow-sm">
              <span className="inline-flex h-10 w-10 items-center justify-center rounded-[9px] bg-accent-50 text-accent-600">
                <CapabilityIcon name={g.icon} className="h-5 w-5" />
              </span>
              <h3 className="mt-4 text-base font-semibold text-ink-900">{pick(g.title, locale)}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-600">{pick(g.summary, locale)}</p>
            </div>
          ))}
        </div>
        <div className="mt-8 text-center">
          <Link
            href={`${localePrefix(locale)}/features/`}
            className="inline-flex items-center gap-2 rounded-[9px] border border-ink-200 bg-surface px-5 py-3 text-sm font-medium text-ink-800 transition-colors hover:border-ink-300 hover:bg-ink-50"
          >
            {c.seeAll}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </Link>
        </div>
      </div>
    </section>
  );
}
