/**
 * Copy of the mymlflow home page (/, /es): the brand, its two independent
 * products side by side, and the contact form. English is the source.
 * Office has no published price (contact sales); Labs has the single license.
 */
import { DEFAULT_LOCALE, type Locale } from './i18n';

const en = {
  meta: {
    title: 'mymlflow — AI agents for every department, on-premise; mymlflow Labs for advanced ML',
    description:
      'mymlflow is one brand with two independent products, each with its own accounts and installation, bought separately with an on-premise license: mymlflow Office, AI agents for large companies with departments and subdepartments, and mymlflow Labs, a complete machine learning and data platform. Contact sales.',
    ogDescription:
      'Two independent on-premise products, bought separately with a license: mymlflow Office (AI agents for departments) and mymlflow Labs (ML and data platform).',
  },
  hero: {
    eyebrow: 'mymlflow',
    titleLead: 'AI agents for every department,',
    titleAccent: 'on your own infrastructure.',
    body: 'mymlflow Office is the complete product: one office covers everything a large company needs to give AI to each department and subdepartment. When your data team needs advanced ML, mymlflow Labs is the extension. They are independent apps, each with its own license.',
    contactSales: 'Contact sales',
    enter: 'Sign in',
    enterHint: 'Already have an account? The portal takes you to your app.',
  },
  products: {
    eyebrow: 'The product',
    title: 'Everything a company needs to give AI to its departments.',
    labsLine: 'Does your data team need advanced ML?',
    forWhom: 'Who it is for',
    labsText: 'mymlflow Labs is the extension for teams that need to train, deploy and monitor their own models: everything a data team needs, in an independent app with its own license.',
    docs: 'Documentation',
    office: {
      name: 'mymlflow Office',
      tag: 'AI agents for large companies',
      body: 'AI agents for every department and subdepartment: offices with their own agents, files and memory, approvals by their managers, spending caps and an auditable trace of every step. You connect the model you want, with your own keys or a local one.',
      who: 'Large companies with several departments and subdepartments, hundreds of people and many agents: employees, department leaders, management, IT and compliance.',
      points: [
        'One interface per profile: employee chat, department leader and management',
        'Traceability of everything, approvals and budgets down the department tree',
        'Installed on your infrastructure, even with no internet; a license, not a subscription',
      ],
      cta: 'Explore mymlflow Office',
      demo: 'Try the demo',
      price: 'No published price: contact sales.',
    },
    labs: {
      name: 'mymlflow Labs',
      tag: 'Machine learning and data platform',
      body: 'Experiment tracking, notebooks and code jobs, AutoML, deep learning on GPUs, a feature store, a registry with validation, serving, monitoring, pipelines and GenAI operations. Use the visual app or your own code.',
      who: 'Data scientists, ML engineers, data engineers and data analysts who need one platform from the first experiment to a monitored deployment.',
      points: [
        'Visual app, notebooks and API on the same platform',
        'Registry, approvals, independent validation and signed evidence packs',
        'Platform license of $20,000 USD for your own servers; free hosted evaluation to try it first',
      ],
      cta: 'Explore mymlflow Labs',
      demo: 'Try the free evaluation',
      price: 'Platform license: $20,000 USD.',
    },
  },
  independent: {
    eyebrow: 'How they fit together',
    title: 'Independent apps, each with its own license.',
    items: [
      ['Separate accounts and installation', 'Each product has its own accounts, its own data and its own installation. You can have one without the other.'],
      ['Bought separately', 'Each product is bought with its own license, installed on your own infrastructure. There are no subscription plans.'],
      ['One portal to enter', 'app.mymlflow.com is only a portal: you pick Office or Labs and go to that app. Learning and docs are split the same way.'],
    ] as ReadonlyArray<readonly [string, string]>,
  },
  faq: {
    title: 'Frequently asked questions',
    items: [
      ['Do I need both products?', 'No. mymlflow Office is complete on its own. mymlflow Labs is the extension for data teams that need advanced ML; it is an independent app with its own accounts, installation and license.'],
      ['How much do they cost?', 'mymlflow Labs has a platform license of $20,000 USD. mymlflow Office has no published price: contact sales and we size it to your company. Neither has monthly plans.'],
      ['Where do I sign in?', 'Use “Sign in” to open the portal and pick your app. You can also go straight to office.mymlflow.com or labs.mymlflow.com.'],
      ['Can I try them first?', 'Yes. mymlflow Labs has a free hosted evaluation and mymlflow Office has a demo account that you create in the app. The hosted versions are for getting to know the products; the real ones run on your own servers.'],
      ['Where does my data live?', 'In a licensed installation, on your own infrastructure, and nothing depends on our servers. In the hosted evaluation and demo the data is stored on our servers, so use sample or test data.'],
    ] as ReadonlyArray<readonly [string, string]>,
  },
};

export type BrandCopy = typeof en;

const es: BrandCopy = {
  meta: {
    title: 'mymlflow — Agentes de IA para cada departamento, on-premise; mymlflow Laboratorio para ML avanzado',
    description:
      'mymlflow es una marca con dos productos independientes, cada uno con sus propias cuentas e instalación, que se compran por separado con una licencia on-premise: mymlflow Oficinas, agentes de IA para grandes empresas con departamentos y subdepartamentos, y mymlflow Laboratorio, una plataforma completa de machine learning y datos. Contactar ventas.',
    ogDescription:
      'Dos productos on-premise independientes, que se compran por separado con una licencia: mymlflow Oficinas (agentes de IA para departamentos) y mymlflow Laboratorio (plataforma de ML y datos).',
  },
  hero: {
    eyebrow: 'mymlflow',
    titleLead: 'Agentes de IA para cada departamento,',
    titleAccent: 'en tu propia infraestructura.',
    body: 'mymlflow Oficinas es el producto completo: una oficina cubre todo lo que un corporativo necesita para dar IA a cada departamento y subdepartamento. Cuando tu equipo de datos necesita ML avanzado, mymlflow Laboratorio es la ampliación. Son apps independientes, cada una con su propia licencia.',
    contactSales: 'Contactar ventas',
    enter: 'Entrar',
    enterHint: '¿Ya tienes una cuenta? El portal te lleva a tu app.',
  },
  products: {
    eyebrow: 'El producto',
    title: 'Todo lo que una empresa necesita para dar IA a sus departamentos.',
    labsLine: '¿Tu equipo de datos necesita ML avanzado?',
    forWhom: 'Para quién es',
    labsText: 'mymlflow Laboratorio es la ampliación para los equipos que necesitan entrenar, desplegar y vigilar sus propios modelos: todo lo que necesita un equipo de datos, en una app independiente con su propia licencia.',
    docs: 'Documentación',
    office: {
      name: 'mymlflow Oficinas',
      tag: 'Agentes de IA para grandes empresas',
      body: 'Agentes de IA para cada departamento y subdepartamento: oficinas con sus propios agentes, archivos y memoria, aprobaciones de sus responsables, topes de gasto y un rastro auditable de cada paso. Conectas el modelo que quieras, con tus claves o uno local.',
      who: 'Empresas grandes con varios departamentos y subdepartamentos, cientos de personas y muchos agentes: empleados, líderes de departamento, dirección, TI y cumplimiento.',
      points: [
        'Una interfaz por perfil: chat del empleado, líder de departamento y dirección',
        'Trazabilidad de todo, aprobaciones y presupuestos que bajan por el árbol de departamentos',
        'Se instala en tu infraestructura, incluso sin internet; una licencia, no una suscripción',
      ],
      cta: 'Conocer mymlflow Oficinas',
      demo: 'Probar la demo',
      price: 'Sin precio publicado: contacta a ventas.',
    },
    labs: {
      name: 'mymlflow Laboratorio',
      tag: 'Plataforma de machine learning y datos',
      body: 'Seguimiento de experimentos, notebooks y trabajos de código, AutoML, deep learning en GPU, feature store, registro con validación, servicio, monitorización, pipelines y operaciones de IA generativa. Usa la app visual o tu propio código.',
      who: 'Científicos de datos, ingenieros de ML, ingenieros de datos y analistas de datos que necesitan una sola plataforma desde el primer experimento hasta un despliegue monitorizado.',
      points: [
        'App visual, notebooks y API en la misma plataforma',
        'Registro, aprobaciones, validación independiente y paquetes de evidencia firmados',
        'Licencia de la plataforma de $20,000 USD para tus propios servidores; evaluación alojada gratuita para probarla antes',
      ],
      cta: 'Conocer mymlflow Laboratorio',
      demo: 'Probar la evaluación gratuita',
      price: 'Licencia de la plataforma: $20,000 USD.',
    },
  },
  independent: {
    eyebrow: 'Cómo encajan',
    title: 'Apps independientes, cada una con su licencia.',
    items: [
      ['Cuentas e instalación separadas', 'Cada producto tiene sus propias cuentas, sus propios datos y su propia instalación. Puedes tener uno sin el otro.'],
      ['Se compran por separado', 'Cada producto se compra con su propia licencia y se instala en tu propia infraestructura. No hay planes de suscripción.'],
      ['Un portal para entrar', 'app.mymlflow.com es solo un portal: eliges Oficinas o Laboratorio y vas a esa app. Learning y la documentación están divididos igual.'],
    ],
  },
  faq: {
    title: 'Preguntas frecuentes',
    items: [
      ['¿Necesito los dos productos?', 'No. mymlflow Oficinas es completo por sí solo. mymlflow Laboratorio es la ampliación para los equipos de datos que necesitan ML avanzado; es una app independiente con sus propias cuentas, instalación y licencia.'],
      ['¿Cuánto cuestan?', 'mymlflow Laboratorio tiene una licencia de la plataforma de $20,000 USD. mymlflow Oficinas no tiene precio publicado: contacta a ventas y lo dimensionamos a tu empresa. Ninguno tiene planes mensuales.'],
      ['¿Dónde inicio sesión?', 'Usa «Entrar» para abrir el portal y elegir tu app. También puedes ir directo a office.mymlflow.com o labs.mymlflow.com.'],
      ['¿Puedo probarlos antes?', 'Sí. mymlflow Laboratorio tiene una evaluación alojada gratuita y mymlflow Oficinas tiene una cuenta de demo que creas en la propia app. Las versiones alojadas sirven para conocer los productos; los reales corren en tus propios servidores.'],
      ['¿Dónde viven mis datos?', 'En una instalación con licencia, en tu propia infraestructura, y nada depende de nuestros servidores. En la evaluación alojada y en la demo los datos se guardan en nuestros servidores, así que usa datos de ejemplo o de prueba.'],
    ],
  },
};

const COPY: Record<Locale, BrandCopy> = { en, es };

export function brandCopy(locale: Locale): BrandCopy {
  return COPY[locale] ?? COPY[DEFAULT_LOCALE];
}
