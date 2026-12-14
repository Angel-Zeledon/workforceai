/**
 * mymlflow Office page (/office, /es/office). Ported from the product's own
 * landing page: the copy lives in `lib/office-copy.ts` (Spanish is the original,
 * English follows it), the screenshots in `public/docs/img/office/`. Honesty notes of the
 * original are kept (what is built but not proven yet, what is planned) and there
 * is no price: Office is bought with a license, contact sales.
 */
import Image from 'next/image';
import Link from 'next/link';
import { ArrowRight, Check, PlayCircle } from 'lucide-react';
import type { ReactNode } from 'react';

import { Contact } from '@/app/(home)/sections/Contact';
import { Faq } from '@/app/(home)/sections/Faq';
import { NetworkCanvas } from '@/app/(home)/sections/NetworkCanvas';
import { ProductNotice } from '@/components/ProductNotice';
import { OFFICE_LOGIN_URL, OFFICE_TRIAL_URL } from '@/lib/app-url';
import { localePrefix, type Locale } from '@/lib/i18n';
import { officeCopy, type OfficeKey } from '@/lib/office-copy';

const UI = {
  en: {
    contactSales: 'Contact sales',
    tryDemo: 'Try the demo',
    haveDemo: 'Already have a demo account?',
    signIn: 'Sign in',
    trustCenter: 'Visit the trust center',
    docs: 'Read the technical docs',
    shotsNote: 'Screenshots of the hosted demo in simulation mode.',
    colOk: 'Works today',
    colDev: 'Built, not yet proven in real use',
    colSoon: 'Planned',
    licenseTitle: 'A license for your company',
    licenseBody:
      'mymlflow Office is bought with a license, not with a per-user or per-month subscription. It is sized to your company (departments, people and agents) and installed on your infrastructure. You choose the AI model: with your own keys you pay the consumption to your provider, and a local model runs on your hardware. We do not publish prices: contact sales.',
    licenseNote: 'No monthly fee per seat. The hosted site is a demo, not the product.',
    roles: 'The agents of an example office',
    hire: 'Hire from a template',
    labsTitle: 'Next step for your data team: mymlflow Labs',
    labsBody: 'Office covers what a company needs to give AI to every department. If your data team needs to train, deploy and monitor its own models with advanced ML, mymlflow Labs has everything it needs. It is an independent app, with its own accounts, installation and license.',
    labsCta: 'See mymlflow Labs',
    sourceNote: 'mymlflow Office is a project under development. This page describes its status to date; anything marked as simulation uses scripted responses, with no real AI.',
  },
  es: {
    contactSales: 'Contactar ventas',
    tryDemo: 'Probar la demo',
    haveDemo: '¿Ya tienes una cuenta de demo?',
    signIn: 'Iniciar sesión',
    trustCenter: 'Ir al centro de confianza',
    docs: 'Leer la documentación técnica',
    shotsNote: 'Capturas de la demo alojada en modo simulación.',
    colOk: 'Funciona hoy',
    colDev: 'Construido, aún sin probar en uso real',
    colSoon: 'Planeado',
    licenseTitle: 'Una licencia para tu empresa',
    licenseBody:
      'mymlflow Oficinas se compra con una licencia, no con una suscripción por usuario ni por mes. Se dimensiona a tu empresa (departamentos, personas y agentes) y se instala en tu infraestructura. Tú eliges el modelo de IA: con tus propias claves pagas el consumo a tu proveedor, y un modelo local corre en tu hardware. No publicamos precios: contacta a ventas.',
    licenseNote: 'Sin cuota mensual por puesto. El sitio alojado es una demo, no el producto.',
    roles: 'Los agentes de una oficina de ejemplo',
    hire: 'Contrata desde una plantilla',
    labsTitle: 'Siguiente paso para tu equipo de datos: mymlflow Laboratorio',
    labsBody: 'Oficinas cubre lo que una empresa necesita para dar IA a cada departamento. Si tu equipo de datos necesita entrenar, desplegar y vigilar sus propios modelos con ML avanzado, en mymlflow Laboratorio tiene todo lo que necesita. Es una app independiente, con sus propias cuentas, instalación y licencia.',
    labsCta: 'Ver mymlflow Laboratorio',
    sourceNote: 'mymlflow Oficinas es un proyecto en desarrollo. Esta página describe su estado hasta hoy; lo marcado como simulación usa respuestas guionizadas, sin IA real.',
  },
} as const;

const SHOTS = [
  { id: 'office', file: 'office-department', k: 'shots.office' },
  { id: 'appr', file: 'office-approvals', k: 'shots.appr' },
  { id: 'proj', file: 'office-agent-builder', k: 'shots.proj' },
  { id: 'dash', file: 'office-company', k: 'shots.dash' },
] as const;

const COL_OK = [1, 2, 3, 10, 11, 12, 17, 18, 4];
const COL_DEV = [16, 19, 20, 21, 22, 5, 6, 13, 14, 15, 9];
const COL_SOON = [7, 8];
const FAQ_ORDER = [1, 2, 3, 4, 5, 8, 9, 6, 7];
const ROLES = ['sales', 'legal', 'accounting', 'analyst', 'ops', 'hr', 'assistant'];

function Section({
  id,
  alt = false,
  kicker,
  title,
  lead,
  children,
}: {
  id: string;
  alt?: boolean;
  kicker?: string;
  title: string;
  lead?: string;
  children: ReactNode;
}) {
  return (
    <section id={id} className={`scroll-mt-16 border-t border-ink-100 py-16 md:py-20 ${alt ? 'bg-canvas' : 'bg-surface'}`}>
      <div className="mx-auto max-w-6xl px-4 sm:px-6">
        <div className="mx-auto max-w-3xl text-center">
          {kicker && <div className="text-xs font-semibold uppercase tracking-wider text-accent-600">{kicker}</div>}
          <h2 className="mt-2 text-balance text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">{title}</h2>
          {lead && <p className="mt-4 text-pretty text-base leading-relaxed text-ink-600">{lead}</p>}
        </div>
        <div className="mt-10">{children}</div>
      </div>
    </section>
  );
}

function Cards({ items, cols = 3 }: { items: ReadonlyArray<{ t: string; d: string; tag?: string }>; cols?: 2 | 3 | 4 }) {
  const grid = cols === 2 ? 'md:grid-cols-2' : cols === 4 ? 'md:grid-cols-2 lg:grid-cols-4' : 'md:grid-cols-2 lg:grid-cols-3';
  return (
    <ul className={`grid gap-4 ${grid}`}>
      {items.map((i) => (
        <li key={i.t} className="rounded-2xl border border-line bg-surface p-5">
          <h3 className="text-sm font-semibold text-ink-900">{i.t}</h3>
          <p className="mt-2 text-sm leading-relaxed text-ink-600">{i.d}</p>
          {i.tag && <p className="mt-3 text-xs font-medium text-accent-700">{i.tag}</p>}
        </li>
      ))}
    </ul>
  );
}

function Note({ children }: { children: ReactNode }) {
  return (
    <p className="mx-auto mt-6 max-w-3xl rounded-xl border border-dashed border-ink-300 bg-surface px-4 py-3 text-center text-sm text-ink-600">
      {children}
    </p>
  );
}

export function OfficePage({ locale }: { locale: Locale }) {
  const c = officeCopy(locale);
  const u = UI[locale];
  const prefix = localePrefix(locale);
  const g = (key: string): string => {
    const v = c[key as OfficeKey];
    if (v === undefined) throw new Error(`office copy: missing key "${key}"`);
    return v;
  };
  const td = (p: string, n: number, tag = false) =>
    Array.from({ length: n }, (_, i) => ({ t: g(`${p}.${i + 1}.t`), d: g(`${p}.${i + 1}.d`), tag: tag ? g(`${p}.${i + 1}.tag`) : undefined }));
  const named = (keys: string[]) => keys.map((k) => ({ t: g(`${k}.t`), d: g(`${k}.d`) }));
  const docs = `${prefix}/docs/office/`;
  const trust = `${prefix}/docs/office/trust/security-overview/`;

  return (
    <>
      <ProductNotice locale={locale} product="office" />

      <section className="relative overflow-hidden bg-canvas">
        <div aria-hidden className="absolute inset-0 bg-[radial-gradient(ellipse_at_center,rgb(var(--surface))_0%,rgb(var(--canvas))_100%)]" />
        <NetworkCanvas />
        <div className="relative mx-auto max-w-6xl px-4 pb-14 pt-16 sm:px-6 md:pb-20 md:pt-24">
          <div className="mx-auto max-w-3xl text-center">
            <h1 className="text-balance text-4xl font-semibold tracking-tight text-ink-900 sm:text-5xl md:text-6xl">
              {g('hero.titleLead')}{' '}
              <span className="bg-gradient-to-br from-accent-600 to-cyan-500 bg-clip-text text-transparent">{g('hero.titleAccent')}</span>
            </h1>
            <p className="mt-6 text-pretty text-lg text-ink-600">{g('hero.sub')}</p>
            <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <a href="#contact" className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700">
                {u.contactSales}
                <ArrowRight className="h-4 w-4" aria-hidden />
              </a>
              <a href={OFFICE_TRIAL_URL} className="inline-flex items-center gap-2 rounded-[9px] border border-accent-200 bg-surface px-5 py-3 text-sm font-medium text-accent-700 transition-colors hover:border-accent-300 hover:bg-accent-50">
                <PlayCircle className="h-4 w-4" aria-hidden />
                {u.tryDemo}
              </a>
            </div>
            <p className="mt-4 text-xs text-ink-500">
              {u.haveDemo}{' '}
              <a href={OFFICE_LOGIN_URL} className="font-medium text-accent-600 hover:text-accent-700">
                {u.signIn}
              </a>
            </p>
            <p className="mx-auto mt-2 max-w-xl text-xs text-ink-500">{g('hero.note')}</p>
          </div>
          <figure className="mx-auto mt-12 max-w-4xl overflow-hidden rounded-2xl border border-line bg-surface shadow-lg">
            <Image src={`/docs/img/office/office-department-${locale}.webp`} width={2880} height={1800} priority alt={g('shots.office.alt')} className="h-auto w-full" />
          </figure>
          <div className="mx-auto mt-10 max-w-4xl">
            <p className="text-center text-xs font-semibold uppercase tracking-wider text-ink-500">{g('facts.k')}</p>
            <ul className="mt-4 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {([
                ['13', 'facts.1'],
                ['32', 'facts.2'],
                ['6', 'facts.3'],
                ['0', 'facts.4'],
              ] as const).map(([num, key]) => (
                <li key={key} className="rounded-2xl border border-line bg-surface p-4">
                  <b className="text-2xl font-semibold text-accent-700">{num}</b>
                  <span className="mt-1 block text-xs leading-relaxed text-ink-600">{g(key)}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>

      <Section id="problem" kicker={g('problem.kicker')} title={g('problem.title')} lead={g('problem.lead')}>
        <Cards items={[1, 2, 3].map((n) => ({ t: g(`problem.q${n}`), d: g(`problem.a${n}`) }))} />
        <p className="mx-auto mt-8 max-w-3xl text-center text-lg font-medium text-ink-800">{g('problem.close')}</p>
      </Section>

      <Section id="how" alt kicker={g('how.kicker')} title={g('how.title')} lead={g('how.lead')}>
        <ol className="grid gap-4 md:grid-cols-2 lg:grid-cols-5">
          {[1, 2, 3, 4, 5].map((n) => (
            <li key={n} className="rounded-2xl border border-line bg-surface p-5">
              <span className="text-xs font-semibold text-accent-600">0{n}</span>
              <h3 className="mt-1 text-sm font-semibold text-ink-900">{g(`f${n}.t`)}</h3>
              <p className="mt-2 text-sm leading-relaxed text-ink-600">{g(`f${n}.d`)}</p>
            </li>
          ))}
        </ol>
        <p className="mt-4 text-center text-xs text-ink-500">
          {g('how.example')} · {g('how.plan')}
        </p>
      </Section>

      <Section id="profiles" kicker={g('pf.kicker')} title={g('pf.title')} lead={g('pf.lead')}>
        <Cards items={td('pf', 4, true)} cols={2} />
      </Section>

      <Section id="app" alt kicker={g('shots.kicker')} title={g('shots.title')} lead={g('shots.lead')}>
        <div className="grid gap-6 md:grid-cols-2">
          {SHOTS.map((s) => (
            <figure key={s.id} className="overflow-hidden rounded-2xl border border-line bg-surface">
              <Image src={`/docs/img/office/${s.file}-${locale}.webp`} width={2880} height={1800} loading="lazy" alt={g(`${s.k}.alt`)} className="h-auto w-full" />
              <figcaption className="p-4">
                <span className="text-sm font-semibold text-ink-900">{g(`${s.k}.t`)}</span>
                <span className="mt-1 block text-sm text-ink-600">{g(`${s.k}.d`)}</span>
              </figcaption>
            </figure>
          ))}
        </div>
        <p className="mt-4 text-center text-xs text-ink-500">{u.shotsNote}</p>
      </Section>

      <Section id="control" kicker={g('control.kicker')} title={g('control.title')} lead={g('control.lead')}>
        <Cards items={named(['c.appr', 'c.cost', 'c.kill', 'c.audit', 'c.vault', 'c.proj', 'c.tpl', 'c.es'])} />
      </Section>

      <Section id="traceability" alt kicker={g('tr.kicker')} title={g('tr.title')} lead={g('tr.lead')}>
        <Cards items={td('tr', 5)} />
        <Note>{g('tr.note')}</Note>
      </Section>

      <Section id="governance" kicker={g('gv.kicker')} title={g('gv.title')} lead={g('gv.lead')}>
        <Cards items={td('gv', 8)} cols={4} />
      </Section>

      <Section id="team" alt kicker={g('team.kicker')} title={g('team.title')} lead={g('team.lead')}>
        <h3 className="text-center text-sm font-semibold text-ink-900">{u.roles}</h3>
        <div className="mt-4">
          <Cards items={ROLES.map((r) => ({ t: g(`r.${r}.t`), d: g(`r.${r}.d`) }))} cols={4} />
        </div>
        <div className="mx-auto mt-8 max-w-3xl rounded-2xl border border-line bg-surface p-5">
          <h3 className="text-sm font-semibold text-ink-900">{g('team.more.t')}</h3>
          <p className="mt-1 text-sm text-ink-600">{g('team.more.d')}</p>
          <ul className="mt-3 flex flex-wrap gap-2">
            {[1, 2, 3, 4, 5, 6].map((n) => (
              <li key={n} className="rounded-full border border-accent-200 bg-accent-50 px-3 py-1 text-xs text-accent-800">
                {g(`pro.${n}`)}
              </li>
            ))}
          </ul>
        </div>
        <Note>{g('team.note')}</Note>
      </Section>

      <Section id="model" kicker={g('m.kicker')} title={g('m.title')} lead={g('m.lead')}>
        <Cards items={td('m', 4)} cols={2} />
        <Note>{g('m.note')}</Note>
      </Section>

      <Section id="data" alt kicker={g('dt.kicker')} title={g('dt.title')} lead={g('dt.lead')}>
        <Cards items={td('dt', 6)} />
        <Note>{g('dt.note')}</Note>
      </Section>

      <Section id="identity" kicker={g('id.kicker')} title={g('id.title')} lead={g('id.lead')}>
        <Cards items={td('id', 4)} cols={2} />
        <Note>{g('id.note')}</Note>
      </Section>

      <Section id="channels" alt kicker={g('ch.kicker')} title={g('ch.title')} lead={g('ch.lead')}>
        <Cards items={td('ch', 8)} cols={4} />
      </Section>

      <Section id="departments" kicker={g('ct.kicker')} title={g('ct.title')} lead={g('ct.lead')}>
        <Cards items={td('dp', 13)} />
        <Note>{g('dp.note')}</Note>
      </Section>

      <Section id="capabilities" alt kicker={g('cp.kicker')} title={g('cp.title')} lead={g('cp.lead')}>
        <Cards items={td('cp', 7)} />
        <Note>{g('cp.note')}</Note>
      </Section>

      <Section id="adoption" kicker={g('ad.kicker')} title={g('ad.title')} lead={g('ad.lead')}>
        <Cards items={td('ad', 6)} />
      </Section>

      <Section id="security" alt kicker={g('trust.kicker')} title={g('trust.title')} lead={g('trust.lead')}>
        <Cards items={[1, 2, 3, 4].map((n) => ({ t: g(`t${n}.t`), d: g(`t${n}.d`) }))} cols={2} />
        <div className="mx-auto mt-6 max-w-3xl rounded-2xl border border-line bg-surface p-5">
          <h3 className="text-sm font-semibold text-ink-900">{g('trust.not.t')}</h3>
          <p className="mt-2 text-sm leading-relaxed text-ink-600">{g('trust.not.d')}</p>
          <Link href={trust} className="mt-3 inline-flex items-center gap-1 text-sm font-medium text-accent-600 hover:underline">
            {u.trustCenter}
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        </div>
      </Section>

      <Section id="status" kicker={g('status.kicker')} title={g('status.title')} lead={g('status.lead')}>
        <div className="grid gap-4 lg:grid-cols-3">
          {(
            [
              [u.colOk, COL_OK, 'border-emerald-200'],
              [u.colDev, COL_DEV, 'border-amber-200'],
              [u.colSoon, COL_SOON, 'border-ink-200'],
            ] as const
          ).map(([label, ids, border]) => (
            <section key={label} className={`rounded-2xl border bg-surface p-5 ${border}`}>
              <h3 className="text-sm font-semibold text-ink-900">{label}</h3>
              <ul className="mt-3 space-y-4">
                {ids.map((n) => (
                  <li key={n}>
                    <h4 className="text-sm font-medium text-ink-900">{g(`st.${n}.t`)}</h4>
                    <p className="mt-1 text-sm leading-relaxed text-ink-600">{g(`st.${n}.d`)}</p>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </Section>

      <Section id="onprem" alt kicker={g('onprem.kicker')} title={g('onprem.title')} lead={g('onprem.lead')}>
        <Cards items={td('onprem', 4)} cols={2} />
        <div className="mt-6 text-center">
          <a href="#contact" className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700">
            {u.contactSales}
            <ArrowRight className="h-4 w-4" aria-hidden />
          </a>
        </div>
      </Section>

      <section id="license" className="scroll-mt-16 border-t border-ink-100 bg-surface py-16 md:py-20">
        <div className="mx-auto max-w-3xl px-4 text-center sm:px-6">
          <h2 className="text-3xl font-semibold tracking-tight text-ink-900 md:text-4xl">{u.licenseTitle}</h2>
          <p className="mt-4 text-base leading-relaxed text-ink-600">{u.licenseBody}</p>
          <ul className="mx-auto mt-6 max-w-xl space-y-2 text-left text-sm text-ink-700">
            {['m.1', 'm.4'].map((k) => (
              <li key={k} className="flex gap-3">
                <Check className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" aria-hidden />
                <span>{g(`${k}.d`)}</span>
              </li>
            ))}
          </ul>
          <div className="mt-6 flex flex-col items-center justify-center gap-3 sm:flex-row">
            <a href="#contact" className="inline-flex items-center gap-2 rounded-[9px] bg-accent-600 px-5 py-3 text-sm font-medium text-white shadow-sm transition-colors hover:bg-accent-700">
              {u.contactSales}
              <ArrowRight className="h-4 w-4" aria-hidden />
            </a>
            <Link href={docs} className="text-sm font-medium text-accent-600 hover:underline">
              {u.docs}
            </Link>
          </div>
          <p className="mt-4 text-xs text-ink-500">{u.licenseNote}</p>
        </div>
      </section>

      <Section id="use" alt kicker={g('use.kicker')} title={g('use.title')} lead={g('use.lead')}>
        <Cards items={td('use', 4)} cols={4} />
        <div className="mt-6 text-center">
          <a href={OFFICE_TRIAL_URL} className="inline-flex items-center gap-2 rounded-[9px] border border-accent-200 bg-surface px-5 py-3 text-sm font-medium text-accent-700 transition-colors hover:border-accent-300 hover:bg-accent-50">
            <PlayCircle className="h-4 w-4" aria-hidden />
            {u.tryDemo}
          </a>
        </div>
      </Section>

      <section id="labs" className="scroll-mt-16 border-t border-ink-100 bg-surface py-14">
        <div className="mx-auto max-w-3xl px-4 text-center sm:px-6">
          <h2 className="text-2xl font-semibold tracking-tight text-ink-900">{u.labsTitle}</h2>
          <p className="mt-3 text-sm leading-relaxed text-ink-600">{u.labsBody}</p>
          <Link href={`${prefix}/labs/`} className="mt-4 inline-flex items-center gap-1 text-sm font-medium text-accent-600 hover:underline">
            {u.labsCta}
            <ArrowRight className="h-3.5 w-3.5" aria-hidden />
          </Link>
        </div>
      </section>

      <Contact locale={locale} product="office" />
      <Faq locale={locale} title={g('faq.title')} items={FAQ_ORDER.map((n) => [g(`faq.q${n}`), g(`faq.a${n}`)] as const)} />

      <p className="border-t border-ink-100 bg-canvas px-4 py-6 text-center text-xs text-ink-500">{u.sourceNote}</p>
    </>
  );
}
