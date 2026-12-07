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

VERSION = "2026-12-06"
ANSWERS = ("yes", "no", "unsure")
CATEGORIES = ("prohibited", "high", "limited", "minimal")

EUR_LEX_AI_ACT = "https://eur-lex.europa.eu/eli/reg/2024/1689/oj"
EUR_LEX_GDPR = "https://eur-lex.europa.eu/eli/reg/2016/679/oj"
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
            "If you only use a system built by someone else, you still have duties as a deployer: use it as instructed, assign human oversight, and inform the people affected (Articles 26 and 86).",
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
            "Si solo usas un sistema creado por otra empresa, tienes obligaciones como responsable del despliegue: usarlo según las instrucciones, asignar supervisión humana e informar a las personas afectadas (artículos 26 y 86).",
        ],
    },
    "limited": {
        "en": [
            "Tell people when they are interacting with an AI system, unless it is obvious (Article 50).",
            "Mark synthetic images, audio, video or text as artificially generated, in a machine-readable way where required (Article 50).",
            "Tell people when an emotion recognition or biometric categorisation system is used on them (Article 50).",
            "AI literacy: make sure the people who operate the system know enough to do it responsibly (Article 4).",
        ],
        "es": [
            "Informa a las personas cuando interactúan con un sistema de IA, salvo que sea evidente (artículo 50).",
            "Marca las imágenes, el audio, el vídeo o el texto sintéticos como generados artificialmente, en formato legible por máquina cuando se exija (artículo 50).",
            "Informa a las personas cuando se les aplica un sistema de reconocimiento de emociones o de categorización biométrica (artículo 50).",
            "Alfabetización en IA: asegúrate de que quienes operan el sistema saben lo suficiente para hacerlo con responsabilidad (artículo 4).",
        ],
    },
    "minimal": {
        "en": [
            "The AI Act sets no specific obligations for this category.",
            "AI literacy still applies to the people who operate the system (Article 4).",
            "You can follow voluntary codes of conduct (Article 95). Other laws, such as data protection, still apply.",
        ],
        "es": [
            "El Reglamento de IA no fija obligaciones específicas para esta categoría.",
            "La alfabetización en IA sigue aplicándose a las personas que operan el sistema (artículo 4).",
            "Puedes seguir códigos de conducta voluntarios (artículo 95). Otras normas, como la protección de datos, siguen aplicándose.",
        ],
    },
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

DISCLAIMER = {
    "en": "Self-assessment and documentation support. It is not legal advice, a conformity assessment or a certification. Review it with a qualified professional.",
    "es": "Autoevaluación y apoyo a la documentación. No es asesoramiento jurídico, ni una evaluación de conformidad, ni una certificación. Revísala con un profesional cualificado.",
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
    ]


def definition(lang: str) -> dict[str, Any]:
    """The questionnaire in ``lang`` for the UI."""
    return {
        "version": VERSION,
        "answers": list(ANSWERS),
        "disclaimer": DISCLAIMER[lang],
        "links": links(),
        "scope_note": _NOTES["scope"][lang],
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


def describe(category: str, lang: str, *, unsure: bool = False, decision: bool = False) -> dict[str, Any]:
    """Name, obligations and notes of ``category`` in ``lang``."""
    notes = [_NOTES["scope"][lang]]
    if unsure:
        notes.append(_NOTES["unsure"][lang])
    if category == "high":
        notes.append(_NOTES["high_exemption"][lang])
    if decision:
        notes.append(_NOTES["gdpr_decision"][lang])
    return {
        "category": category,
        "name": category_name(category, lang),
        "obligations": list(_OBLIGATIONS[category][lang]),
        "notes": notes,
        "disclaimer": DISCLAIMER[lang],
        "links": links(),
    }
