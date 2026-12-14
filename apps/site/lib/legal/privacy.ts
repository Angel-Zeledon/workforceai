import { note, p, sec, table, ul, type LegalDoc } from './types';

export const privacy: LegalDoc = {
  slug: 'privacy',
  title: { en: 'Privacy Policy', es: 'Política de privacidad' },
  description: {
    en: 'How mymlflow handles personal data on this website and in the hosted evaluation versions, your rights and the laws that apply.',
    es: 'Cómo trata mymlflow los datos personales en este sitio y en las versiones alojadas de evaluación, sus derechos y las leyes que aplican.',
  },
  sections: [
    sec('controller', 'Who is responsible', 'Quién es el responsable',
      p(
        '{{legalName}} ({{address}}; {{taxId}}) is the controller of the personal data described in this policy. Privacy contact: {{privacyEmail}}. Data protection officer: {{dpo}}.',
        '{{legalName}} ({{address}}; {{taxId}}) es el responsable de los datos personales descritos en esta política. Contacto de privacidad: {{privacyEmail}}. Delegado de protección de datos: {{dpo}}.',
      ),
      p(
        'Our role depends on the situation:',
        'Nuestro papel depende de la situación:',
      ),
      ul(
        ['**Controller** for the website, the sales contact form, the learning site and the account data of people who sign up to the hosted evaluation.', '**Responsable** del sitio web, el formulario de contacto comercial, el sitio de aprendizaje y los datos de cuenta de quienes se registran en la evaluación alojada.'],
        ['**Processor** (on behalf of the organisation that uses it) for the content that an organisation puts into the hosted evaluation of mymlflow Office or mymlflow Labs. That relationship is described in the [data processing addendum](/legal/dpa/).', '**Encargado** (por cuenta de la organización que la usa) del contenido que una organización pone en la evaluación alojada de mymlflow Oficinas o mymlflow Laboratorio. Esa relación se describe en el [anexo de tratamiento de datos](/legal/dpa/).'],
        ['**Not involved** when a customer installs a product on its own infrastructure under a license: the customer is the controller, operates the software and we do not process its data, except for the limited support case below.', '**Sin participación** cuando un cliente instala un producto en su propia infraestructura con licencia: el cliente es el responsable, opera el software y nosotros no tratamos sus datos, salvo el caso limitado de soporte que se indica abajo.'],
      ),
    ),
    sec('data', 'What we collect and why', 'Qué datos recogemos y para qué',
      p(
        'This table is also our notice at collection. We do not sell personal data, we do not share it for cross-context advertising and we use no advertising or analytics trackers.',
        'Esta tabla es también nuestro aviso en el momento de la recogida. No vendemos datos personales, no los compartimos para publicidad entre contextos y no usamos rastreadores publicitarios ni de analítica.',
      ),
      table(
        [['Context', 'Contexto'], ['Data', 'Datos'], ['Purpose', 'Finalidad'], ['Legal basis (GDPR)', 'Base jurídica (RGPD)'], ['Kept for', 'Plazo de conservación']],
        [
          ['Sales contact form', 'Formulario de contacto comercial'],
          ['Name, company, e-mail, role, team size, country, message, time of consent, a hash of your IP address (not the address)', 'Nombre, empresa, correo, cargo, tamaño del equipo, país, mensaje, momento del consentimiento, un hash de su IP (no la dirección)'],
          ['Answer your enquiry and follow up on a possible license', 'Responder su consulta y dar seguimiento a una posible licencia'],
          ['Consent (art. 6.1.a) and pre-contractual steps at your request (6.1.b)', 'Consentimiento (art. 6.1.a) y medidas precontractuales a petición suya (6.1.b)'],
          ['Up to 24 months after the last contact, unless a contract follows', 'Hasta 24 meses desde el último contacto, salvo que siga un contrato'],
        ],
        [
          ['Hosted evaluation accounts (Office and Labs)', 'Cuentas de la evaluación alojada (Oficinas y Laboratorio)'],
          ['E-mail, display name, salted password hash (Argon2id in Office), second factor if enabled, role and memberships', 'Correo, nombre, hash de contraseña con sal (Argon2id en Oficinas), segundo factor si se activa, rol y pertenencias'],
          ['Create and secure the account, send verification and recovery e-mails', 'Crear y proteger la cuenta, enviar correos de verificación y recuperación'],
          ['Contract / pre-contractual (6.1.b)', 'Contrato / precontractual (6.1.b)'],
          ['While the account exists; Office trial accounts are deleted 7 days after they expire (24 h)', 'Mientras exista la cuenta; las cuentas de prueba de Oficinas se borran 7 días después de caducar (24 h)'],
        ],
        [
          ['Security and audit records', 'Registros de seguridad y auditoría'],
          ['Action, user, timestamp, IP address and browser user agent of requests; technical job and error logs', 'Acción, usuario, fecha y hora, dirección IP y agente de usuario de las solicitudes; registros técnicos de trabajos y errores'],
          ['Keep the service secure, prevent abuse, investigate incidents, keep a verifiable audit trail', 'Mantener seguro el servicio, prevenir abusos, investigar incidentes y mantener un registro de auditoría verificable'],
          ['Legitimate interest (6.1.f) and legal obligations (6.1.c)', 'Interés legítimo (6.1.f) y obligaciones legales (6.1.c)'],
          ['Office agent traces: 30 days by default; audit log as set by the organisation; Labs: while the account exists, minimal audit records may stay longer for security and legal reasons', 'Trazas de agentes de Oficinas: 30 días por defecto; registro de auditoría según fije la organización; Laboratorio: mientras exista la cuenta, algunos registros mínimos de auditoría pueden conservarse más tiempo por seguridad y motivos legales'],
        ],
        [
          ['Content in the hosted evaluation', 'Contenido en la evaluación alojada'],
          ['Office: requests, conversations, files, memory, reports, agent configuration. Labs: datasets, experiments, models, reports, deployments', 'Oficinas: solicitudes, conversaciones, archivos, memoria, informes, configuración de agentes. Laboratorio: conjuntos de datos, experimentos, modelos, informes, despliegues'],
          ['Provide the evaluation the organisation asked for', 'Prestar la evaluación que la organización pidió'],
          ['As processor on the organisation’s instructions (see DPA)', 'Como encargado, según instrucciones de la organización (véase el anexo)'],
          ['Until the organisation or the user deletes it, the account or organisation is deleted, or the evaluation is purged. Backups: up to 14 days', 'Hasta que la organización o el usuario lo borre, se borre la cuenta u organización, o se purgue la evaluación. Copias de seguridad: hasta 14 días'],
        ],
        [
          ['Website and learning site', 'Sitio web y sitio de aprendizaje'],
          ['Technical data in the web server logs of our hosting (IP address, date, page requested, user agent). Learning progress is kept in your browser, or in your learner account if you create one', 'Datos técnicos de los registros del servidor web del hosting (IP, fecha, página pedida, agente de usuario). El progreso de aprendizaje se guarda en su navegador o, si crea una, en su cuenta de aprendiz'],
          ['Serve the pages securely and keep the learning site working', 'Servir las páginas con seguridad y mantener el sitio de aprendizaje'],
          ['Legitimate interest (6.1.f); contract for learner accounts (6.1.b)', 'Interés legítimo (6.1.f); contrato en las cuentas de aprendiz (6.1.b)'],
          ['Server logs: short rotation by the host; learner accounts until deleted', 'Registros del servidor: rotación corta del hosting; cuentas de aprendiz hasta que se borren'],
        ],
        [
          ['Support access (licensed installs)', 'Acceso de soporte (instalaciones con licencia)'],
          ['Only what you choose to send or let us see: for example a redacted support bundle you review and hand over, or a screen-sharing session you open', 'Solo lo que usted decida enviar o dejarnos ver: por ejemplo un paquete de soporte redactado que usted revisa y entrega, o una sesión de pantalla compartida que usted abre'],
          ['Diagnose and solve the incident you reported', 'Diagnosticar y resolver la incidencia que usted comunicó'],
          ['Contract (6.1.b); we act as the customer’s processor', 'Contrato (6.1.b); actuamos como encargado del cliente'],
          ['Deleted when the case is closed, unless the customer asks otherwise', 'Se borra al cerrar el caso, salvo que el cliente pida otra cosa'],
        ],
      ),
      p(
        'We do not knowingly collect special categories of data (art. 9 GDPR). Do not put them into the hosted evaluation, the contact form or support requests.',
        'No recogemos a sabiendas categorías especiales de datos (art. 9 RGPD). No las introduzca en la evaluación alojada, en el formulario de contacto ni en solicitudes de soporte.',
      ),
    ),
    sec('recipients', 'Who receives data', 'Quién recibe los datos',
      p(
        'Only the providers we need to run the service, bound by contract: the virtual private server host of the hosted evaluation and its backups, an SMTP service for e-mails, and, if AI is switched on by the organisation, the model provider it chose. The detailed list, with what each receives and when, is on the [subprocessors page](/docs/office/trust/subprocessors/). Each organisation can also connect services of its own choice (Microsoft 365, Google Workspace, Slack…); those are not our subprocessors.',
        'Solo los proveedores que necesitamos para prestar el servicio, vinculados por contrato: el alojamiento en servidor privado virtual de la evaluación alojada y sus copias de seguridad, un servicio SMTP para los correos y, si la organización activa la IA, el proveedor de modelo que haya elegido. La lista detallada, con lo que recibe cada uno y cuándo, está en la [página de subencargados](/docs/office/trust/subprocessors/). Cada organización puede además conectar servicios de su elección (Microsoft 365, Google Workspace, Slack…); esos no son nuestros subencargados.',
      ),
      p(
        'We may disclose data to public authorities when the law requires it, and in a corporate transaction (merger, acquisition) with notice to you.',
        'Podemos comunicar datos a autoridades públicas cuando la ley lo exija, y en una operación societaria (fusión, adquisición) con aviso a usted.',
      ),
    ),
    sec('ai', 'AI and automated decisions', 'IA y decisiones automatizadas',
      p(
        'When AI is switched on, the text needed for the task goes to the model provider chosen by the organisation. Before text reaches the model, the product masks credentials, card numbers and certain identifiers (such as tax and national ID numbers, IBAN or social security numbers) by default; the organisation can adjust this per department. Providers can be required to apply zero retention, and the organisation can restrict allowed providers and regions or use its own model. We do not train models on your content. See [AI use and transparency](/legal/ai/).',
        'Cuando la IA está activada, el texto necesario para la tarea va al proveedor de modelo elegido por la organización. Antes de que el texto llegue al modelo, el producto enmascara por defecto credenciales, números de tarjeta y ciertos identificadores (como números fiscales y de identidad, IBAN o seguro social); la organización puede ajustarlo por departamento. Se puede exigir retención cero a los proveedores, y la organización puede restringir proveedores y regiones permitidos o usar su propio modelo. No entrenamos modelos con su contenido. Véase [Uso de IA y transparencia](/legal/ai/).',
      ),
      p(
        'We do not take decisions about you based solely on automated processing that produce legal or similarly significant effects (art. 22 GDPR). Actions with external effect in mymlflow Office can require approval by a person.',
        'No tomamos decisiones sobre usted basadas únicamente en tratamiento automatizado que produzcan efectos jurídicos o similarmente significativos (art. 22 RGPD). Las acciones con efecto externo en mymlflow Oficinas pueden exigir la aprobación de una persona.',
      ),
    ),
    sec('transfers', 'International transfers', 'Transferencias internacionales',
      p(
        'We are based in Costa Rica and our providers may process data in other countries. We have not verified the processing country of every model provider, so we do not publish a location column. When personal data of people in the European Economic Area, the United Kingdom or Switzerland is transferred to a country without an adequacy decision, we rely on the **standard contractual clauses** adopted by the European Commission (Decision 2021/914), with the UK International Data Transfer Addendum where UK GDPR applies, and on supplementary measures (encryption in transit and at rest, access control, limiting data to what is needed). Where a provider is certified under the EU–US Data Privacy Framework we may rely on that. Similar contractual safeguards are used for transfers from Latin American countries, as their laws require. You can ask for a copy at {{privacyEmail}}.',
        'Estamos establecidos en Costa Rica y nuestros proveedores pueden tratar datos en otros países. No hemos verificado el país de tratamiento de cada proveedor de modelos, por eso no publicamos una columna de ubicación. Cuando se transfieren datos personales de personas del Espacio Económico Europeo, el Reino Unido o Suiza a un país sin decisión de adecuación, nos apoyamos en las **cláusulas contractuales tipo** adoptadas por la Comisión Europea (Decisión 2021/914), con el Anexo de Transferencia Internacional de Datos del Reino Unido cuando aplique el RGPD del Reino Unido, y en medidas complementarias (cifrado en tránsito y en reposo, control de acceso, limitar los datos a lo necesario). Si un proveedor está certificado en el Marco de Privacidad de Datos UE–EE. UU., podemos apoyarnos en ello. Para las transferencias desde países latinoamericanos usamos garantías contractuales equivalentes, como exigen sus leyes. Puede pedir una copia en {{privacyEmail}}.',
      ),
      p(
        'On a licensed install with no Internet or with a local model, no data leaves the customer’s network.',
        'En una instalación con licencia sin Internet o con un modelo local, ningún dato sale de la red del cliente.',
      ),
    ),
    sec('rights', 'Your rights and how to use them', 'Sus derechos y cómo ejercerlos',
      p(
        'Depending on where you live you have the right to: access your data; rectify it; erase it; restrict or object to processing; receive it in a portable format; withdraw consent at any time (without affecting earlier processing); and not be subject to solely automated decisions. In Latin America these are known as ARCO rights (acceso, rectificación, cancelación u oposición) and the related rights of each law.',
        'Según dónde viva, tiene derecho a: acceder a sus datos; rectificarlos; suprimirlos; limitar u oponerse al tratamiento; recibirlos en un formato portable; retirar el consentimiento en cualquier momento (sin afectar al tratamiento anterior); y no ser objeto de decisiones basadas únicamente en tratamiento automatizado. En Latinoamérica se conocen como derechos ARCO (acceso, rectificación, cancelación y oposición) y los derechos conexos de cada ley.',
      ),
      ul(
        ['**Self-service in Labs:** in your account settings, “export my data” downloads your profile and content metadata, you can edit your name and password, and “delete my account” removes your profile and erases the files you uploaded.', '**Autoservicio en Laboratorio:** en los ajustes de su cuenta, «exportar mis datos» descarga su perfil y los metadatos de su contenido, puede editar su nombre y contraseña, y «borrar mi cuenta» elimina su perfil y borra los archivos que subió.'],
        ['**Organisation data in Office:** an administrator or owner can export all of an organisation’s data as a ZIP and delete the organisation (7-day grace period). The compliance function has a “person’s data” tool to download everything held about one person or erase it, unless a legal hold applies. Account deletion for a single person without an organisation request is handled by e-mail.', '**Datos de la organización en Oficinas:** un administrador o propietario puede exportar todos los datos de la organización en un ZIP y borrar la organización (con 7 días de gracia). La función de cumplimiento dispone de una herramienta de «datos de una persona» para descargar todo lo que se conserva de ella o suprimirlo, salvo que haya una conservación legal. El borrado de la cuenta de una sola persona sin solicitud de la organización se tramita por correo.'],
        ['**Anything else:** write to {{privacyEmail}}. We may ask you to verify your identity. If your data is in an organisation’s workspace, that organisation is the controller and we will route your request to it.', '**Cualquier otra solicitud:** escriba a {{privacyEmail}}. Podemos pedirle que verifique su identidad. Si sus datos están en el espacio de una organización, esa organización es la responsable y le trasladaremos su solicitud.'],
      ),
      p(
        'We answer within one month (GDPR art. 12), extendable by two months for complex or numerous requests, and within the shorter or longer periods set by the local laws below. Requests are free unless manifestly unfounded or excessive.',
        'Respondemos en un mes (RGPD art. 12), ampliable dos meses si son complejas o numerosas, y dentro de los plazos más cortos o más largos que fijen las leyes locales que siguen. Las solicitudes son gratuitas, salvo que sean manifiestamente infundadas o excesivas.',
      ),
    ),
    sec('laws', 'Laws that apply, by region', 'Leyes aplicables, por región',
      p(
        'Costa Rica’s law is our primary framework because we are established there. The other laws apply to the extent that we process the data of people in those territories.',
        'La ley de Costa Rica es nuestro marco principal porque estamos establecidos allí. Las demás leyes aplican en la medida en que tratemos datos de personas de esos territorios.',
      ),
      table(
        [['Territory and law', 'Territorio y ley'], ['What it means here', 'Qué significa aquí']],
        [
          ['**Costa Rica.** Law 8968 on the protection of persons regarding the processing of personal data and its regulation (Executive Decree 37554-JP)', '**Costa Rica.** Ley 8968 de Protección de la Persona frente al tratamiento de sus datos personales y su reglamento (Decreto Ejecutivo 37554-JP)'],
          ['We follow informed consent, purpose, quality and security principles; you can access, rectify, delete your data and revoke consent. Authority: {{supervisoryAuthority}}.', 'Seguimos los principios de consentimiento informado, finalidad, calidad y seguridad; puede acceder, rectificar, suprimir sus datos y revocar el consentimiento. Autoridad: {{supervisoryAuthority}}.'],
        ],
        [
          ['**EU / EEA.** GDPR (Regulation 2016/679), ePrivacy Directive 2002/58/EC as transposed (for example Spain’s LSSI)', '**UE / EEE.** RGPD (Reglamento 2016/679), Directiva ePrivacy 2002/58/CE transpuesta (por ejemplo la LSSI en España)'],
          ['Legal bases and rights above; transfers with standard contractual clauses; you may complain to the authority of your country, for example the AEPD in Spain or the competent authority of your member state.', 'Bases jurídicas y derechos arriba; transferencias con cláusulas contractuales tipo; puede reclamar ante la autoridad de su país, por ejemplo la AEPD en España o la autoridad competente de su Estado miembro.'],
        ],
        [
          ['**United Kingdom.** UK GDPR and Data Protection Act 2018', '**Reino Unido.** RGPD del Reino Unido y Data Protection Act 2018'],
          ['Same rights; transfers with the UK Addendum; authority: Information Commissioner’s Office (ICO).', 'Mismos derechos; transferencias con el Anexo del Reino Unido; autoridad: Information Commissioner’s Office (ICO).'],
        ],
        [
          ['**Mexico.** Federal Law on the Protection of Personal Data Held by Private Parties', '**México.** Ley Federal de Protección de Datos Personales en Posesión de los Particulares'],
          ['This policy is our privacy notice (aviso de privacidad) and states identity, data, purposes and how to exercise ARCO rights (access, rectification, cancellation, opposition) at {{privacyEmail}}. Authority: the one competent under the law (formerly INAI, or the body that replaces it).', 'Esta política es nuestro aviso de privacidad e indica identidad, datos, finalidades y cómo ejercer los derechos ARCO (acceso, rectificación, cancelación, oposición) en {{privacyEmail}}. Autoridad: la competente según la ley (antes el INAI, o el órgano que lo sustituya).'],
        ],
        [
          ['**Colombia.** Law 1581 of 2012, Decree 1377 of 2013 (now in Decree 1074 of 2015)', '**Colombia.** Ley 1581 de 2012, Decreto 1377 de 2013 (hoy en el Decreto 1074 de 2015)'],
          ['This policy is our data processing policy. You may know, update, rectify and delete your data, revoke authorisation and complain to the Superintendencia de Industria y Comercio (SIC).', 'Esta política es nuestra política de tratamiento de datos. Puede conocer, actualizar, rectificar y suprimir sus datos, revocar la autorización y presentar queja ante la Superintendencia de Industria y Comercio (SIC).'],
        ],
        [
          ['**Brazil.** Law 13.709/2018 (LGPD)', '**Brasil.** Ley 13.709/2018 (LGPD)'],
          ['Legal bases under art. 7 match those above; rights under art. 18 (confirmation, access, correction, anonymisation, portability, deletion, information on sharing, revocation) at {{privacyEmail}}. Authority: ANPD. Contact for data subjects (encarregado): {{dpo}}.', 'Las bases del art. 7 coinciden con las de arriba; derechos del art. 18 (confirmación, acceso, corrección, anonimización, portabilidad, eliminación, información sobre comparticiones, revocación) en {{privacyEmail}}. Autoridad: ANPD. Contacto para titulares (encarregado): {{dpo}}.'],
        ],
        [
          ['**Argentina.** Law 25.326', '**Argentina.** Ley 25.326'],
          ['You may access your data free of charge at intervals of at least six months, rectify, update and delete it. The Agencia de Acceso a la Información Pública (AAIP), control body of Law 25.326, handles complaints for non-compliance.', 'Puede acceder a sus datos de forma gratuita a intervalos no inferiores a seis meses, rectificarlos, actualizarlos y suprimirlos. La Agencia de Acceso a la Información Pública (AAIP), órgano de control de la Ley 25.326, atiende las denuncias por incumplimiento.'],
        ],
        [
          ['**Chile.** Law 21.719 on personal data protection (in force from 1 December 2026)', '**Chile.** Ley 21.719 de protección de datos personales (vigente desde el 1 de diciembre de 2026)'],
          ['ARCO rights plus portability and blocking, and the right to object to automated decisions; complaints to the Agencia de Protección de Datos Personales.', 'Derechos ARCO más portabilidad y bloqueo, y derecho a oponerse a decisiones automatizadas; reclamos ante la Agencia de Protección de Datos Personales.'],
        ],
        [
          ['**United States.** California CCPA/CPRA and similar state laws', '**Estados Unidos.** CCPA/CPRA de California y leyes estatales similares'],
          ['See the next section.', 'Véase la sección siguiente.'],
        ],
      ),
    ),
    sec('ccpa', 'California and other US states (CCPA/CPRA)', 'California y otros estados de EE. UU. (CCPA/CPRA)',
      p(
        'In the last 12 months we collected the categories in the table above: identifiers (name, e-mail, IP address), professional information (company, role), internet activity (logs) and the content you provide. We use them for the purposes stated there, and keep them for the periods stated there.',
        'En los últimos 12 meses recogimos las categorías de la tabla anterior: identificadores (nombre, correo, IP), información profesional (empresa, cargo), actividad en Internet (registros) y el contenido que usted aporta. Los usamos para las finalidades que allí se indican y los conservamos durante los plazos indicados.',
      ),
      ul(
        ['**We do not sell or share** personal information (as defined by CCPA/CPRA) and we do not use it for cross-context behavioural advertising, so there is nothing to opt out of. We do not use sensitive personal information for purposes beyond those the law permits, so the right to limit its use has nothing to restrict. We have no knowledge of selling or sharing data of people under 16.', '**No vendemos ni compartimos** información personal (según la definición de CCPA/CPRA) ni la usamos para publicidad conductual entre contextos, así que no hay de qué excluirse. No usamos información personal sensible para fines distintos de los que la ley permite, así que el derecho a limitar su uso no tiene nada que restringir. No tenemos conocimiento de que vendamos ni compartamos datos de menores de 16 años.'],
        ['**Your rights:** know, access, delete, correct, and not be discriminated against for exercising them. Write to {{privacyEmail}}; you may use an authorised agent. We verify identity and respond within 45 days (extendable by another 45).', '**Sus derechos:** conocer, acceder, suprimir, corregir y no ser discriminado por ejercerlos. Escriba a {{privacyEmail}}; puede usar un agente autorizado. Verificamos su identidad y respondemos en 45 días (ampliables otros 45).'],
        ['**As a service provider:** for content in the hosted evaluation we act as the customer’s service provider and process it only to provide the service.', '**Como proveedor de servicios:** respecto del contenido de la evaluación alojada actuamos como proveedor de servicios del cliente y lo tratamos solo para prestar el servicio.'],
      ),
    ),
    sec('retention', 'Retention', 'Conservación',
      p(
        'We keep data only as long as the table above says, or as the law requires. When an account or organisation is deleted, its personal data and files are erased; limited audit records may stay for security and legal purposes. In mymlflow Office, a purged organisation leaves only a tombstone with a hash of its identifier, the reason and the date. Data deleted from the database can remain in backups for up to 14 days.',
        'Conservamos los datos solo el tiempo que indica la tabla anterior o que exija la ley. Cuando se borra una cuenta u organización, se eliminan sus datos personales y archivos; pueden quedar registros de auditoría limitados por motivos de seguridad y legales. En mymlflow Oficinas, una organización purgada deja solo una lápida con un hash de su identificador, el motivo y la fecha. Los datos borrados de la base de datos pueden permanecer en las copias de seguridad hasta 14 días.',
      ),
    ),
    sec('security', 'Security and breaches', 'Seguridad y brechas',
      p(
        'Measures include: passwords hashed with Argon2id (Office); secrets and tokens encrypted with AES-256-GCM under per-organisation keys, with customer-held keys (BYOK) available in Office; isolation between organisations using row-level security in the database; role-based access, single sign-on (SAML/OIDC), SCIM and optional or enforced two-step verification; a tamper-evident, hash-chained audit trail; TLS in transit. Details are in the [trust centre](/docs/office/trust/security-overview/).',
        'Entre las medidas: contraseñas con hash Argon2id (Oficinas); secretos y tokens cifrados con AES-256-GCM bajo llaves por organización, con llave propia del cliente (BYOK) disponible en Oficinas; aislamiento entre organizaciones con seguridad a nivel de fila en la base de datos; acceso por roles, inicio de sesión único (SAML/OIDC), SCIM y verificación en dos pasos opcional u obligatoria; un registro de auditoría con cadena de hashes que revela manipulaciones; TLS en tránsito. El detalle está en el [centro de confianza](/docs/office/trust/security-overview/).',
      ),
      note(
        'We hold no ISO/IEC 27001, SOC 2 or ISO/IEC 42001 certification and no external audit report today; they are in preparation. See [compliance status](/docs/office/trust/compliance-status/). No system is perfectly secure.',
        'Hoy no tenemos certificación ISO/IEC 27001, SOC 2 ni ISO/IEC 42001 ni informe de auditoría externa; están en preparación. Véase el [estado de cumplimiento](/docs/office/trust/compliance-status/). Ningún sistema es perfectamente seguro.',
      ),
      p(
        'If a personal data breach affects you, we will notify without undue delay: the controller organisation when we act as processor (so it can meet the 72-hour notice to the authority under GDPR art. 33 and equivalent duties), and, where required, the competent authority and the affected people, as GDPR arts. 33–34, Costa Rica’s regulation, LGPD art. 48 and other laws require.',
        'Si una brecha de seguridad de datos personales le afecta, la notificaremos sin dilación indebida: a la organización responsable cuando actuemos como encargados (para que cumpla el aviso de 72 horas a la autoridad del art. 33 RGPD y deberes equivalentes) y, cuando se exija, a la autoridad competente y a las personas afectadas, según los arts. 33–34 RGPD, el reglamento de Costa Rica, el art. 48 de la LGPD y otras leyes.',
      ),
    ),
    sec('children', 'Children', 'Menores',
      p(
        'The products are for organisations and working adults. They are not directed to anyone under 18 and we do not knowingly collect their data. Tell us at {{privacyEmail}} if you think a minor has registered and we will delete the data.',
        'Los productos son para organizaciones y adultos que trabajan. No se dirigen a menores de 18 años y no recogemos a sabiendas sus datos. Avísenos en {{privacyEmail}} si cree que un menor se ha registrado y borraremos los datos.',
      ),
    ),
    sec('cookies', 'Cookies', 'Cookies',
      p(
        'We only use strictly necessary cookies and browser storage and no advertising or analytics. Full list in the [cookie policy](/legal/cookies/).',
        'Solo usamos cookies y almacenamiento del navegador estrictamente necesarios y nada de publicidad ni analítica. La lista completa está en la [política de cookies](/legal/cookies/).',
      ),
    ),
    sec('complaints', 'Complaints and supervisory authorities', 'Reclamaciones y autoridades de control',
      p(
        'Contact us first at {{privacyEmail}}; we will try to solve it. Our main supervisory authority is {{supervisoryAuthority}}. You also have the right to complain to the authority of your own country or place of work or residence: for the EU, the AEPD in Spain or the competent authority of your member state; in the UK, the ICO; in Mexico, the authority competent under the law (INAI or its successor); and the SIC (Colombia), ANPD (Brazil), AAIP (Argentina) or the Chilean agency named above.',
        'Escríbanos primero a {{privacyEmail}}; intentaremos resolverlo. Nuestra autoridad de control principal es {{supervisoryAuthority}}. También tiene derecho a reclamar ante la autoridad de su país o de su lugar de trabajo o residencia: en la UE, la AEPD en España o la autoridad competente de su Estado miembro; en el Reino Unido, la ICO; en México, la autoridad competente según la ley (INAI o quien lo sustituya); y la SIC (Colombia), ANPD (Brasil), AAIP (Argentina) o la agencia chilena citada arriba.',
      ),
    ),
    sec('changes', 'Changes', 'Cambios',
      p(
        'We will update this policy when our processing changes, and show the new date at the top. For material changes we will inform registered users.',
        'Actualizaremos esta política cuando cambie nuestro tratamiento y mostraremos la nueva fecha arriba. Si el cambio es sustancial, informaremos a los usuarios registrados.',
      ),
    ),
  ],
};
