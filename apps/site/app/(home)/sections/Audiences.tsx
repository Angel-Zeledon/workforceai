import { Check } from 'lucide-react';

import { AUDIENCES, pick } from '@/lib/capabilities';
import { labsCopy } from '@/lib/labs-copy';
import type { Locale } from '@/lib/i18n';

export function Audiences({ locale }: { locale: Locale }) {
  const c = labsCopy(locale).audiences;
  return (
    <section id="audiences" className="scroll-mt-16 border-t border-ink-100 bg-surface py-16 md:py-20">
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto max-w-2xl text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            {c.eyebrow}
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            {c.title}
          </h2>
        </div>
        <div className="mt-12 grid gap-6 md:grid-cols-2">
          {AUDIENCES.map((a) => (
            <div key={a.id} className="rounded-2xl border border-line bg-surface p-6 shadow-sm md:p-8">
              <h3 className="text-xl font-semibold text-ink-900">{pick(a.title, locale)}</h3>
              <p className="mt-2 text-sm text-ink-600">{pick(a.lead, locale)}</p>
              <ul className="mt-5 space-y-3 text-sm text-ink-700">
                {pick(a.bullets, locale).map((b) => (
                  <li key={b} className="flex gap-3">
                    <Check className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
                    <span>{b}</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
