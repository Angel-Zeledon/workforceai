/** Server components for /legal and /legal/<doc> (and the /es copies). */
import Link from 'next/link';

import { LegalText } from '@/components/legal/LegalText';
import { LEGAL_UPDATED } from '@/lib/legal-entity';
import { LEGAL_DOCS, getLegalDoc } from '@/lib/legal';
import type { Block } from '@/lib/legal/types';
import { localePrefix, type Locale } from '@/lib/i18n';

const UI = {
  en: {
    title: 'Legal',
    intro:
      'One brand, two independent products, each sold with an on-premise license: mymlflow Office (AI agents for large companies) and mymlflow Labs (machine learning platform). These pages cover both, this website and the hosted evaluation versions. When you install a product on your own infrastructure, you operate it and you are responsible for your data: we do not process it.',
    updated: 'Last updated',
    contents: 'Contents',
    all: 'All legal documents',
    nav: 'Legal documents',
  },
  es: {
    title: 'Legal',
    intro:
      'Una marca, dos productos independientes, cada uno con licencia on-premise: mymlflow Oficinas (agentes de IA para corporativos) y mymlflow Laboratorio (plataforma de aprendizaje automático). Estas páginas cubren los dos, este sitio web y las versiones alojadas de evaluación. Cuando instala un producto en su propia infraestructura, usted lo opera y es responsable de sus datos: nosotros no los tratamos.',
    updated: 'Última actualización',
    contents: 'Contenido',
    all: 'Todos los documentos legales',
    nav: 'Documentos legales',
  },
} as const;

function Blocks({ blocks, locale }: { blocks: Block[]; locale: Locale }) {
  return (
    <>
      {blocks.map((b, i) => {
        if (b.k === 'p') return <p key={i}><LegalText text={b.t[locale]} locale={locale} /></p>;
        if (b.k === 'note') {
          return (
            <p key={i} className="rounded-lg border border-accent-100 bg-accent-50 px-4 py-3 text-ink-800">
              <LegalText text={b.t[locale]} locale={locale} />
            </p>
          );
        }
        if (b.k === 'ul') {
          return (
            <ul key={i} className="list-disc space-y-1 pl-5">
              {b.items.map((it, j) => (
                <li key={j}><LegalText text={it[locale]} locale={locale} /></li>
              ))}
            </ul>
          );
        }
        return (
          <div key={i} className="overflow-x-auto rounded-lg border border-ink-100">
            <table className="w-full text-left text-xs">
              <thead className="bg-ink-50 text-ink-500">
                <tr>
                  {b.head.map((h, j) => (
                    <th key={j} className="px-3 py-2 font-medium">{h[locale]}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {b.rows.map((r, j) => (
                  <tr key={j} className="border-t border-ink-100 align-top">
                    {r.map((c, k) => (
                      <td key={k} className="px-3 py-2"><LegalText text={c[locale]} locale={locale} /></td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
    </>
  );
}

function DocNav({ locale, current }: { locale: Locale; current?: string }) {
  const prefix = localePrefix(locale);
  return (
    <nav aria-label={UI[locale].nav} className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {LEGAL_DOCS.map((d) => (
        <Link
          key={d.slug}
          href={`${prefix}/legal/${d.slug}/`}
          aria-current={d.slug === current ? 'page' : undefined}
          className={d.slug === current ? 'font-medium text-ink-900' : 'text-accent-700 hover:underline'}
        >
          {d.title[locale]}
        </Link>
      ))}
    </nav>
  );
}

export function LegalIndexPage({ locale }: { locale: Locale }) {
  const u = UI[locale];
  const prefix = localePrefix(locale);
  return (
    <main lang={locale} className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
      <h1 className="text-3xl font-semibold tracking-tight text-ink-900">{u.title}</h1>
      <p className="mt-3 text-sm leading-relaxed text-ink-600">{u.intro}</p>
      <p className="mt-2 text-xs text-ink-500">{u.updated}: {LEGAL_UPDATED}</p>
      <ul className="mt-8 divide-y divide-ink-100 rounded-xl border border-ink-100">
        {LEGAL_DOCS.map((d) => (
          <li key={d.slug}>
            <Link href={`${prefix}/legal/${d.slug}/`} className="block px-4 py-4 hover:bg-ink-50">
              <span className="font-medium text-ink-900">{d.title[locale]}</span>
              <span className="mt-1 block text-sm text-ink-600">{d.description[locale]}</span>
            </Link>
          </li>
        ))}
      </ul>
    </main>
  );
}

export function LegalDocPage({ locale, slug }: { locale: Locale; slug: string }) {
  const doc = getLegalDoc(slug);
  if (!doc) return null;
  const u = UI[locale];
  const prefix = localePrefix(locale);
  return (
    <main lang={locale} className="mx-auto max-w-3xl px-4 py-12 sm:px-6">
      <p className="text-sm">
        <Link href={`${prefix}/legal/`} className="text-accent-700 hover:underline">{u.all}</Link>
      </p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink-900">{doc.title[locale]}</h1>
      <p className="mt-1 text-sm text-ink-500">{u.updated}: {LEGAL_UPDATED}</p>
      <nav aria-label={u.contents} className="mt-6 rounded-xl border border-ink-100 bg-ink-50/50 p-4">
        <p className="text-xs font-medium uppercase tracking-wide text-ink-500">{u.contents}</p>
        <ol className="mt-2 list-decimal space-y-1 pl-5 text-sm">
          {doc.sections.map((s) => (
            <li key={s.id}><a href={`#${s.id}`} className="text-accent-700 hover:underline">{s.title[locale]}</a></li>
          ))}
        </ol>
      </nav>
      <div className="mt-8 space-y-8">
        {doc.sections.map((s) => (
          <section key={s.id} id={s.id} className="scroll-mt-20">
            <h2 className="text-lg font-semibold text-ink-900">{s.title[locale]}</h2>
            <div className="mt-2 space-y-3 text-sm leading-relaxed text-ink-700">
              <Blocks blocks={s.blocks} locale={locale} />
            </div>
          </section>
        ))}
      </div>
      <div className="mt-12 border-t border-ink-100 pt-6">
        <DocNav locale={locale} current={doc.slug} />
      </div>
    </main>
  );
}
