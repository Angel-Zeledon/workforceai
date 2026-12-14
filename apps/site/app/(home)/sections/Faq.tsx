import { ChevronDown } from 'lucide-react';

import { labsCopy } from '@/lib/labs-copy';
import type { Locale } from '@/lib/i18n';

/** FAQ list; defaults to the Labs questions, other pages pass their own. */
export function Faq({
  locale,
  items,
  title,
}: {
  locale: Locale;
  items?: ReadonlyArray<readonly [string, string]>;
  title?: string;
}) {
  const own = labsCopy(locale).faq;
  const c = { title: title ?? own.title, items: items ?? own.items };
  return (
    <section id="faq" className="scroll-mt-16 border-t border-ink-100 bg-canvas py-16 md:py-20">
      <div className="mx-auto max-w-3xl px-4 sm:px-6">
        <h2 className="text-center text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
          {c.title}
        </h2>
        <div className="mt-10 divide-y divide-ink-100 rounded-xl border border-line bg-surface">
          {c.items.map(([q, a]) => (
            <details key={q} className="group px-5 py-4">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-4 text-base font-medium text-ink-900 [&::-webkit-details-marker]:hidden">
                {q}
                <ChevronDown
                  className="h-4 w-4 shrink-0 text-ink-500 transition-transform group-open:rotate-180"
                  aria-hidden
                />
              </summary>
              <p className="mt-3 text-sm leading-relaxed text-ink-600">{a}</p>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}
