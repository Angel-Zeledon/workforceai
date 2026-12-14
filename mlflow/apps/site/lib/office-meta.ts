import type { Metadata } from 'next';

import { OG_LOCALE, localePrefix, type Locale } from './i18n';
import { SITE_URL } from './site-url';

const META = {
  en: {
    title: 'mymlflow Office — AI agents for every department, on-premise and traceable',
    description:
      'mymlflow Office gives AI agents to every department and subdepartment of a large company, on your infrastructure and with traceability of everything: approvals, spending caps, chained audit and the model you choose, with your own keys or local. A license, not a subscription; contact sales.',
    og: 'AI agents for every department of a large company: approvals, spending caps, audit and the model you choose. On-premise, with a license.',
  },
  es: {
    title: 'mymlflow Oficinas — agentes de IA para cada departamento, on-premise y con trazabilidad',
    description:
      'mymlflow Oficinas da agentes de IA a cada departamento y subdepartamento de una empresa grande, en tu infraestructura y con trazabilidad de todo: aprobaciones, topes de gasto, auditoría encadenada y el modelo que tú elijas, con tus claves o local. Licencia, no suscripción; contacta a ventas.',
    og: 'Agentes de IA para cada departamento de una empresa grande: aprobaciones, topes de gasto, auditoría y el modelo que tú elijas. On-premise, con licencia.',
  },
} as const;

/** mymlflow Office page metadata: canonical, hreflang alternates and Open Graph. */
export function officeMetadata(locale: Locale): Metadata {
  const m = META[locale];
  const path = `${localePrefix(locale)}/office/`;
  return {
    title: { absolute: m.title },
    description: m.description,
    alternates: { canonical: path, languages: { en: '/office/', es: '/es/office/', 'x-default': '/office/' } },
    openGraph: { type: 'website', locale: OG_LOCALE[locale], url: `${SITE_URL}${path}`, siteName: 'mymlflow', title: m.title, description: m.og },
    twitter: { card: 'summary_large_image', title: m.title, description: m.og },
  };
}
