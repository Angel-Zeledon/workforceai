import { ArrowRight, Check, PlayCircle } from 'lucide-react';

import { labsCopy } from '@/lib/labs-copy';
import type { Locale } from '@/lib/i18n';
import { EVAL_URL, LICENSE_PRICE, SALES_EMAIL } from '@/lib/app-url';

export function Pricing({ locale }: { locale: Locale }) {
  const c = labsCopy(locale).pricing;
  return (
    <section id="pricing" className="scroll-mt-16 border-t border-ink-100 bg-surface py-16 md:py-20">
      <div className="mx-auto max-w-4xl px-4 sm:px-6">
        <div className="text-center">
          <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">
            {c.eyebrow}
          </div>
          <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">
            {c.title}
          </h2>
        </div>
        <div className="mt-10 grid gap-8 rounded-2xl border border-line bg-surface p-6 shadow-sm md:grid-cols-[minmax(0,2fr)_minmax(0,3fr)] md:p-10">
          <div className="flex flex-col">
            <div className="text-sm font-medium text-ink-500">{c.license}</div>
            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-5xl font-semibold tracking-tight text-ink-900">
                {LICENSE_PRICE}
              </span>
              <span className="text-sm text-ink-500">{c.currency}</span>
            </div>
            <p className="mt-3 text-sm text-ink-600">
              {c.note}
            </p>
            <a
              href="#contact"
              className="mt-6 inline-flex items-center justify-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
            >
              {c.contactSales}
              <ArrowRight className="h-4 w-4" aria-hidden />
            </a>
            <a
              href={EVAL_URL}
              className="mt-3 inline-flex items-center justify-center gap-2 rounded-[9px] border border-ink-200 bg-surface px-5 py-3 text-sm font-medium text-ink-800 transition-colors hover:border-ink-300 hover:bg-ink-50"
            >
              <PlayCircle className="h-4 w-4" aria-hidden />
              {c.demoFirst}
            </a>
            <a href="#contact" className="mt-3 text-center text-xs text-ink-500 hover:text-ink-700">
              {SALES_EMAIL}
            </a>
          </div>
          <ul className="space-y-3 text-sm text-ink-700">
            {c.included.map((item) => (
              <li key={item} className="flex gap-3">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-line bg-surface p-5">
            <h3 className="text-sm font-semibold text-ink-900">{c.evalTitle}</h3>
            <p className="mt-2 text-sm text-ink-600">{c.evalBody}</p>
            <a href={EVAL_URL} className="mt-3 inline-block text-sm font-medium text-accent-600 hover:underline">
              {c.evalCta}
            </a>
          </div>
          <div className="rounded-2xl border border-line bg-surface p-5">
            <h3 className="text-sm font-semibold text-ink-900">{c.supportTitle}</h3>
            <p className="mt-2 text-sm text-ink-600">{c.supportBody}</p>
            <a
              href={`mailto:${SALES_EMAIL}`}
              className="mt-3 inline-block text-sm font-medium text-accent-600 hover:underline"
            >
              {SALES_EMAIL}
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}
