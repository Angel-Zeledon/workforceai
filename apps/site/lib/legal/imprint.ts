import { p, sec, table, type LegalDoc } from './types';

export const imprint: LegalDoc = {
  slug: 'imprint',
  title: { en: 'Legal notice and provider identification', es: 'Aviso legal e identificación del prestador' },
  description: {
    en: 'Who provides mymlflow, how to reach us and the general conditions of use of the websites.',
    es: 'Quién presta mymlflow, cómo contactarnos y las condiciones generales de uso de los sitios web.',
  },
  sections: [
    sec('provider', 'Provider identification', 'Identificación del prestador',
      p(
        'In line with the information duties for information-society services (for example art. 10 of Spain’s LSSI and equivalent rules in other countries):',
        'Conforme a los deberes de información de los servicios de la sociedad de la información (por ejemplo el art. 10 de la LSSI en España y normas equivalentes de otros países):',
      ),
      table(
        [['Item', 'Dato'], ['Value', 'Valor']],
        [['Name', 'Denominación'], ['{{legalName}}', '{{legalName}}']],
        [['Trade name and brand', 'Nombre comercial y marca'], ['{{tradeName}} (products: mymlflow Office, mymlflow Labs)', '{{tradeName}} (productos: mymlflow Oficinas, mymlflow Laboratorio)']],
        [['Tax / company ID', 'Identificación fiscal y societaria'], ['{{taxId}}', '{{taxId}}']],
        [['Address', 'Domicilio'], ['{{address}}', '{{address}}']],
        [['Country', 'País'], ['{{country}}', '{{country}}']],
        [['Commercial registry', 'Registro mercantil'], ['{{registry}}', '{{registry}}']],
        [['General and sales contact', 'Contacto general y ventas'], ['{{contactEmail}}', '{{contactEmail}}']],
        [['Legal contact', 'Contacto legal'], ['{{legalEmail}}', '{{legalEmail}}']],
        [['Privacy contact', 'Contacto de privacidad'], ['{{privacyEmail}}', '{{privacyEmail}}']],
        [['Data protection officer', 'Delegado de protección de datos'], ['{{dpo}}', '{{dpo}}']],
        [['Main supervisory authority', 'Autoridad de control principal'], ['{{supervisoryAuthority}}', '{{supervisoryAuthority}}']],
      ),
      p(
        'Activity: development and licensing of software (on-premise) and offering of free hosted evaluation versions. We sell to businesses and organisations, not to consumers.',
        'Actividad: desarrollo y licenciamiento de software (on-premise) y oferta de versiones alojadas de evaluación gratuitas. Vendemos a empresas y organizaciones, no a consumidores.',
      ),
    ),
    sec('sites', 'Websites covered', 'Sitios cubiertos',
      p(
        'mymlflow.com (this site and the documentation), learning.mymlflow.com, app.mymlflow.com (portal), labs.mymlflow.com (hosted evaluation of mymlflow Labs) and office.mymlflow.com (hosted evaluation of mymlflow Office).',
        'mymlflow.com (este sitio y la documentación), learning.mymlflow.com, app.mymlflow.com (portal), labs.mymlflow.com (evaluación alojada de mymlflow Laboratorio) y office.mymlflow.com (evaluación alojada de mymlflow Oficinas).',
      ),
    ),
    sec('use', 'Conditions of use', 'Condiciones de uso',
      p(
        'Using the websites means accepting the [terms of use](/legal/terms/). The content is provided for information; we try to keep it accurate and will not describe features the product does not have, but it may contain errors and can change without notice.',
        'Usar los sitios web supone aceptar los [términos de uso](/legal/terms/). El contenido se ofrece a título informativo; procuramos que sea exacto y no describir funciones que el producto no tiene, pero puede contener errores y cambiar sin aviso.',
      ),
    ),
    sec('ip', 'Intellectual property', 'Propiedad intelectual',
      p(
        'The software, texts, documentation, logos, design and the “mymlflow” brand are ours or our licensors’ and are protected by intellectual-property law. Open-source components remain under their own licences. Copying beyond what the law allows, or using the brand to suggest endorsement, needs our written permission.',
        'El software, los textos, la documentación, los logotipos, el diseño y la marca «mymlflow» son nuestros o de nuestros licenciantes y están protegidos por la ley de propiedad intelectual. Los componentes de código abierto siguen bajo sus propias licencias. Copiar más allá de lo que permite la ley o usar la marca para sugerir un respaldo requiere nuestro permiso escrito.',
      ),
    ),
    sec('links', 'Links and third-party content', 'Enlaces y contenido de terceros',
      p(
        'We are not responsible for third-party sites we link to. If you notice unlawful content or an infringement, write to {{legalEmail}} with the address of the page and the reason, and we will review it promptly.',
        'No respondemos de los sitios de terceros a los que enlazamos. Si detecta contenido ilícito o una infracción, escriba a {{legalEmail}} con la dirección de la página y el motivo, y lo revisaremos con prontitud.',
      ),
    ),
    sec('privacy', 'Data protection and cookies', 'Protección de datos y cookies',
      p(
        'See the [privacy policy](/legal/privacy/) and the [cookie policy](/legal/cookies/). To report a security vulnerability, see [vulnerability disclosure](/docs/office/trust/vulnerability-disclosure/).',
        'Véase la [política de privacidad](/legal/privacy/) y la [política de cookies](/legal/cookies/). Para comunicar una vulnerabilidad de seguridad, véase la [divulgación de vulnerabilidades](/docs/office/trust/vulnerability-disclosure/).',
      ),
    ),
    sec('law', 'Applicable law and jurisdiction', 'Ley aplicable y jurisdicción',
      p(
        '{{governingLaw}} applies, and the courts are {{courts}}, without prejudice to the mandatory rights of users and data subjects in their own country.',
        'Se aplican {{governingLaw}} y son competentes {{courts}}, sin perjuicio de los derechos irrenunciables de usuarios e interesados en su propio país.',
      ),
    ),
  ],
};
