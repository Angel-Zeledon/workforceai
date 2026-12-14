import { ArrowRight } from 'lucide-react';
import Link from 'next/link';

import type { Product } from '@/lib/app-url';
import { localePrefix, type Locale } from '@/lib/i18n';

const COPY = {
  en: {
    office: {
      text: 'mymlflow Office is the main, complete product: one office covers everything a large company needs to give AI to each department. It is an independent app with its own license.',
      cta: 'Data team needing advanced ML? See mymlflow Labs',
    },
    labs: {
      text: 'mymlflow Labs complements mymlflow Office for data and ML teams that need to train, deploy and monitor their own models. It is an independent app with its own accounts, installation and license.',
      cta: 'See mymlflow Office',
    },
  },
  es: {
    office: {
      text: 'mymlflow Oficinas es el producto principal y completo: una oficina cubre todo lo que un corporativo necesita para dar IA a cada departamento. Es una app independiente, con su propia licencia.',
      cta: '¿Tu equipo de datos necesita ML avanzado? Ver mymlflow Laboratorio',
    },
    labs: {
      text: 'mymlflow Laboratorio complementa a mymlflow Oficinas para los equipos de datos y ML que necesitan entrenar, desplegar y vigilar sus propios modelos. Es una app independiente, con sus propias cuentas, instalación y licencia.',
      cta: 'Ver mymlflow Oficinas',
    },
  },
} as const;

/** Thin strip under the header of a product page: says the two apps are independent and links to the other. */
export function ProductNotice({ locale, product }: { locale: Locale; product: Product }) {
  const c = COPY[locale][product];
  const other = product === 'office' ? 'labs' : 'office';
  return (
    <div className="border-b border-ink-100 bg-accent-50/60">
      <div className="mx-auto flex max-w-6xl flex-col gap-1 px-4 py-2 text-xs text-ink-700 sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <span>{c.text}</span>
        <Link href={`${localePrefix(locale)}/${other}/`} className="inline-flex items-center gap-1 whitespace-nowrap font-medium text-accent-700 hover:text-accent-800">
          {c.cta}
          <ArrowRight className="h-3 w-3" aria-hidden />
        </Link>
      </div>
    </div>
  );
}
