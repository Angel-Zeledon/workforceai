import { p, sec, ul, note, type LegalDoc } from './types';

export const terms: LegalDoc = {
  slug: 'terms',
  title: { en: 'Terms of Use', es: 'Términos de uso' },
  description: {
    en: 'Rules for this website and for the hosted evaluation versions of mymlflow Office and mymlflow Labs.',
    es: 'Reglas de este sitio web y de las versiones alojadas de evaluación de mymlflow Oficinas y mymlflow Laboratorio.',
  },
  sections: [
    sec('who', 'Who we are and what these terms cover', 'Quiénes somos y qué cubren estos términos',
      p(
        'These terms are offered by {{legalName}} ({{address}}), the provider of **mymlflow Office** (AI agents for large companies with departments) and **mymlflow Labs** (a machine learning and data platform). They are two independent products under one brand. Full provider details are in the [imprint](/legal/imprint/).',
        'Estos términos los ofrece {{legalName}} ({{address}}), proveedor de **mymlflow Oficinas** (agentes de IA para corporativos con departamentos) y **mymlflow Laboratorio** (plataforma de aprendizaje automático y datos). Son dos productos independientes bajo una misma marca. Los datos completos del proveedor están en el [aviso legal](/legal/imprint/).',
      ),
      p(
        'They govern (a) this website, its documentation and the learning site, and (b) the **hosted versions** of both products, which are offered for **evaluation and demonstration** only: office.mymlflow.com and labs.mymlflow.com.',
        'Rigen (a) este sitio web, su documentación y el sitio de aprendizaje, y (b) las **versiones alojadas** de ambos productos, que se ofrecen solo para **evaluación y demostración**: office.mymlflow.com y labs.mymlflow.com.',
      ),
    ),
    sec('license', 'On-premise license versus hosted evaluation', 'Licencia on-premise frente a evaluación alojada',
      p(
        'Both products are sold with a **license** to install and run them on the customer’s own infrastructure (data centre, private cloud, even without Internet). The license agreement signed with each customer governs that use and prevails over these terms. When you install a product yourself, you operate it and you are the one responsible for the data you process in it: we do not receive or process that data, except when you give us access for support.',
        'Ambos productos se venden con una **licencia** para instalarlos y operarlos en la propia infraestructura del cliente (centro de datos, nube privada, incluso sin Internet). El contrato de licencia firmado con cada cliente rige ese uso y prevalece sobre estos términos. Cuando usted instala un producto, lo opera y es responsable de los datos que trata en él: nosotros no recibimos ni tratamos esos datos, salvo que nos dé acceso para soporte.',
      ),
      p(
        'The hosted versions are not a production service. Use them to evaluate the product with sample or test data.',
        'Las versiones alojadas no son un servicio de producción. Úselas para evaluar el producto con datos de muestra o de prueba.',
      ),
    ),
    sec('business', 'Business use only', 'Solo uso empresarial',
      p(
        'The products are intended for companies and other organisations and for people acting on their behalf. They are not offered to consumers or for purely personal use. If you register on behalf of an organisation, you confirm that you are authorised to do so.',
        'Los productos están pensados para empresas y otras organizaciones y para quienes actúan en su nombre. No se ofrecen a consumidores ni para uso puramente personal. Si se registra en nombre de una organización, confirma que está autorizado para ello.',
      ),
    ),
    sec('accounts', 'Accounts and trial accounts', 'Cuentas y cuentas de prueba',
      p(
        'Provide accurate information, keep your credentials confidential and tell us promptly at {{privacyEmail}} if you suspect unauthorised use. You are responsible for activity under your account and for the API keys you create.',
        'Facilite información veraz, mantenga confidenciales sus credenciales y avísenos sin demora en {{privacyEmail}} si sospecha un uso no autorizado. Usted responde de la actividad de su cuenta y de las claves de API que cree.',
      ),
      p(
        '**mymlflow Office trial accounts** are disposable: they are created with their own organisation and a generated password shown once, they stop working after 24 hours and are deleted automatically 7 days later. Do not put real or confidential data in them.',
        'Las **cuentas de prueba de mymlflow Oficinas** son desechables: se crean con su propia organización y una contraseña generada que se muestra una sola vez, dejan de funcionar a las 24 horas y se borran automáticamente 7 días después. No ponga datos reales ni confidenciales en ellas.',
      ),
      p(
        '**mymlflow Labs** accounts in the hosted evaluation are free, need a verified e-mail and have volume limits. You can delete your account at any time from your account settings.',
        'Las cuentas de **mymlflow Laboratorio** en la evaluación alojada son gratuitas, requieren un correo verificado y tienen límites de volumen. Puede borrar su cuenta en cualquier momento desde los ajustes de su cuenta.',
      ),
    ),
    sec('use', 'Acceptable use', 'Uso aceptable',
      p('You agree not to:', 'Usted se compromete a no:'),
      ul(
        ['break the law or infringe the rights of others;', 'infringir la ley ni los derechos de terceros;'],
        ['upload personal data or confidential information you have no right to process, or malware;', 'subir datos personales o información confidencial que no tenga derecho a tratar, ni malware;'],
        ['probe, overload or try to bypass the security, limits or approval controls of the service;', 'sondear, sobrecargar ni intentar eludir la seguridad, los límites o los controles de aprobación del servicio;'],
        ['resell access, or use the hosted service to build a competing hosted service, without our written permission;', 'revender el acceso ni usar el servicio alojado para construir un servicio alojado competidor sin nuestro permiso escrito;'],
        ['use the AI features for practices prohibited by Regulation (EU) 2024/1689 (AI Act), such as manipulative or exploitative techniques, social scoring, or emotion recognition in the workplace;', 'usar las funciones de IA para prácticas prohibidas por el Reglamento (UE) 2024/1689 (Reglamento de IA), como técnicas manipuladoras o de explotación, puntuación social o reconocimiento de emociones en el lugar de trabajo;'],
        ['use the output as the sole basis for decisions that produce legal or similarly significant effects on a person (for example hiring, credit or dismissal) without meaningful human review.', 'usar el resultado como única base de decisiones con efectos jurídicos o similarmente significativos sobre una persona (por ejemplo contratar, conceder crédito o despedir) sin una revisión humana real.'],
      ),
    ),
    sec('content', 'Your content, outputs and our rights', 'Su contenido, los resultados y nuestros derechos',
      p(
        'You keep all rights to the data, files, datasets, models, agents, reports and other content you put into the hosted versions and to the outputs you generate. You give us only the limited right to store, process and display that content as needed to run the hosted evaluation for you.',
        'Usted conserva todos los derechos sobre los datos, archivos, conjuntos de datos, modelos, agentes, informes y demás contenido que ponga en las versiones alojadas y sobre los resultados que genere. Nos concede solo el derecho limitado de almacenar, tratar y mostrar ese contenido en la medida necesaria para operar la evaluación alojada para usted.',
      ),
      p(
        'mymlflow, its software, documentation, logos and design belong to us or our licensors. Nothing in these terms transfers them to you. Models you export or deploy to your own infrastructure are yours to use under the licences of the open-source components they contain.',
        'mymlflow, su software, documentación, logotipos y diseño son nuestros o de nuestros licenciantes. Nada en estos términos se los transfiere. Los modelos que exporte o despliegue en su propia infraestructura son suyos, bajo las licencias de los componentes de código abierto que contengan.',
      ),
    ),
    sec('ai', 'AI features and third-party models', 'Funciones de IA y modelos de terceros',
      p(
        'Each organisation chooses the AI model it connects: an external provider with its own keys (OpenAI, Anthropic, Azure OpenAI and others), or a local model. We do not train models on your content. What an external provider does with the data it receives is governed by its own terms and by the contract you have with it. The hosted demos run without AI keys by default (simulation); if real AI is switched on, the providers listed on the [subprocessors page](/docs/office/trust/subprocessors/) may receive your content.',
        'Cada organización elige el modelo de IA que conecta: un proveedor externo con sus propias claves (OpenAI, Anthropic, Azure OpenAI y otros) o un modelo local. No entrenamos modelos con su contenido. Lo que un proveedor externo haga con los datos que recibe lo rigen sus propios términos y el contrato que usted tenga con él. Las demos alojadas funcionan por defecto sin claves de IA (simulación); si se activa IA real, los proveedores de la [página de subencargados](/docs/office/trust/subprocessors/) podrían recibir su contenido.',
      ),
      p(
        'AI output can be wrong, incomplete or out of date, and model predictions are statistical estimates. You must review it before relying on it. See [AI use and transparency](/legal/ai/).',
        'La salida de la IA puede ser errónea, incompleta o estar desactualizada, y las predicciones de un modelo son estimaciones estadísticas. Debe revisarla antes de apoyarse en ella. Véase [Uso de IA y transparencia](/legal/ai/).',
      ),
    ),
    sec('connectors', 'Connectors and third-party services', 'Conectores y servicios de terceros',
      p(
        'You can connect services such as SharePoint, OneDrive, Google Drive, Gmail, Slack and Microsoft Teams. The agent acts with the permissions of the person who connected it and can read only what that person can read. Those services are governed by their own terms, which you accept directly with them.',
        'Puede conectar servicios como SharePoint, OneDrive, Google Drive, Gmail, Slack y Microsoft Teams. El agente actúa con los permisos de la persona que lo conectó y solo puede leer lo que esa persona puede leer. Esos servicios se rigen por sus propios términos, que usted acepta directamente con ellos.',
      ),
    ),
    sec('availability', 'Availability and warranty', 'Disponibilidad y garantía',
      p(
        'The hosted evaluation is provided “as is” and “as available”, without a service level. We may perform maintenance, change or withdraw features, or reset or purge evaluation data. The license agreement, not these terms, contains any support and availability commitment for licensed installations.',
        'La evaluación alojada se ofrece «tal cual» y «según disponibilidad», sin nivel de servicio. Podemos hacer mantenimiento, cambiar o retirar funciones, o reiniciar o purgar los datos de evaluación. Los compromisos de soporte y disponibilidad de las instalaciones con licencia están en el contrato de licencia, no en estos términos.',
      ),
    ),
    sec('fees', 'Prices', 'Precios',
      p(
        'The hosted evaluation is free. Licenses are sold under a separate agreement; contact {{contactEmail}}. There are no subscription plans.',
        'La evaluación alojada es gratuita. Las licencias se venden con un contrato aparte; escriba a {{contactEmail}}. No hay planes de suscripción.',
      ),
    ),
    sec('liability', 'Limitation of liability', 'Limitación de responsabilidad',
      p(
        'To the maximum extent permitted by law, we are not liable for indirect, incidental or consequential damages, or for loss of data, profits or business arising from use of the free hosted evaluation or this website. Nothing in these terms limits liability that cannot be limited by law (for example for wilful misconduct or gross negligence) or mandatory rights you have where you live.',
        'En la máxima medida que permita la ley, no respondemos de daños indirectos, incidentales o consecuentes, ni de la pérdida de datos, beneficios o negocio derivados del uso de la evaluación alojada gratuita o de este sitio web. Nada en estos términos limita una responsabilidad que la ley no permita limitar (por ejemplo por dolo o negligencia grave) ni los derechos irrenunciables que usted tenga en su país.',
      ),
    ),
    sec('termination', 'Suspension and termination', 'Suspensión y terminación',
      p(
        'You may stop using the service and delete your account at any time. We may suspend or close accounts that breach these terms or put the service at risk. On deletion, personal data and uploaded files are erased as described in the [privacy policy](/legal/privacy/).',
        'Puede dejar de usar el servicio y borrar su cuenta en cualquier momento. Podemos suspender o cerrar cuentas que incumplan estos términos o pongan en riesgo el servicio. Al borrar la cuenta, los datos personales y los archivos subidos se eliminan como describe la [política de privacidad](/legal/privacy/).',
      ),
    ),
    sec('changes', 'Changes to these terms', 'Cambios en estos términos',
      p(
        'We may update these terms. The “last updated” date shows the current version. If a change is material we will tell registered users, and you may be asked to accept the new version before continuing.',
        'Podemos actualizar estos términos. La fecha de «última actualización» indica la versión vigente. Si un cambio es sustancial se lo comunicaremos a los usuarios registrados y podremos pedirle que acepte la nueva versión para continuar.',
      ),
    ),
    sec('law', 'Governing law and disputes', 'Ley aplicable y resolución de disputas',
      p(
        'These terms are governed by {{governingLaw}}. Before going to court, the parties will try in good faith to settle any dispute by writing to {{legalEmail}}. Failing that, the competent courts are {{courts}}, without prejudice to the mandatory rights that a data subject or consumer may have to go to the courts or the authority of their own country.',
        'Estos términos se rigen por {{governingLaw}}. Antes de acudir a los tribunales, las partes intentarán de buena fe resolver cualquier disputa escribiendo a {{legalEmail}}. De no lograrlo, son competentes {{courts}}, sin perjuicio de los derechos irrenunciables que un interesado o consumidor pueda tener de acudir a los tribunales o a la autoridad de su propio país.',
      ),
    ),
    sec('contact', 'Contact', 'Contacto',
      p('Legal: {{legalEmail}}. Privacy: {{privacyEmail}}. Sales and support: {{contactEmail}}.', 'Legal: {{legalEmail}}. Privacidad: {{privacyEmail}}. Ventas y soporte: {{contactEmail}}.'),
      note(
        'Customers who install a product on their own infrastructure: the data you process there is yours and under your control. See the [data processing addendum](/legal/dpa/) for how that split works.',
        'Clientes que instalan un producto en su propia infraestructura: los datos que trata allí son suyos y están bajo su control. Véase el [anexo de tratamiento de datos](/legal/dpa/) para saber cómo se reparten las responsabilidades.',
      ),
    ),
  ],
};
