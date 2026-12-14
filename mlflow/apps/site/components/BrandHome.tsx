/** mymlflow home page: the brand and its two independent products side by side. */
import Link from 'next/link';
import { ArrowRight, Building2, Check, FlaskConical, PlayCircle } from 'lucide-react';

import { Contact } from '@/app/(home)/sections/Contact';
import { Faq } from '@/app/(home)/sections/Faq';
import { NetworkCanvas } from '@/app/(home)/sections/NetworkCanvas';
import { OFFICE_TRIAL_URL, PORTAL_URL } from '@/lib/app-url';
import { brandCopy } from '@/lib/brand-copy';
import { localePrefix, type Locale } from '@/lib/i18n';

type ProductCard = ReturnType<typeof brandCopy>['products']['office'];

function Product({
  card,
  who,
  docs,
  href,
  docsHref,
  demoHref,
  Icon,
}: {
  card: ProductCard;
  who: string;
  docs: string;
  href: string;
  docsHref: string;
  demoHref: string;
  Icon: typeof Building2;
}) {
  return (
    <article className="flex flex-col rounded-2xl border border-line bg-surface p-6 shadow-sm md:p-8">
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-[10px] bg-accent-50 text-accent-600">
          <Icon className="h-5 w-5" aria-hidden />
        </span>
        <div>
          <h3 className="text-xl font-semibold tracking-tight text-ink-900">{card.name}</h3>
          <p className="text-sm text-ink-500">{card.tag}</p>
        </div>
      </div>
      <p className="mt-5 text-sm leading-relaxed text-ink-700">{card.body}</p>
      <p className="mt-4 text-sm leading-relaxed text-ink-600">
        <span className="font-medium text-ink-900">{who}: </span>
        {card.who}
      </p>
      <ul className="mt-5 space-y-2.5 text-sm text-ink-700">
        {card.points.map((p) => (
          <li key={p} className="flex gap-3">
            <Check className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
            <span>{p}</span>
          </li>
        ))}
      </ul>
      <p className="mt-5 text-xs text-ink-500">{card.price}</p>
      <div className="mt-auto flex flex-wrap items-center gap-3 pt-6">
        <Link
          href={href}
          className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-4 py-2.5 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
        >
          {card.cta}
          <ArrowRight className="h-4 w-4" aria-hidden />
        </Link>
        <a
          href={demoHref}
          className="inline-flex items-center gap-2 rounded-[9px] border border-accent-200 bg-surface px-4 py-2.5 text-sm font-medium text-accent-700 transition-colors hover:border-accent-300 hover:bg-accent-50"
        >
          <PlayCircle className="h-4 w-4" aria-hidden />
          {card.demo}
        </a>
        <Link href={docsHref} className="text-sm font-medium text-ink-600 hover:text-ink-900">
          {docs}
        </Link>
      </div>
    </article>
  );
}

export function BrandHome({ locale }: { locale: Locale }) {
  const c = brandCopy(locale);
  const prefix = localePrefix(locale);
  return (
    <>
      <section className="relative overflow-hidden bg-canvas">
        <div
          aria-hidden
          className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgb(var(--surface))_0%,rgb(var(--canvas))_100%)]"
        />
        <NetworkCanvas />
        <div className="relative mx-auto max-w-6xl px-4 pb-14 pt-16 sm:px-6 md:pb-20 md:pt-24">
          <div className="mx-auto max-w-3xl text-center">
            <h1 className="text-balance text-4xl font-semibold tracking-tight text-ink-900 sm:text-5xl md:text-6xl">
              {c.hero.titleLead}{' '}
              <span className="bg-gradient-to-br from-accent-600 to-cyan-500 bg-clip-text text-transparent">
                {c.hero.titleAccent}
              </span>
            </h1>
            <p className="mt-6 text-pretty text-lg text-ink-600 md:text-xl">{c.hero.body}</p>
            <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <a
                href="#contact"
                className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700"
              >
                {c.hero.contactSales}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </a>
              <a
                href={PORTAL_URL}
                className="inline-flex items-center gap-2 rounded-[9px] border border-ink-200 bg-surface px-5 py-3 text-sm font-medium text-ink-800 transition-colors hover:border-ink-300 hover:bg-ink-50"
              >
                {c.hero.enter}
              </a>
            </div>
            <p className="mt-3 text-xs text-ink-500">{c.hero.enterHint}</p>
          </div>
        </div>
      </section>

      <section id="products" className="scroll-mt-16 border-t border-ink-100 bg-surface py-16 md:py-20">
        <div className="mx-auto max-w-6xl px-4 sm:px-6">
          <div className="text-center">
            <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">{c.products.eyebrow}</div>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">{c.products.title}</h2>
          </div>
          <div className="mt-10">
            <Product
              card={c.products.office}
              who={c.products.forWhom}
              docs={c.products.docs}
              href={`${prefix}/office/`}
              docsHref={`${prefix}/docs/office/`}
              demoHref={OFFICE_TRIAL_URL}
              Icon={Building2}
            />
          </div>
          <div className="mt-6 flex flex-col gap-4 rounded-2xl border border-line bg-canvas p-5 md:flex-row md:items-center md:justify-between">
            <div className="flex items-start gap-3">
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[10px] bg-surface text-accent-600">
                <FlaskConical className="h-4 w-4" aria-hidden />
              </span>
              <div>
                <h3 className="text-sm font-semibold text-ink-900">
                  {c.products.labsLine} {c.products.labs.name}
                </h3>
                <p className="mt-1 max-w-2xl text-sm leading-relaxed text-ink-600">{c.products.labsText}</p>
                <p className="mt-1 text-xs text-ink-500">{c.products.labs.price}</p>
              </div>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-3">
              <Link href={`${prefix}/labs/`} className="inline-flex items-center gap-1.5 rounded-[9px] border border-accent-200 bg-surface px-4 py-2 text-sm font-medium text-accent-700 hover:border-accent-300 hover:bg-accent-50">
                {c.products.labs.cta}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </Link>
              <Link href={`${prefix}/docs/`} className="text-sm font-medium text-ink-600 hover:text-ink-900">
                {c.products.docs}
              </Link>
            </div>
          </div>
        </div>
      </section>

      <section className="border-t border-ink-100 bg-canvas py-16 md:py-20">
        <div className="mx-auto max-w-5xl px-4 sm:px-6">
          <div className="text-center">
            <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">{c.independent.eyebrow}</div>
            <h2 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">{c.independent.title}</h2>
          </div>
          <ul className="mt-10 grid gap-4 md:grid-cols-3">
            {c.independent.items.map(([t, d]) => (
              <li key={t} className="rounded-2xl border border-line bg-surface p-5">
                <h3 className="text-sm font-semibold text-ink-900">{t}</h3>
                <p className="mt-2 text-sm leading-relaxed text-ink-600">{d}</p>
              </li>
            ))}
          </ul>
        </div>
      </section>

      <Contact locale={locale} />
      <Faq locale={locale} items={c.faq.items} title={c.faq.title} />
    </>
  );
}
