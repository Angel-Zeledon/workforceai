/** Locales and UI strings of the portal. English is the source at `/`; Spanish lives under `/es`. */
export const LOCALES = ['en', 'es'] as const;
export type Locale = (typeof LOCALES)[number];
export const DEFAULT_LOCALE: Locale = 'en';
export const OG_LOCALE: Record<Locale, string> = { en: 'en_US', es: 'es_ES' };

export const localePrefix = (l: Locale) => (l === DEFAULT_LOCALE ? '' : `/${l}`);

const en = {
  htmlLang: 'en',
  title: 'mymlflow: choose your app',
  description:
    'mymlflow has two independent apps: Office, AI agents for every department, and Labs, the platform to train, deploy and monitor machine learning models.',
  heading: 'Where do you want to go?',
  intro: 'mymlflow has two apps. Pick the one you work in.',
  notice: 'Office and Labs are separate apps with their own accounts and installations. The same sign-in does not work in both.',
  enterLast: 'Enter {app}',
  lastHint: 'You used it last time.',
  goDirect: 'Go straight there next time',
  goDirectHint: 'You can come back to this page any time with the link at the bottom.',
  redirecting: 'Taking you to {app}…',
  stay: 'Stay on this page',
  open: 'Open {app}',
  learn: 'Learn',
  docs: 'Documentation',
  backToPortal: 'Back to this page (choose an app)',
  website: 'mymlflow.com',
  sales: 'Contact sales',
  footer: 'Both apps are sold with an on-premise license.',
  language: 'Español',
  apps: {
    office: {
      name: 'mymlflow Office',
      short: 'Office',
      tagline: 'AI agents for every department',
      body: 'AI agents for each department of your company, with approvals, budgets and full traceability.',
    },
    labs: {
      name: 'mymlflow Labs',
      short: 'Labs',
      tagline: 'Machine learning and data',
      body: 'Train, deploy and monitor machine learning models and data.',
    },
  },
};

export type Dict = typeof en;

const es: Dict = {
  htmlLang: 'es',
  title: 'mymlflow: elige tu app',
  description:
    'mymlflow tiene dos apps independientes: Oficinas, agentes de IA para cada departamento, y Laboratorio, la plataforma para entrenar, desplegar y vigilar modelos de aprendizaje automático.',
  heading: '¿A dónde quieres ir?',
  intro: 'mymlflow tiene dos apps. Elige la que usas en tu trabajo.',
  notice: 'Oficinas y Laboratorio son apps separadas, con cuentas e instalaciones propias. El mismo acceso no sirve en las dos.',
  enterLast: 'Entrar a {app}',
  lastHint: 'Fue la última que usaste.',
  goDirect: 'Ir directo la próxima vez',
  goDirectHint: 'Puedes volver a esta página cuando quieras con el enlace del final.',
  redirecting: 'Te llevamos a {app}…',
  stay: 'Quedarme en esta página',
  open: 'Abrir {app}',
  learn: 'Aprender',
  docs: 'Documentación',
  backToPortal: 'Volver a esta página (elegir app)',
  website: 'mymlflow.com',
  sales: 'Contactar con ventas',
  footer: 'Las dos apps se venden con licencia on-premise.',
  language: 'English',
  apps: {
    office: {
      name: 'mymlflow Oficinas',
      short: 'Oficinas',
      tagline: 'Agentes de IA para cada departamento',
      body: 'Agentes de IA para cada departamento de tu empresa, con aprobaciones, presupuestos y trazabilidad completa.',
    },
    labs: {
      name: 'mymlflow Laboratorio',
      short: 'Laboratorio',
      tagline: 'Aprendizaje automático y datos',
      body: 'Entrena, despliega y vigila modelos de aprendizaje automático y datos.',
    },
  },
};

export const STRINGS: Record<Locale, Dict> = { en, es };
export const t = (l: Locale): Dict => STRINGS[l];
export const fill = (s: string, vars: Record<string, string>) => s.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? '');
