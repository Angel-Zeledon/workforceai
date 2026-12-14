"""AI risk self-assessment aligned with the EU AI Act categories.

Regulation (EU) 2024/1689: Article 5 (prohibited practices), Article 6 and
Annex III (high-risk areas), Article 50 (transparency). The questions are our
plain-words summary of those lists; they are a guide for the customer's own
reflection, not a legal classification. The category is a pure function of the
answers (see :func:`classify`): prohibited, then high, then limited, then
minimal. ``unsure`` counts as ``yes`` (the careful reading) and is reported.
"""

from __future__ import annotations

from typing import Any

VERSION = "2026-12-07"
ROLES = ("provider", "deployer")
ANSWERS = ("yes", "no", "unsure")
CATEGORIES = ("prohibited", "high", "limited", "minimal")

EUR_LEX_AI_ACT = "https://eur-lex.europa.eu/eli/reg/2024/1689/oj"
EUR_LEX_GDPR = "https://eur-lex.europa.eu/eli/reg/2016/679/oj"
EUR_LEX_OMNIBUS = "https://eur-lex.europa.eu/eli/reg/2026/1744/oj"
COMMISSION_AI_ACT = "https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai"

# (id, stage, {lang: text}); every question is answered yes / no / unsure.
_Q: list[tuple[str, str, dict[str, str]]] = [
    ("p_social_scoring", "prohibited", {
        "en": "Does it score or classify people by their social behaviour or personal traits, with consequences in unrelated settings?",
        "es": "¿Puntúa o clasifica a personas por su comportamiento social o rasgos personales, con consecuencias en contextos no relacionados?"}),
    ("p_manipulation", "prohibited", {
        "en": "Does it use subliminal or deliberately manipulative techniques to change people's behaviour in ways that can harm them?",
        "es": "¿Usa técnicas subliminales o deliberadamente manipuladoras para cambiar el comportamiento de las personas de forma que pueda dañarlas?"}),
    ("p_vulnerable", "prohibited", {
        "en": "Does it exploit the vulnerabilities of people because of their age, disability or social or economic situation?",
        "es": "¿Aprovecha las vulnerabilidades de las personas por su edad, discapacidad o situación social o económica?"}),
    ("p_crime_profiling", "prohibited", {
        "en": "Does it predict that a person will commit a crime based only on profiling or personality traits?",
        "es": "¿Predice que una persona cometerá un delito basándose solo en su perfil o rasgos de personalidad?"}),
    ("p_face_scraping", "prohibited", {
        "en": "Does it build face databases by scraping images from the internet or CCTV without targeting?",
        "es": "¿Crea bases de datos de rostros extrayendo imágenes de internet o de cámaras de vigilancia sin un objetivo concreto?"}),
    ("p_emotion_work_school", "prohibited", {
        "en": "Does it infer emotions of people at work or in education?",
        "es": "¿Infiere emociones de personas en el trabajo o en la educación?"}),
    ("p_biometric_sensitive", "prohibited", {
        "en": "Does it infer sensitive traits (race, political opinions, religion, sexual orientation) from biometric data?",
        "es": "¿Infiere rasgos sensibles (raza, opiniones políticas, religión, orientación sexual) a partir de datos biométricos?"}),
    ("p_realtime_biometric", "prohibited", {
        "en": "Is it real-time remote biometric identification in public spaces for law enforcement?",
        "es": "¿Es identificación biométrica remota en tiempo real en espacios públicos para fines policiales?"}),
    ("h_biometrics", "high", {
        "en": "Annex III, biometrics: does it identify people from biometric data, categorise them by sensitive traits or recognise emotions?",
        "es": "Anexo III, biometría: ¿identifica personas por datos biométricos, las categoriza por rasgos sensibles o reconoce emociones?"}),
    ("h_infrastructure", "high", {
        "en": "Annex III, critical infrastructure: is it a safety component in the supply of water, gas, heating, electricity, or in road traffic or digital infrastructure?",
        "es": "Anexo III, infraestructuras críticas: ¿es un componente de seguridad en el suministro de agua, gas, calefacción, electricidad, o en el tráfico o la infraestructura digital?"}),
    ("h_education", "high", {
        "en": "Annex III, education: does it decide admission, assign people to schools, grade or evaluate learning, or monitor students during exams?",
        "es": "Anexo III, educación: ¿decide admisiones, asigna personas a centros, califica o evalúa el aprendizaje, o vigila a estudiantes en exámenes?"}),
    ("h_employment", "high", {
        "en": "Annex III, employment: does it recruit or select people, filter applications, decide promotion or dismissal, assign tasks or monitor workers?",
        "es": "Anexo III, empleo: ¿recluta o selecciona personas, filtra candidaturas, decide ascensos o despidos, asigna tareas o vigila a trabajadores?"}),
    ("h_services", "high", {
        "en": "Annex III, essential services: does it decide on public benefits, credit scoring of individuals, life or health insurance pricing, or emergency call triage?",
        "es": "Anexo III, servicios esenciales: ¿decide prestaciones públicas, calcula la solvencia de personas, fija precios de seguros de vida o salud, o clasifica llamadas de emergencia?"}),
    ("h_law_enforcement", "high", {
        "en": "Annex III, law enforcement: does it assess the risk of a person becoming a victim or offender, evaluate evidence or profile people in investigations?",
        "es": "Anexo III, policía: ¿evalúa el riesgo de que una persona sea víctima o delincuente, valora pruebas o elabora perfiles en investigaciones?"}),
    ("h_migration", "high", {
        "en": "Annex III, migration and border control: does it assess visa, asylum or residence applications, or risks of people crossing borders?",
        "es": "Anexo III, migración y fronteras: ¿evalúa solicitudes de visado, asilo o residencia, o riesgos de personas que cruzan fronteras?"}),
    ("h_justice", "high", {
        "en": "Annex III, justice and democratic processes: does it help a court or authority research facts and apply the law, or does it influence elections?",
        "es": "Anexo III, justicia y procesos democráticos: ¿ayuda a un tribunal o autoridad a investigar hechos y aplicar la ley, o influye en elecciones?"}),
    ("l_interacts", "limited", {
        "en": "Does it talk directly with people (for example a chatbot), who could think they are talking to a human?",
        "es": "¿Habla directamente con personas (por ejemplo un chatbot) que podrían creer que hablan con un humano?"}),
    ("l_synthetic", "limited", {
        "en": "Does it generate or edit images, audio, video or text that could pass as real (including deepfakes)?",
        "es": "¿Genera o edita imágenes, audio, vídeo o texto que podrían pasar por reales (incluidos deepfakes)?"}),
    ("l_emotion_biometric", "limited", {
        "en": "Does it recognise emotions or categorise people by biometric data (outside the prohibited cases above)?",
        "es": "¿Reconoce emociones o categoriza personas por datos biométricos (fuera de los casos prohibidos de arriba)?"}),
]

STAGES = ("prohibited", "high", "limited")
_STAGE_TITLE = {
    "prohibited": {
        "en": "Step 1. Prohibited practices (Article 5)",
        "es": "Paso 1. Prácticas prohibidas (artículo 5)",
    },
    "high": {
        "en": "Step 2. High-risk areas (Article 6 and Annex III)",
        "es": "Paso 2. Áreas de alto riesgo (artículo 6 y anexo III)",
    },
    "limited": {
        "en": "Step 3. Transparency duties (Article 50)",
        "es": "Paso 3. Obligaciones de transparencia (artículo 50)",
    },
}
QUESTION_IDS = tuple(q[0] for q in _Q)

_OBLIGATIONS: dict[str, dict[str, list[str]]] = {
    "prohibited": {
        "en": [
            "These practices are banned in the EU: the system must not be placed on the market or used (Article 5).",
            "Stop and take legal advice before going further. Penalties for prohibited practices are the highest in the Regulation (Article 99).",
        ],
        "es": [
            "Estas prácticas están prohibidas en la UE: el sistema no puede comercializarse ni usarse (artículo 5).",
            "Detente y busca asesoramiento jurídico antes de seguir. Las sanciones por prácticas prohibidas son las más altas del Reglamento (artículo 99).",
        ],
    },
    "high": {
        "en": [
            "A risk management system that runs through the life of the system (Article 9).",
            "Data governance: training, validation and test data that are relevant, representative and checked for bias (Article 10).",
            "Technical documentation before the system is placed on the market (Article 11, Annex IV). The model card of this pack is a starting point, not the full file.",
            "Automatic record keeping (logs) of the system's operation (Article 12). Deployers keep the logs they control for at least six months (Article 26).",
            "Clear instructions for use for the people who deploy it (Article 13).",
            "Human oversight designed in, with people able to understand, override and stop it (Article 14).",
            "Appropriate accuracy, robustness and cybersecurity (Article 15).",
            "A quality management system (Article 17), a conformity assessment and, when required, registration in the EU database (Articles 43 and 49).",
            "Monitoring after the system is on the market, and reporting of serious incidents (Articles 72 and 73).",
            "As a deployer (you use the system under your own authority): use it as instructed, assign human oversight, keep the logs you control and inform the people affected (Articles 26 and 86).",
        ],
        "es": [
            "Un sistema de gestión de riesgos durante toda la vida del sistema (artículo 9).",
            "Gobernanza de datos: datos de entrenamiento, validación y prueba pertinentes, representativos y revisados en busca de sesgos (artículo 10).",
            "Documentación técnica antes de comercializar el sistema (artículo 11, anexo IV). La ficha del modelo de este paquete es un punto de partida, no el expediente completo.",
            "Registro automático (logs) del funcionamiento del sistema (artículo 12). Quien lo despliega conserva los logs que controla al menos seis meses (artículo 26).",
            "Instrucciones de uso claras para quienes lo despliegan (artículo 13).",
            "Supervisión humana diseñada desde el origen, con personas que puedan entenderlo, anularlo y pararlo (artículo 14).",
            "Precisión, robustez y ciberseguridad adecuadas (artículo 15).",
            "Un sistema de gestión de calidad (artículo 17), una evaluación de conformidad y, cuando proceda, registro en la base de datos de la UE (artículos 43 y 49).",
            "Vigilancia tras la comercialización y notificación de incidentes graves (artículos 72 y 73).",
            "Como responsable del despliegue (usas el sistema bajo tu autoridad): úsalo según las instrucciones, asigna supervisión humana, conserva los logs que controlas e informa a las personas afectadas (artículos 26 y 86).",
        ],
    },
    "limited": {
        "en": [
            "Tell people when they are interacting with an AI system, unless it is obvious (Article 50).",
            "Mark synthetic images, audio, video or text as artificially generated, in a machine-readable way where required (Article 50).",
            "Tell people when an emotion recognition or biometric categorisation system is used on them (Article 50).",
            "AI literacy: take measures to support the AI literacy of your staff and of others who operate the system for you (Article 4). No specific level is guaranteed or required.",
        ],
        "es": [
            "Informa a las personas cuando interactúan con un sistema de IA, salvo que sea evidente (artículo 50).",
            "Marca las imágenes, el audio, el vídeo o el texto sintéticos como generados artificialmente, en formato legible por máquina cuando se exija (artículo 50).",
            "Informa a las personas cuando se les aplica un sistema de reconocimiento de emociones o de categorización biométrica (artículo 50).",
            "Alfabetización en IA: toma medidas para apoyar la alfabetización en IA de tu personal y de quienes operan el sistema por ti (artículo 4). No se exige ni se garantiza un nivel concreto.",
        ],
    },
    "minimal": {
        "en": [
            "The AI Act sets no specific obligations for this category.",
            "Taking measures to support AI literacy of your staff still applies (Article 4).",
            "You can follow voluntary codes of conduct (Article 95). Other laws, such as data protection, still apply.",
        ],
        "es": [
            "El Reglamento de IA no fija obligaciones específicas para esta categoría.",
            "Sigue aplicándose tomar medidas para apoyar la alfabetización en IA de tu personal (artículo 4).",
            "Puedes seguir códigos de conducta voluntarios (artículo 95). Otras normas, como la protección de datos, siguen aplicándose.",
        ],
    },
}

# Per obligation, in the order of ``_OBLIGATIONS``: (applies from, roles it falls on).
# Dates: Regulation (EU) 2024/1689 as amended by Regulation (EU) 2026/1744 (OJ 24 Jul 2026):
# Article 4 and Article 5 from 2 Feb 2025; Article 50 from 2 Aug 2026 (marking of synthetic
# content: 2 Dec 2026 for systems already on the market); Annex III high risk from 2 Dec 2027
# (systems that are products under Annex I: 2 Aug 2028).
_BOTH = ("provider", "deployer")
_P, _D = ("provider",), ("deployer",)
_META: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "prohibited": [("2025-02-02", _BOTH), ("2025-02-02", _BOTH)],
    "high": [
        ("2027-12-02", _P), ("2027-12-02", _P), ("2027-12-02", _P), ("2027-12-02", _BOTH),
        ("2027-12-02", _P), ("2027-12-02", _BOTH), ("2027-12-02", _P), ("2027-12-02", _P),
        ("2027-12-02", _BOTH), ("2027-12-02", _D),
    ],
    "limited": [
        ("2026-08-02", _P), ("2026-12-02", _P), ("2026-08-02", _D), ("2025-02-02", _BOTH),
    ],
    "minimal": [("2025-02-02", _BOTH), ("2025-02-02", _BOTH), ("2025-02-02", _BOTH)],
}

_ROLE_QUESTION = {
    "en": "Who created the model you put into use? If you trained it in mymlflow and use it under your own name, you are the provider (and usually also the deployer). If you only use a system another company built, you are the deployer.",
    "es": "¿Quién creó el modelo que pones en uso? Si lo entrenaste en mymlflow y lo usas con tu nombre, eres el proveedor (y normalmente también el responsable del despliegue). Si solo usas un sistema que creó otra empresa, eres el responsable del despliegue.",
}
_ROLE_NAME = {
    "provider": {"en": "Provider (you built or trained it)", "es": "Proveedor (lo creaste o entrenaste tú)"},
    "deployer": {"en": "Deployer (you use a system built by someone else)", "es": "Responsable del despliegue (usas un sistema creado por otra empresa)"},
}

GDPR_BLOCK = {
    "en": [
        "Most stores that use churn, RFM, lifetime value or uplift scores are not covered by the AI Act's high-risk rules, but personal-data law (GDPR) does apply today.",
        "Have a legal basis for scoring people and say in your privacy notice that you profile them.",
        "Article 21(2)-(3): a person can object at any time to direct marketing, including profiling related to it, and the objection is absolute. After it, do not use their data for that purpose. Add them to the opt-out list of this workspace: exports, scheduled lists, spreadsheet functions and CRM pushes leave them out.",
        "A data protection impact assessment (Article 35) may be needed when the profiling is systematic and large scale.",
        "Brazil: LGPD Article 20 gives people the right to ask for a review of automated decisions that define their consumer profile.",
    ],
    "es": [
        "La mayoría de tiendas que usan puntuaciones de abandono, RFM, valor del cliente o uplift no caen en las reglas de alto riesgo del Reglamento de IA, pero la normativa de datos personales (RGPD) sí se aplica hoy.",
        "Ten una base jurídica para puntuar a las personas e indica en tu aviso de privacidad que las perfilas.",
        "Artículo 21(2)-(3): una persona puede oponerse en cualquier momento al marketing directo, incluido el perfilado relacionado, y la oposición es absoluta. Después no uses sus datos para ese fin. Añádela a la lista de oposición de este espacio de trabajo: las exportaciones, listas programadas, funciones de hoja de cálculo y envíos a CRM la dejan fuera.",
        "Puede hacer falta una evaluación de impacto en protección de datos (artículo 35) si el perfilado es sistemático y a gran escala.",
        "Brasil: el artículo 20 de la LGPD da derecho a pedir la revisión de decisiones automatizadas que definen el perfil de consumo.",
    ],
}
LATAM_NOTE = {
    "en": "Not covered by this pack: the data protection laws of Latin America (Mexico LFPDPPP, Brazil LGPD, Colombia Law 1581, Chile Law 21.719) and any other non-EU law. Check them with a local professional.",
    "es": "No cubre este paquete: las leyes de protección de datos de Latinoamérica (México LFPDPPP, Brasil LGPD, Colombia Ley 1581, Chile Ley 21.719) ni ninguna otra norma fuera de la UE. Consúltalas con un profesional local.",
}

_NOTES: dict[str, dict[str, str]] = {
    "unsure": {
        "en": "Some answers were 'not sure'. They were treated as 'yes', the careful reading. Review them with someone who knows the use case.",
        "es": "Algunas respuestas fueron 'no estoy seguro'. Se han tratado como 'sí', la lectura prudente. Revísalas con alguien que conozca el caso de uso.",
    },
    "high_exemption": {
        "en": "Article 6(3) lets some Annex III systems out of the high-risk class (for example narrow procedural tasks). This tool does not apply that exemption for you: ask a lawyer before relying on it.",
        "es": "El artículo 6(3) permite que algunos sistemas del anexo III queden fuera de la categoría de alto riesgo (por ejemplo tareas procedimentales limitadas). Esta herramienta no aplica esa excepción por ti: consulta a un abogado antes de apoyarte en ella.",
    },
    "gdpr_decision": {
        "en": "This deployment returns a yes/no decision. If it is made without human involvement and affects people legally or significantly, GDPR Article 22 may apply.",
        "es": "Este despliegue devuelve una decisión sí/no. Si se toma sin intervención humana y afecta a las personas de forma legal o significativa, puede aplicar el artículo 22 del RGPD.",
    },
    "scope": {
        "en": "The AI Act applies to systems placed on the market or used in the EU, or whose output is used in the EU. If none of that is true for you, it may not apply.",
        "es": "El Reglamento de IA se aplica a sistemas comercializados o usados en la UE, o cuyo resultado se usa en la UE. Si nada de eso es cierto en tu caso, puede que no se aplique.",
    },
}

_DATES_NOTE = {
    "en": "Dates: stand-alone Annex III high-risk systems from 2 December 2027; high-risk systems that are products under Annex I from 2 August 2028 (Regulation (EU) 2026/1744). Check the current text before you plan spending.",
    "es": "Fechas: sistemas de alto riesgo independientes del anexo III desde el 2 de diciembre de 2027; sistemas de alto riesgo que son productos del anexo I desde el 2 de agosto de 2028 (Reglamento (UE) 2026/1744). Comprueba el texto vigente antes de planificar gasto.",
}

DISCLAIMER = {
    "en": "Self-assessment and documentation support. It is not legal advice, a conformity assessment or a certification, and using it does not make you compliant. Review it with a qualified professional.",
    "es": "Autoevaluación y apoyo a la documentación. No es asesoramiento jurídico, ni una evaluación de conformidad, ni una certificación, y usarla no te hace cumplir la norma. Revísala con un profesional cualificado.",
}

_CATEGORY_NAME = {
    "prohibited": {"en": "Prohibited practice", "es": "Práctica prohibida"},
    "high": {"en": "High risk", "es": "Alto riesgo"},
    "limited": {"en": "Limited risk (transparency)", "es": "Riesgo limitado (transparencia)"},
    "minimal": {"en": "Minimal risk", "es": "Riesgo mínimo"},
}


def category_name(category: str | None, lang: str) -> str:
    return _CATEGORY_NAME.get(category or "", {}).get(lang, "") if category else ""


def links() -> list[dict[str, str]]:
    return [
        {"id": "ai_act", "url": EUR_LEX_AI_ACT},
        {"id": "gdpr", "url": EUR_LEX_GDPR},
        {"id": "commission", "url": COMMISSION_AI_ACT},
        {"id": "omnibus", "url": EUR_LEX_OMNIBUS},
    ]


def definition(lang: str) -> dict[str, Any]:
    """The questionnaire in ``lang`` for the UI."""
    return {
        "version": VERSION,
        "answers": list(ANSWERS),
        "disclaimer": DISCLAIMER[lang],
        "links": links(),
        "scope_note": _NOTES["scope"][lang],
        "roles": [{"id": r, "name": _ROLE_NAME[r][lang]} for r in ROLES],
        "role_question": _ROLE_QUESTION[lang],
        "gdpr_block": GDPR_BLOCK[lang],
        "latam_note": LATAM_NOTE[lang],
        "stages": [
            {
                "id": stage,
                "title": _STAGE_TITLE[stage][lang],
                "questions": [{"id": qid, "text": txt[lang]} for qid, st, txt in _Q if st == stage],
            }
            for stage in STAGES
        ],
    }


def validate_answers(answers: Any) -> tuple[dict[str, str], str | None]:
    """``(clean answers, error)``: ``error`` is a code when the body is not acceptable."""
    if not isinstance(answers, dict):
        return {}, "compliance_bad_answer"
    clean: dict[str, str] = {}
    for key, value in answers.items():
        if key not in QUESTION_IDS:
            return {}, "compliance_unknown_question"
        if value not in ANSWERS:
            return {}, "compliance_bad_answer"
        clean[str(key)] = str(value)
    return clean, None


def classify(answers: dict[str, str]) -> dict[str, Any]:
    """Category and triggers from ``answers`` (unanswered questions count as ``no``)."""
    stage_of = {qid: st for qid, st, _t in _Q}
    triggers: dict[str, list[str]] = {s: [] for s in STAGES}
    for qid, value in answers.items():
        if value in ("yes", "unsure"):
            triggers[stage_of[qid]].append(qid)
    category, deciding = "minimal", []
    for stage in STAGES:  # prohibited, then high, then limited
        if triggers[stage]:
            category, deciding = stage, triggers[stage]
            break
    return {
        "category": category,
        "triggers": sorted(deciding),
        "unsure": sorted(q for q, v in answers.items() if v == "unsure"),
        "answered": len(answers),
        "total": len(QUESTION_IDS),
    }


def describe(
    category: str,
    lang: str,
    *,
    unsure: bool = False,
    decision: bool = False,
    role: str | None = None,
) -> dict[str, Any]:
    """Name, obligations and notes of ``category`` in ``lang``.

    With a ``role`` (``provider`` or ``deployer``) only the obligations that fall on it are
    listed; without one every obligation is listed and a note asks for the role. Each item
    in ``items`` carries ``since`` (the date it applies from) and ``roles``.
    """
    notes = [_NOTES["scope"][lang]]
    if unsure:
        notes.append(_NOTES["unsure"][lang])
    if category == "high":
        notes.append(_NOTES["high_exemption"][lang])
    if decision:
        notes.append(_NOTES["gdpr_decision"][lang])
    items = [
        {"text": text, "since": since, "roles": list(roles)}
        for text, (since, roles) in zip(_OBLIGATIONS[category][lang], _META[category], strict=True)
        if role not in ROLES or role in roles
    ]
    if role not in ROLES:
        notes.append(_ROLE_QUESTION[lang])
    if category == "high":
        notes.append(_DATES_NOTE[lang])
    notes.append(LATAM_NOTE[lang])
    return {
        "category": category,
        "name": category_name(category, lang),
        "role": role if role in ROLES else None,
        "obligations": [i["text"] for i in items],
        "items": items,
        "gdpr_block": GDPR_BLOCK[lang],
        "notes": notes,
        "disclaimer": DISCLAIMER[lang],
        "links": links(),
    }
