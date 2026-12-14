import { note, p, sec, table, ul, type LegalDoc } from './types';

export const ai: LegalDoc = {
  slug: 'ai',
  title: { en: 'AI use and transparency', es: 'Uso de IA y transparencia' },
  description: {
    en: 'How the AI in mymlflow works, what is disclosed, human oversight, prohibited uses and who is responsible (EU AI Act and GDPR art. 22).',
    es: 'Cómo funciona la IA de mymlflow, qué se informa, la supervisión humana, los usos prohibidos y quién es responsable (Reglamento de IA de la UE y art. 22 RGPD).',
  },
  sections: [
    sec('what', 'What AI there is', 'Qué IA hay',
      ul(
        ['**mymlflow Office:** AI agents (chat, tasks, documents, workflows) that each department’s people use. The employee chat has one entry point that routes each request to the right agent and says which agent answered.', '**mymlflow Oficinas:** agentes de IA (chat, tareas, documentos, flujos) que usan las personas de cada departamento. El chat del empleado tiene una sola entrada que dirige cada petición al agente adecuado e indica cuál respondió.'],
        ['**mymlflow Labs:** a machine learning platform to train, evaluate and deploy models, with an optional AI assistant that a workspace can connect to a language model.', '**mymlflow Laboratorio:** una plataforma de aprendizaje automático para entrenar, evaluar y desplegar modelos, con un asistente de IA opcional que un espacio de trabajo puede conectar a un modelo de lenguaje.'],
      ),
      p(
        'We do not build our own large language model. Each organisation connects the model it wants: an external provider with its own keys (OpenAI, Anthropic, Azure OpenAI and others) or a local model (vLLM, Ollama…). Without a connected model, the hosted demos run in simulation.',
        'No construimos nuestro propio modelo de lenguaje. Cada organización conecta el que quiera: un proveedor externo con sus propias claves (OpenAI, Anthropic, Azure OpenAI y otros) o un modelo local (vLLM, Ollama…). Sin un modelo conectado, las demos alojadas funcionan en simulación.',
      ),
    ),
    sec('roles', 'Roles under the AI Act', 'Roles según el Reglamento de IA',
      p(
        'Regulation (EU) 2024/1689 (AI Act) distinguishes providers from deployers. {{legalName}} provides the software (an AI system when a model is connected). The model is a third party’s general-purpose model, chosen and contracted by the organisation. The organisation that uses the product at work is the **deployer** and decides for what, with whom and under which rules it is used. We review our obligations as the regulation becomes applicable and will update this page.',
        'El Reglamento (UE) 2024/1689 (Reglamento de IA) distingue entre proveedores y responsables del despliegue. {{legalName}} proporciona el software (un sistema de IA cuando hay un modelo conectado). El modelo es de propósito general de un tercero, elegido y contratado por la organización. La organización que usa el producto en el trabajo es el **responsable del despliegue** y decide para qué, con quién y con qué reglas se usa. Revisamos nuestras obligaciones a medida que el reglamento resulta aplicable y actualizaremos esta página.',
      ),
    ),
    sec('transparency', 'Transparency: you know you are dealing with AI', 'Transparencia: usted sabe que trata con IA',
      ul(
        ['Chat, agents and the assistant are presented as AI agents, never as a person; the employee chat names the agent that answered.', 'El chat, los agentes y el asistente se presentan como agentes de IA, nunca como una persona; el chat del empleado nombra al agente que respondió.'],
        ['Content created by agents (documents, reports, messages drafted) is produced by AI. Whoever publishes or sends it is responsible for telling its recipients when the law requires it, for example text published to inform the public on matters of public interest, or deep fakes (AI Act art. 50). The product does not add a machine-readable mark to generated text by itself; that depends on the model provider and on the organisation’s own policy.', 'El contenido creado por agentes (documentos, informes, mensajes redactados) lo produce la IA. Quien lo publique o envíe es responsable de informar a sus destinatarios cuando la ley lo exija, por ejemplo textos publicados para informar al público sobre asuntos de interés público, o ultrafalsificaciones (Reglamento de IA art. 50). El producto no añade por sí solo una marca legible por máquina al texto generado; eso depende del proveedor del modelo y de la política de la propia organización.'],
        ['When an agent acts in an outside service (Slack, Teams, Gmail, SharePoint, Google Drive), it does so with the permissions of the person who connected it, and the action is recorded in the audit trail.', 'Cuando un agente actúa en un servicio externo (Slack, Teams, Gmail, SharePoint, Google Drive), lo hace con los permisos de la persona que lo conectó y la acción queda en el registro de auditoría.'],
      ),
    ),
    sec('oversight', 'Human oversight and control', 'Supervisión humana y control',
      ul(
        ['**Approvals:** the organisation sets which actions need a person’s approval before they happen, with risk levels; approvals can be given in the app or from Teams.', '**Aprobaciones:** la organización fija qué acciones necesitan la aprobación de una persona antes de ejecutarse, con niveles de riesgo; las aprobaciones se pueden dar en la app o desde Teams.'],
        ['**Budgets and limits:** each cap can warn, require approval of the excess (default) or stop.', '**Presupuestos y límites:** cada tope puede avisar, exigir la aprobación del excedente (por defecto) o detener.'],
        ['**Rules by department:** rules, limits and budgets go down the department tree and the strictest wins.', '**Reglas por departamento:** las reglas, límites y presupuestos bajan por el árbol de departamentos y gana la más estricta.'],
        ['**Traceability:** a hash-chained audit trail and agent traces let the organisation reconstruct what happened. Traces keep prompts for 30 days by default and the organisation can turn that off.', '**Trazabilidad:** un registro de auditoría con cadena de hashes y las trazas de los agentes permiten a la organización reconstruir lo ocurrido. Las trazas conservan los prompts 30 días por defecto y la organización puede desactivarlo.'],
      ),
    ),
    sec('prohibited', 'Prohibited and restricted uses', 'Usos prohibidos y restringidos',
      p(
        'You must not use mymlflow for AI practices prohibited by art. 5 of the AI Act (these have applied since 2 February 2025), including:',
        'No debe usar mymlflow para prácticas de IA prohibidas por el art. 5 del Reglamento de IA (aplican desde el 2 de febrero de 2025), entre ellas:',
      ),
      ul(
        ['subliminal, manipulative or deceptive techniques that distort behaviour and cause harm;', 'técnicas subliminales, manipuladoras o engañosas que distorsionen el comportamiento y causen daño;'],
        ['exploiting vulnerabilities due to age, disability or social or economic situation;', 'explotar vulnerabilidades por edad, discapacidad o situación social o económica;'],
        ['social scoring of people, or predicting criminal offences from profiling alone;', 'puntuación social de personas, o predecir delitos solo por elaboración de perfiles;'],
        ['untargeted scraping of facial images, and biometric categorisation of people to infer sensitive traits;', 'extracción no dirigida de imágenes faciales y categorización biométrica de personas para inferir rasgos sensibles;'],
        ['inferring emotions of people in the workplace or in education, except for medical or safety reasons;', 'inferir emociones de personas en el lugar de trabajo o en la educación, salvo por motivos médicos o de seguridad;'],
        ['real-time remote biometric identification in public spaces for law enforcement.', 'identificación biométrica remota en tiempo real en espacios públicos con fines policiales.'],
      ),
      p(
        '**High-risk uses.** Using the product to support decisions in areas such as hiring and workforce management, access to credit or essential services, education or law enforcement can make the use a high-risk AI system under Annex III of the AI Act. The deployer is then responsible for the obligations that apply to it (human oversight by trained people, monitoring, keeping logs, informing workers and the people affected, and impact assessment where required). Tell us before you do this so we can help with documentation. We do not design, test or promise the product for those purposes.',
        '**Usos de alto riesgo.** Usar el producto para apoyar decisiones en ámbitos como contratación y gestión de personal, acceso a crédito o servicios esenciales, educación o aplicación de la ley puede convertir ese uso en un sistema de IA de alto riesgo según el Anexo III del Reglamento de IA. El responsable del despliegue es entonces responsable de las obligaciones que le corresponden (supervisión humana por personas formadas, vigilancia, conservar registros, informar a trabajadores y personas afectadas, y evaluación de impacto cuando se exija). Avísenos antes de hacerlo para ayudarle con la documentación. No diseñamos, probamos ni prometemos el producto para esos fines.',
      ),
    ),
    sec('art22', 'Automated decisions (GDPR art. 22)', 'Decisiones automatizadas (art. 22 RGPD)',
      p(
        'mymlflow does not itself take decisions about people. If an organisation configures agents or models to take or prepare decisions that produce legal or similarly significant effects on a person, it must keep a human in the decision with real power to change it, inform the person, and let them express their view and contest the decision (art. 22 GDPR; equivalent rights in LGPD art. 20, the Costa Rican, Colombian and Chilean laws). Use approvals to enforce that.',
        'mymlflow no toma por sí mismo decisiones sobre personas. Si una organización configura agentes o modelos para tomar o preparar decisiones con efectos jurídicos o similarmente significativos sobre una persona, debe mantener a una persona en la decisión con poder real para cambiarla, informar a la persona y permitirle expresar su punto de vista e impugnar la decisión (art. 22 RGPD; derechos equivalentes en el art. 20 de la LGPD y en las leyes de Costa Rica, Colombia y Chile). Use las aprobaciones para hacerlo cumplir.',
      ),
    ),
    sec('data', 'Data and AI models', 'Datos y modelos de IA',
      table(
        [['Topic', 'Tema'], ['What happens', 'Qué ocurre']],
        [['Training', 'Entrenamiento'], ['We do not train models on your content. External providers: governed by their terms and your contract; OpenAI requests are sent with `store: false` by default; for other providers retention depends on your contract.', 'No entrenamos modelos con su contenido. Proveedores externos: según sus términos y su contrato; las solicitudes a OpenAI se envían con `store: false` por defecto; en otros proveedores la retención depende de su contrato.']],
        [['Masking', 'Enmascaramiento'], ['Credentials, card numbers and selected identifiers (tax and national IDs, IBAN, social security) are replaced by markers before reaching the model, per department mode. It does not recognise free-text names, addresses or health descriptions.', 'Credenciales, números de tarjeta e identificadores seleccionados (fiscales y de identidad, IBAN, seguro social) se sustituyen por marcadores antes de llegar al modelo, según el modo del departamento. No reconoce nombres, domicilios ni descripciones de salud en texto libre.']],
        [['Zero retention, region, own key', 'Retención cero, región, llave propia'], ['The organisation can require zero retention per provider (attested in the audit trail), set allowed regions, use its own encryption key and use a local model so data never leaves its network.', 'La organización puede exigir retención cero por proveedor (atestada en la auditoría), fijar regiones permitidas, usar su propia llave de cifrado y un modelo local para que los datos no salgan de su red.']],
      ),
    ),
    sec('limits', 'Accuracy and limits', 'Exactitud y límites',
      p(
        'Language models can produce wrong, invented or biased content. Check results that matter. Labs predictions are statistical estimates; the platform offers fairness and drift tools, but the organisation decides whether a model is suitable for its use.',
        'Los modelos de lenguaje pueden producir contenido erróneo, inventado o sesgado. Compruebe los resultados importantes. Las predicciones de Laboratorio son estimaciones estadísticas; la plataforma ofrece herramientas de equidad y deriva, pero la organización decide si un modelo es adecuado para su uso.',
      ),
    ),
    sec('literacy', 'AI literacy', 'Alfabetización en IA',
      p(
        'Organisations that deploy AI must make sure their staff have a sufficient level of AI literacy (AI Act art. 4). Our [learning site](https://learning.mymlflow.com) has lessons by role that explain how to use the products at work.',
        'Las organizaciones que despliegan IA deben procurar que su personal tenga un nivel suficiente de alfabetización en IA (Reglamento de IA art. 4). Nuestro [sitio de aprendizaje](https://learning.mymlflow.com) tiene lecciones por perfil que explican cómo usar los productos en el trabajo.',
      ),
    ),
    sec('status', 'Status of our AI governance', 'Estado de nuestro gobierno de IA',
      note(
        'We hold no ISO/IEC 42001 certification; our AI governance policies are drafts and the certification is in preparation. We do not claim conformity assessment or CE marking for any product.',
        'No tenemos certificación ISO/IEC 42001; nuestras políticas de gobierno de IA son borradores y la certificación está en preparación. No declaramos evaluación de conformidad ni marcado CE para ningún producto.',
      ),
    ),
    sec('contact', 'Questions and incidents', 'Preguntas e incidentes',
      p(
        'To report a harmful or unexpected AI behaviour, or ask for documentation: {{legalEmail}}. Privacy questions: {{privacyEmail}}. See also [privacy](/legal/privacy/) and [terms](/legal/terms/).',
        'Para comunicar un comportamiento dañino o inesperado de la IA, o pedir documentación: {{legalEmail}}. Preguntas de privacidad: {{privacyEmail}}. Véanse también la [privacidad](/legal/privacy/) y los [términos](/legal/terms/).',
      ),
    ),
  ],
};
