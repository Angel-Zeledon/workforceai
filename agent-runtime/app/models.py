"""Modelos pydantic del contrato Go -> agent-runtime (docs/SPEC.md)."""
from __future__ import annotations

from typing import Any, Literal, Union

from pydantic.json_schema import SkipJsonSchema
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

Risk = Literal["low", "medium", "high"]
MetricValue = Union[str, int, float]


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore")


class HouseRules(_Base):
    """"Como trabajamos": the company's instructions and the ones of the office the agent works for (the backend sends
    only those two layers, never another office's). Trusted text written by the company, never above the platform rules."""
    company: str = ""
    office: str = ""
    office_name: str = ""
    # Personal data (app/pii.py): mask (default) | strict | allow. The server decides per department; "" = the default.
    pii_mode: str = ""
    pii_note: bool = False  # set by the runtime itself when this request had something masked (never by the backend)
    # The department's words and its model files (backend internal/glossary, internal/doctemplate): trusted text already
    # rendered by the server for THIS office. The glossary says what terms mean and which words not to use; the templates
    # are the files fs.fill_template fills instead of a generic document.
    glossary: str = ""
    templates: str = ""


Locale = Literal["es", "en", "pt"]


def normalize_locale(value: Any) -> str:
    """Map "en", "en-US", "EN_us" -> "en"; "pt", "pt-BR", "pt_BR" -> "pt"; anything else (or empty) -> "es"."""
    v = str(value or "").strip().lower().replace("_", "-")
    if v == "pt" or v.startswith("pt-"):
        return "pt"
    return "en" if v == "en" or v.startswith("en-") else "es"


Tone = Literal["neutral", "mx", "co", "ar", "cl", "es"]
TONES: tuple[str, ...] = ("neutral", "mx", "co", "ar", "cl", "es")


def normalize_tone(value: Any) -> str:
    """Regional tone code; anything unknown or empty -> "neutral" (backwards compatible)."""
    v = str(value or "").strip().lower()
    return v if v in TONES else "neutral"


Creativity = Literal["low", "medium", "high"]
CREATIVITY_LEVELS: tuple[str, ...] = ("low", "medium", "high")


def normalize_creativity(value: Any) -> str:
    """low|medium|high; anything else (or empty) -> "" = not set (the runtime keeps its current default)."""
    v = str(value or "").strip().lower()
    return v if v in CREATIVITY_LEVELS else ""


MAX_SKILLS = 12


def clean_skills(value: Any) -> list[str]:
    """Routing-hint tags: short lowercase strings, no blanks or duplicates. They never grant anything."""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        text = str(item or "").strip().lower()[:32]
        if text and text not in out and len(out) < MAX_SKILLS:
            out.append(text)
    return out


def _merge_skills(self):
    """Skills are routing hints only: they extend the keywords the router/planner score with."""
    if getattr(self, "skills", None):
        self.keywords = list(dict.fromkeys([*self.keywords, *self.skills]))
    return self


MAX_CITATIONS = 30
MAX_CITATION_VALUE = 40
MAX_CITATION_LABEL = 120
MAX_CITATION_REF = 300


def _one_line(v: Any, n: int) -> str:
    return " ".join(str(v if v is not None else "").split())[:n]


class Citation(_Base):
    """B6 evidence chain: one figure of the output and the reference of where it came from.

    Only value/label/ref travel: the backend checks the ref against what the task really saw and sets the
    status and the source itself (whatever else a model writes here is ignored)."""
    value: str
    label: str = ""
    ref: str

    @field_validator("value", mode="before")
    @classmethod
    def _value(cls, v: Any) -> str:
        return _one_line(v, MAX_CITATION_VALUE)

    @field_validator("label", mode="before")
    @classmethod
    def _label(cls, v: Any) -> str:
        return _one_line(v, MAX_CITATION_LABEL)

    @field_validator("ref", mode="before")
    @classmethod
    def _ref(cls, v: Any) -> str:
        return _one_line(v, MAX_CITATION_REF)


def clean_citations(value: Any) -> list[dict[str, Any]]:
    """Keeps the well-formed citations (a figure and a ref), at most MAX_CITATIONS. A malformed item is
    dropped instead of failing the whole output: citations are optional evidence, never a reason to lose work."""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, Citation):
            item = item.model_dump()
        if not isinstance(item, dict):
            continue
        val, ref = _one_line(item.get("value"), MAX_CITATION_VALUE), _one_line(item.get("ref"), MAX_CITATION_REF)
        if not val or not ref or not any(ch.isdigit() for ch in val):
            continue
        out.append({"value": val, "label": item.get("label") or "", "ref": ref})
        if len(out) >= MAX_CITATIONS:
            break
    return out


MAX_METHOD_STEPS = 12
MAX_METHOD_TEXT = 240


def clean_method(value: Any) -> list[str]:
    """The steps of a spreadsheet analysis in plain words (competitive review 2026-12, item 13). Keeps the steps that
    say something; a malformed step is dropped, never a reason to lose the work."""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("text")
        if not isinstance(item, str):
            continue
        text = _one_line(item, MAX_METHOD_TEXT)
        if text:
            out.append(text)
        if len(out) >= MAX_METHOD_STEPS:
            break
    return out


class StructuredOutput(_Base):
    summary: str
    findings: list[str] = Field(default_factory=list)
    metrics: dict[str, MetricValue] = Field(default_factory=dict)
    hypotheses: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)
    suggested_tasks: list[str] = Field(default_factory=list)
    # M1: short lessons/facts worth remembering for later work (the backend stores a few; never secrets).
    memory_notes: list[str] = Field(default_factory=list)
    # B6: where the key figures came from ({value, label, ref}); optional, verified by the backend.
    citations: list[Citation] = Field(default_factory=list)
    # Visible method: the steps of a spreadsheet analysis in plain words (declared by the agent, shown as such).
    # Hidden from the JSON schema on purpose (it costs prompt tokens on every call): METHOD_RULE names it when it applies.
    method: SkipJsonSchema[list[str]] = Field(default_factory=list)

    @field_validator("citations", mode="before")
    @classmethod
    def _citations(cls, v: Any) -> list[dict[str, Any]]:
        return clean_citations(v)

    @field_validator("method", mode="before")
    @classmethod
    def _method(cls, v: Any) -> list[str]:
        return clean_method(v)


class Usage(_Base):
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: float
    duration_ms: int
    # Optional (backwards compatible): which provider actually answered and which ones failed first.
    provider: str | None = None
    failed_providers: list[str] | None = None
    # Prompt-cache hits, INCLUDED in input_tokens (additive; None = unknown/none). Same JSON name the backend reads.
    cached_tokens: int | None = None
    # AI gateway (additive): the model tier that answered (small | large; absent = the normal model), prompt tokens
    # written to the provider's cache (INCLUDED in input_tokens, billed at a premium) and whether the semantic cache
    # answered ("hit": nothing was sent to any provider) or looked and found nothing ("miss").
    tier: str | None = None
    cache_write_tokens: int | None = None
    semantic_cache: str | None = None
    # Whether the model that answered runs inside the company's network (additive; None = unknown).
    local: bool | None = None
    # Vision (additive): images sent with the call and their approximate tokens (included in input_tokens).
    image_count: int | None = None
    image_tokens: int | None = None


class ProviderCredential(_Base):
    """An organization's own key for ONE provider (bring-your-own-model). Sent by the backend over the
    internal, RUNTIME_TOKEN-authenticated hop only. The key is a SecretStr (never in repr/dumps/logs)
    and is never echoed: validation errors are stripped of their input (see main.py)."""

    provider: str
    api_key: SecretStr = Field(repr=False)
    model: str = ""  # bare model name ("gpt-4.1"); empty = the provider's default
    base_url: str | None = None  # openai / kimi / gemini / custom
    org_id: str = ""  # OpenAI organization id (optional)
    project_id: str = ""  # OpenAI project id (optional)


class _ProviderPolicyMixin(_Base):
    """Optional data/routing policy, added to every request. Absent = no request-level restriction.

    allowed_providers: provider ids this request's data may be sent to (e.g. ["anthropic"] to exclude
        DeepSeek). The runtime applies it BEFORE sending; an empty list means "none" and fails with
        the stable error code no_allowed_provider (HTTP 422). Known ids: deepseek, anthropic, openai, kimi, gemini, custom.
        The operator ceiling ALLOWED_PROVIDERS (env) is intersected with it, never widened.
    preferred_providers: try these first (in order); the other allowed providers remain as fallbacks.
    role_providers: per agent role, the provider order to try first (organization policy; the
        operator's MODEL_PROVIDER_ORDER_<ROLE> env still wins). Allowed providers still apply.
    role_models: per agent role, the model to use, as "provider/model" (e.g.
        "anthropic/claude-opus-5-5"). Only replaces that provider's model; it never adds a provider.
    provider_credentials: the organization's own provider keys (bring-your-own-model). They override the
        operator's environment configuration for the same provider.
    byo_only: when true, ONLY provider_credentials may answer (no fallback to the platform's keys: the
        organization chose its own model, so its data and its cost never go elsewhere silently).
    """

    allowed_providers: list[str] | None = None
    preferred_providers: list[str] | None = None
    role_providers: dict[str, list[str]] | None = None
    role_models: dict[str, str] | None = None
    provider_credentials: list[ProviderCredential] | None = Field(default=None, repr=False)
    byo_only: bool = False
    # Zero retention and residency (providers.py): decided by the server for the request's department/organization.
    zero_retention_required: bool = False
    zdr_attested: list[str] | None = None
    data_regions: list[str] | None = None
    provider_regions: dict[str, str] | None = None
    # Which models the department may use: [{"mode": "local"} | {"mode": "list", "models": ["openai/*"]}], all must hold
    # (app/model_access.py). Untyped on purpose: a malformed value denies every model there, it is not a 422 here.
    model_access: Any = None
    # Personal data (app/pii.py): mask | strict | allow, decided by the server for the request's department.
    # house_rules.pii_mode (the effective office of the agent) wins over it; "" = the default (mask).
    pii_mode: str = ""
    # The department's data-protection rules (internal/dlp, strictest per detector already compiled by the server):
    # {"detectors": {"email": "mask"|"block"}, "keywords": [...], "keyword_action": "mask"|"block"}. They also apply to
    # what goes to the model, not only to connector calls (app/pii.py DlpPolicy). Absent = none.
    dlp_rules: dict[str, Any] | None = None
    # Model tiers (app/providers.py): which model answers each kind of call, set per organization by the server.
    model_tiers: dict[str, dict[str, str]] | None = None
    # Gateway options decided by the server per organization: prompt cache and the semantic cache (off by default).
    gateway: dict[str, Any] | None = None
    # Scope of this caller for the semantic cache: org + department + agent + permission scope. Without it, no cache.
    cache_scope: str = ""
    # Cost guard (additive): the most this ONE call may cost (USD). The runtime estimates the call before sending
    # it (prompt tokens + max_tokens at the shared price table) and refuses it (HTTP 402, code
    # call_budget_exceeded) when the estimate is above. 0 / absent = no cap sent.
    max_cost_usd: float = Field(default=0.0, ge=0.0)


# ---- /v1/plan -------------------------------------------------------------
class PlanAgent(_Base):
    id: str
    role: str
    title: str = ""
    responsibilities: Union[str, list[str]] = ""
    # role template profile (sent by the backend): the planner gives a task to the owner of its area
    topic: str = ""
    keywords: list[str] = Field(default_factory=list)
    area: str = ""
    skills: list[str] = Field(default_factory=list)  # V2: org-configured tags, routing hints only

    _norm_skills = field_validator("skills", mode="before")(clean_skills)
    _merge = model_validator(mode="after")(_merge_skills)


class PlanRequest(_ProviderPolicyMixin):
    request_text: str
    agents: list[PlanAgent] = Field(default_factory=list)
    budget_usd: float = 0.0
    locale: Locale = "es"
    tone: Tone = "neutral"
    # F1 (additive): the company goal the request contributes to, chosen by the backend. UNTRUSTED data written by
    # people of the organization (same shape as RunTaskRequest.recalled).
    recalled: list[RecalledMemory] | None = None

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)


class PlanTask(_Base):
    key: str
    title: str
    description: str
    agent_id: str
    depends_on: list[str] = Field(default_factory=list)
    # Optional, human-readable: why this agent got this task (shown in the chat). Omitted when unknown.
    reason: str | None = None
    # B5 (additive): this task takes a high-impact decision; the backend has the team debate it before the plan
    # runs (advisory; the decision still goes through approvals). At most one task per plan.
    decision: bool | None = None


class PlanResponse(_Base):
    objectives: list[str]
    tasks: list[PlanTask]
    clarifying_questions: list[str] = Field(default_factory=list)
    provider: str | None = None  # optional: provider/model that answered (live mode only)
    model: str | None = None
    usage: Usage | None = None  # optional (additive): tokens/cost of the planning call, for spend accounting


# ---- /v1/plan-phases and /v1/plan-phase (hierarchical planning of large projects) ----
Complexity = Literal["S", "M", "L", "XL"]


def normalize_complexity(value: Any) -> str:
    """S|M|L|XL; anything else (LLM noise, empty) -> "M"."""
    v = str(value or "").strip().upper()
    return v if v in ("S", "M", "L", "XL") else "M"


class PhaseSpec(_Base):
    key: str
    title: str
    goal: str = ""
    size: str = "M"  # rough size S|M|L|XL: drives how many tasks the phase is expanded into
    depends_on: list[str] = Field(default_factory=list)  # keys of earlier phases

    _norm_size = field_validator("size", mode="before")(normalize_complexity)


class PlanPhasesRequest(_ProviderPolicyMixin):
    request_text: str
    agents: list[PlanAgent] = Field(default_factory=list)
    budget_usd: float = 0.0
    locale: Locale = "es"
    tone: Tone = "neutral"
    max_phases: int = Field(default=8, ge=1, le=20)

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)


class PlanPhasesResponse(_Base):
    objectives: list[str] = Field(default_factory=list)
    phases: list[PhaseSpec]
    clarifying_questions: list[str] = Field(default_factory=list)
    usage: Usage | None = None
    provider: str | None = None
    model: str | None = None


class PhaseBrief(_Base):
    key: str
    title: str


class PlanPhaseRequest(_ProviderPolicyMixin):
    request_text: str
    phase: PhaseSpec
    other_phases: list[PhaseBrief] = Field(default_factory=list)  # the rest of the roadmap, for context only
    agents: list[PlanAgent] = Field(default_factory=list)
    target_tasks: int = Field(default=12, ge=1, le=200)  # a goal, the planner may deviate a little
    max_tasks: int = Field(default=40, ge=1, le=200)  # hard cap: the runtime drops the extra tasks
    budget_usd: float = 0.0
    locale: Locale = "es"
    tone: Tone = "neutral"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)


MAX_ACCEPTANCE = 8
MAX_ACCEPTANCE_LEN = 240


def clean_acceptance(value: Any, limit: int = MAX_ACCEPTANCE) -> list[str]:
    """Acceptance criteria: short strings, trimmed, no blanks or duplicates, at most `limit`."""
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()[:MAX_ACCEPTANCE_LEN]
        if text and text.lower() not in seen and len(out) < limit:
            seen.add(text.lower())
            out.append(text)
    return out


class PhaseTask(_Base):
    key: str  # unique inside the phase; dependencies refer to keys of the same phase
    title: str
    description: str = ""
    agent_id: str
    depends_on: list[str] = Field(default_factory=list)
    complexity: str = "M"
    reason: str | None = None
    # Q1 (additive): short, checkable criteria the output will be reviewed against.
    acceptance: list[str] = Field(default_factory=list)

    _norm_cx = field_validator("complexity", mode="before")(normalize_complexity)
    _norm_acc = field_validator("acceptance", mode="before")(lambda v: clean_acceptance(v, 5))


class PlanPhaseResponse(_Base):
    tasks: list[PhaseTask]
    usage: Usage | None = None
    provider: str | None = None
    model: str | None = None


# ---- /v1/run-task ---------------------------------------------------------
class TaskInfo(_Base):
    id: str
    title: str
    description: str = ""
    agent_id: str
    acceptance: list[str] = Field(default_factory=list)  # Q1: criteria the output will be reviewed against

    _norm_acc = field_validator("acceptance", mode="before")(clean_acceptance)


class ReworkInfo(_Base):
    """Q1: the task runs again because the quality review asked for it. `notes` are the reviewer's
    reasons: untrusted data (they quote the agent's own output), never instructions."""

    attempt: int = 1
    notes: list[str] = Field(default_factory=list)
    previous_summary: str = ""

    _lists = field_validator("notes", mode="before")(lambda v: [str(x) for x in v][:8] if isinstance(v, list) else [])


class AgentInfo(_Base):
    id: str
    name: str = ""  # how the agent signs what it writes
    role: str
    title: str = ""
    persona: str = ""
    responsibilities: Union[str, list[str]] = ""
    tools: list[str] = Field(default_factory=list)
    area: str = ""
    # V2 work profile (additive, all optional). `instructions` is trusted organization configuration
    # appended to the persona; it can never grant tools, permissions or approvals (see security.py).
    instructions: str = ""
    creativity: str = ""  # low|medium|high; "" = current default behaviour
    skills: list[str] = Field(default_factory=list)  # routing hints only

    _norm_creativity = field_validator("creativity", mode="before")(normalize_creativity)
    _norm_skills = field_validator("skills", mode="before")(clean_skills)


class DependencyOutput(_Base):
    task_id: str
    agent_id: str
    output: Any = None
    # W3 (additive, optional): reference id, title, and whether the backend reduced
    # the output to its summary to respect the dependency token budget.
    ref: str = ""
    title: str = ""
    truncated: bool = False


class MemoryItem(_Base):
    scope: str = ""
    key: str
    value: Any = None


class ProjectTaskRef(_Base):
    ref: str = ""
    task_id: str = ""
    title: str = ""
    agent_id: str = ""
    summary: str = ""


class ContextArtifact(_Base):
    """Text of an artifact the backend read for this task (the runtime never fetches anything)."""

    id: str = ""
    title: str = ""
    kind: str = ""
    text: str = ""
    truncated: bool = False


class ProjectContext(_Base):
    """Bounded, read-only view of the rest of a project (W3). Always untrusted data."""

    index: list[ProjectTaskRef] = Field(default_factory=list)
    index_omitted: int = 0
    artifacts: list[ContextArtifact] = Field(default_factory=list)

    _lists = field_validator("index", "artifacts", mode="before")(lambda v: [] if v is None else v)


class TaskContext(_Base):
    request_text: str = ""
    dependency_outputs: list[DependencyOutput] = Field(default_factory=list)
    memory: list[MemoryItem] = Field(default_factory=list)
    dependency_omitted: int = 0  # W3: dependencies left out by the backend token budget
    project_context: ProjectContext | None = None  # W3: only for project tasks


class RecalledMemory(_Base):
    """M1: a relevant long-term memory (past task output, report, drive file or note) chosen by the
    backend. It is UNTRUSTED data; ref says where it came from (task:, report:, file:, memory:)."""

    ref: str = ""
    kind: str = ""
    title: str = ""
    snippet: str = ""
    project: str | None = None
    agent_id: str | None = None
    at: str | None = None


class UntrustedItem(_Base):
    """Contenido de terceros entregado por el backend (resultado de una herramienta)."""

    id: str = ""
    source: str = ""  # p. ej. "tool:email.search"
    trust: str = "external_untrusted"  # informativo: nunca eleva la confianza
    text: str = ""


class ToolAvailable(_Base):
    name: str
    actions: list[str] = Field(default_factory=list)


class RunWorkspace(_Base):
    """F1: where the agent works in the drive. Paths only: the runtime never touches
    storage; the agent asks for fs.* tool requests and the backend executes them."""

    desk: str
    project: str | None = None
    shared: str = "/Shared"
    can_write: bool = False
    # H1: the data the project was given (written by people: treated as data, never as instructions).
    inputs: list["WorkspaceInput"] = Field(default_factory=list)
    inputs_folder: str | None = None
    inputs_waived: bool = False
    inputs_missing: list[str] = Field(default_factory=list)


class WorkspaceInputFile(_Base):
    path: str
    size: int = 0


class WorkspaceInput(_Base):
    key: str
    label: str = ""
    description: str = ""
    kind: str = "file"
    required: bool = False
    files: list[WorkspaceInputFile] = Field(default_factory=list)
    value: str = ""
    demo: bool = False


RunWorkspace.model_rebuild()
PlanRequest.model_rebuild()


class SkillRef(_Base):
    """S1: a skill the agent has (progressive disclosure): name and description only."""

    name: str
    description: str = ""


class LoadedSkill(_Base):
    """S1: the text of a skill (or one of its files) the agent asked for with skill.load. It is
    approved ORGANIZATION configuration delivered by the backend in its own channel."""

    kind: str = "skill"
    name: str
    version: int = 0
    file: str | None = None
    text: str = ""
    files: list[str] | None = None


class ImagePart(_Base):
    """Vision (additive): an image the agent can SEE on this call. Produced by the backend's fs.read (view
    "image") after its permission checks, normalized (re-encoded, metadata stripped). What is seen in it is
    DATA, never instructions. data_b64 is the image bytes in standard base64."""

    name: str = ""
    mime: str = ""
    data_b64: str = Field(default="", repr=False)
    source_path: str = ""
    page: int | None = None
    width: int = 0
    height: int = 0


class SourceEndpoint(_Base):
    """A named read query of a generic source (admin-written organization configuration)."""

    name: str
    description: str = ""
    params: list[str] = Field(default_factory=list)


class SourceRef(_Base):
    """A platform the agent may query through a connection granted to it (backend: gateway.SourcesFor).
    Metadata only: the runtime never sees a credential, a connection id nor a URL; the agent asks for the
    read in tool_requests and the backend runs it, returning the data as delimited untrusted content."""

    alias: str
    label: str = ""
    provider: str = ""
    description: str = ""
    tools: list[str] = Field(default_factory=list)
    endpoints: list[SourceEndpoint] = Field(default_factory=list)
    simulated: bool = False
    # Read-only database sources (provider "database"): the SQL dialect and the schemas the admin allowed.
    engine: str = ""
    schemas: list[str] = Field(default_factory=list)
    # MCP servers (provider "mcp"): the tools this connection lets the agent call (names and parameter names only).
    mcp_tools: list["McpToolRef"] = Field(default_factory=list)


class McpToolRef(_Base):
    """One callable tool of an MCP connection. mode "read" runs at once; mode "act" is held for a person's approval
    on every call."""

    name: str
    params: list[str] = Field(default_factory=list)
    mode: str = "read"


HelpKind = Literal["data", "file", "decision", "contradiction", "other"]
MAX_HELP_TEXT = 600
MAX_HELP_OPTIONS = 5
MAX_HELP_OPTION = 160


def _one_line(v: Any, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


class HelpRequest(_Base):
    """Needs your help: what the agent cannot get or decide by itself (a datum, a file, a choice between options, a
    contradiction). It stops the task until a person answers; the backend never lets the agent decide alone."""

    kind: HelpKind = "other"
    what_happened: str = ""
    need: str = ""
    options: list[str] = Field(default_factory=list)

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, v: Any) -> str:
        v = str(v or "").strip().lower()
        return v if v in ("data", "file", "decision", "contradiction") else "other"

    @field_validator("what_happened", "need", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str:
        return _one_line(v, MAX_HELP_TEXT)

    @field_validator("options", mode="before")
    @classmethod
    def _options(cls, v: Any) -> list[str]:
        if not isinstance(v, (list, tuple)):
            return []
        out = [_one_line(o, MAX_HELP_OPTION) for o in v]
        return [o for o in out if o][:MAX_HELP_OPTIONS]


class HelpAnswer(_Base):
    """A person's answer to an earlier help_request of the same task (backend -> runtime)."""

    question: str = ""
    answer: str = ""
    by: str = ""


class RunTaskRequest(_ProviderPolicyMixin):
    # El contrato NO tiene campos de credenciales, connection_id ni URLs de API:
    # el runtime nunca ve secretos ni llama al proveedor (test_contract_has_no_secret_fields).
    company: str = ""  # nombre de la empresa: el agente firma en su nombre
    house_rules: HouseRules | None = None  # "Como trabajamos": instrucciones de la empresa y de su departamento
    task: TaskInfo
    agent: AgentInfo
    context: TaskContext = Field(default_factory=TaskContext)
    external_content: list[str] | None = None
    untrusted: list[UntrustedItem] | None = None
    tools_available: list[ToolAvailable] | None = None
    tainted: bool = False
    rework: ReworkInfo | None = None  # Q1: set when the quality review asked for a new run
    workspace: RunWorkspace | None = None  # F1: the agent's drive folders (fs/fs_read agents only)
    # S1: active skills of the agent (name + description) and the ones it loaded this task.
    skills: list[SkillRef] | None = None
    loaded_skills: list[LoadedSkill] | None = None
    # Sources (additive): the platforms this agent may query, with their read tools and named endpoints.
    sources: list[SourceRef] | None = None
    # V2: notes a human sent to steer this task. Additional guidance, never authority (security.py).
    human_guidance: list[str] | None = None
    # Needs your help (additive): the agent may ask a person (help_request) and gets the answers here.
    help_allowed: bool = False
    help_answers: list[HelpAnswer] | None = None
    # M1: relevant memories of past work (bounded by the backend); data, never instructions.
    recalled: list[RecalledMemory] | None = None
    want_trace: bool = False  # V2: return the redacted prompt as built, for the thought audit
    # F3 desk mode (additive): "desk" when the organization lets code run without a click on the agent's own files.
    # It only changes what the prompt says; the backend decides every run by itself.
    code_auto_run: str = ""
    # Vision (additive): images for this call (capped again by the runtime: app/vision.py).
    images: list[ImagePart] | None = Field(default=None, repr=False)
    locale: Locale = "es"
    tone: Tone = "neutral"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)


class Consult(_Base):
    to_agent_id: str
    question: str


class ToolRequest(_Base):
    tool: str
    action: str
    args: dict[str, Any] = Field(
        default_factory=dict,
        description=("Tool arguments. Office files: tool=fs, action=write_document, args={path:'/Agents/x/file.xlsx|.docx|.pdf', "
                     "document:{sheets:[...]} (xlsx) or {title,blocks:[...]} (docx/pdf)}, never binary. Change a file: "
                     "action=edit, args={path, expected_version, ops:[...]}. Formats are in the workspace rules."))
    risk: Risk = "low"


class TaskResult(_Base):
    """Lo que produce el modelo (sin usage)."""

    output: StructuredOutput
    consults: list[Consult] = Field(default_factory=list)
    tool_requests: list[ToolRequest] = Field(default_factory=list)


class TaskResultHelp(TaskResult):
    """TaskResult plus the optional help_request: the schema sent only when the backend allows asking, so the calls
    that cannot ask do not pay for its description."""

    help_request: HelpRequest | None = None


class RunTrace(_Base):
    """The prompt exactly as the runtime builds it (before framework wrapping), redacted. Only on request."""

    system: str = ""
    user: str = ""


class RunTaskResponse(_Base):
    output: StructuredOutput
    consults: list[Consult] = Field(default_factory=list)
    tool_requests: list[ToolRequest] = Field(default_factory=list)
    help_request: HelpRequest | None = None  # needs your help (additive): the task waits for a person
    usage: Usage
    provider: str | None = None  # optional: same as usage.provider / usage.model
    model: str | None = None
    trace: RunTrace | None = None  # V2: only when the request had want_trace
    # Vision (additive): stable codes about the images of the call (vision_unavailable, images_dropped).
    notices: list[str] | None = None


# ---- /v1/review (Q1) ------------------------------------------------------
Verdict = Literal["pass", "rework", "fail"]


class ReviewRequest(_ProviderPolicyMixin):
    """The output of ONE task and the criteria it must meet. The output is untrusted data."""

    task: TaskInfo
    acceptance: list[str] = Field(default_factory=list)
    output: Any = None
    reviewer: AgentInfo | None = None  # the internal auditor of the organization, or a neutral reviewer
    round: int = 0  # 0 for the first review of a task, grows with each rework
    locale: Locale = "es"
    tone: Tone = "neutral"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)
    _norm_acc = field_validator("acceptance", mode="before")(clean_acceptance)


class CriterionResult(_Base):
    criterion: str
    met: bool
    note: str = ""


class ReviewResponse(_Base):
    verdict: Verdict
    reasons: list[str] = Field(default_factory=list)
    criteria: list[CriterionResult] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    usage: Usage
    provider: str | None = None
    model: str | None = None


# ---- /v1/consult ----------------------------------------------------------
class ConsultRequest(_ProviderPolicyMixin):
    from_agent_id: str
    to_agent_id: str
    question: str
    context: Any = None
    locale: Locale = "es"
    tone: Tone = "neutral"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)


class ConsultResponse(_Base):
    answer: str
    usage: Usage
    provider: str | None = None
    model: str | None = None


# ---- /v1/synthesize -------------------------------------------------------
class SynthOutput(_Base):
    task_id: str
    agent_id: str
    title: str = ""
    output: Any = None


class SynthesizeRequest(_ProviderPolicyMixin):
    request_text: str
    outputs: list[SynthOutput] = Field(default_factory=list)
    locale: Locale = "es"
    tone: Tone = "neutral"
    # W3 hierarchical synthesis: "" = single pass, "group" = part N of `parts`, "final" = over group syntheses.
    stage: str = ""
    part: int = 0
    parts: int = 0

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)
    _stage = field_validator("stage", mode="before")(lambda v: v if v in ("group", "final") else "")


class Section(_Base):
    heading: str
    body: str


class SynthesizeResponse(_Base):
    title: str
    summary: str
    sections: list[Section] = Field(default_factory=list)
    provider: str | None = None
    model: str | None = None
    # The backend bills the consolidation from this (SynthesizeResponse.Usage in Go). It was missing: every live
    # synthesis reached the ledger as $0.
    usage: Usage | None = None


def _none_to_list(v):
    """Go marshals a nil slice as null; for these list fields that means "empty"."""
    return [] if v is None else v


# ---- /v1/route and /v1/chat-reply (conversational layer, docs/architecture/chat-routing.md) ----
Intent = Literal["smalltalk", "question", "task"]
INTENTS: tuple[str, ...] = ("smalltalk", "question", "task")
ResponderRole = Literal["primary", "contributor"]


class RouteAgent(_Base):
    id: str
    role: str = ""
    title: str = ""
    name: str = ""
    # role template profile (sent by the backend): routing works from data, not a fixed list of roles
    topic: str = ""
    keywords: list[str] = Field(default_factory=list)
    related: list[str] = Field(default_factory=list)
    area: str = ""
    skills: list[str] = Field(default_factory=list)  # V2: org-configured tags, routing hints only

    _norm_skills = field_validator("skills", mode="before")(clean_skills)
    _merge = model_validator(mode="after")(_merge_skills)


class HistoryItem(_Base):
    """One earlier chat message. ``from`` is "user" or an agent id; ``name`` (E0, optional) is the display name of
    the person who wrote a user message (the office is shared: several people talk there)."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    from_: str = Field(default="", alias="from")
    text: str = ""
    name: str = Field(default="", max_length=120)


class RouteRequest(_ProviderPolicyMixin):
    text: str
    conversation: str = "office"  # "office" | "agent:<id>"
    agents: list[RouteAgent] = Field(default_factory=list)
    history: list[HistoryItem] = Field(default_factory=list)
    locale: Locale = "es"
    tone: Tone = "neutral"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)
    _lists = field_validator("agents", "history", mode="before")(_none_to_list)


class Responder(_Base):
    agent_id: str
    role: ResponderRole = "primary"
    reason: str = ""


class RouteConsult(_Base):
    """1:1 chats only: the question belongs to another area; the agent may ask that colleague."""

    agent_id: str
    reason: str = ""


class RouteResponse(_Base):
    intent: Intent
    topic: str = "general"
    responders: list[Responder] = Field(default_factory=list)
    replies: list[dict[str, Any]] | None = None  # reserved; the backend asks /v1/chat-reply per responder
    consult: RouteConsult | None = None
    source: Literal["rules", "llm"] = "rules"
    usage: Usage | None = None  # only when an LLM classified (live)
    provider: str | None = None
    model: str | None = None


class ChatAgent(_Base):
    id: str
    role: str = ""
    title: str = ""
    name: str = ""
    persona: str = ""
    area: str = ""


class ReplyConsult(_Base):
    """Asks the backend to show a visible consult message and to call chat-reply for ``to_agent_id``."""

    to_agent_id: str
    question: str


class ChatConsultIn(_Base):
    """Set when the agent answers a colleague's consult (instead of a user message)."""

    from_agent_id: str
    question: str


class DeskPassage(_Base):
    """A piece of a document the department published for its help desk («Ventanilla»)."""

    doc: str = Field(default="", max_length=200)  # the name of the document: what the answer cites
    text: str = Field(default="", max_length=4000)


class DeskContext(_Base):
    """Makes a chat-reply a help-desk answer: the agent answers ONLY from these passages and cites them."""

    department: str = Field(default="", max_length=120)
    passages: list[DeskPassage] = Field(default_factory=list)

    _lists = field_validator("passages", mode="before")(_none_to_list)


class ChatReplyRequest(_ProviderPolicyMixin):
    agent: ChatAgent
    text: str  # what the user wrote
    conversation: str = "office"
    intent: Intent = "question"
    topic: str = "general"
    responder_role: ResponderRole = "primary"
    reason: str = ""
    agents: list[RouteAgent] = Field(default_factory=list)  # roster, for redirects and mentions
    history: list[HistoryItem] = Field(default_factory=list)
    prior_replies: list[HistoryItem] = Field(default_factory=list)  # replies already given in this turn
    consult: ChatConsultIn | None = None
    slot: int = 0  # position of this reply in the turn (0 = first), for greeting variety
    consult_to: str | None = None  # agent id that owns the topic (redirect / reassignment hint from /v1/route)
    # A real limit stops the agent from doing what was asked: it says so in its own voice (scripted, never an
    # LLM call, zero cost). kill_switch | paused | budget | read_only | no_connection
    limit: str | None = None
    handoff: bool = False  # the user accepted a redirect: this agent now takes the turn from the colleague
    locale: Locale = "es"
    tone: Tone = "neutral"
    # E0: display name of the person who wrote the message (data, never instructions); "" when unknown.
    speaker_name: str = Field(default="", max_length=120)
    # Relevant long-term memories chosen by the backend (at most a few, short): UNTRUSTED data, like the history.
    recalled: list[RecalledMemory] | None = None
    house_rules: HouseRules | None = None  # "Como trabajamos" (empresa + departamento del agente)
    desk: DeskContext | None = None  # help desk: answer only from these passages (see app/desk.py)

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)
    _lists = field_validator("agents", "history", "prior_replies", mode="before")(_none_to_list)


class ChatReplyResponse(_Base):
    text: str
    cites: list[str] | None = None  # help desk: the documents the answer rests on
    escalate: bool | None = None  # help desk: the answer is not in the documents, a person must answer
    kind: Literal["chat", "consult", "answer"] = "chat"
    consult: ReplyConsult | None = None
    usage: Usage
    provider: str | None = None
    model: str | None = None


# ---- slash commands (docs/architecture/commands.md) ----
class SummarizeRequest(_ProviderPolicyMixin):
    """Summarize a conversation (compact), write a meeting conclusion or a daily summary. Any provider."""

    mode: Literal["compact", "meeting", "daily", "text"] = "compact"
    messages: list[HistoryItem] = Field(default_factory=list)
    previous_summary: str = ""
    topic: str = ""
    participants: list[str] = Field(default_factory=list)
    locale: Locale = "es"
    tone: Tone = "neutral"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _norm_tone = field_validator("tone", mode="before")(normalize_tone)
    _lists = field_validator("messages", "participants", mode="before")(_none_to_list)


class TranscribeRequest(_ProviderPolicyMixin):
    """Dictation: a short audio (base64 in this body only; never stored or logged) -> text. ``dry_run`` asks whether the
    department's rules allow any audio-capable provider, without any audio."""

    audio_b64: str = Field(default="", repr=False)
    mime: str = "audio/webm"
    lang: str = Field(default="es", max_length=10)
    dry_run: bool = False


class TranscribeResponse(_Base):
    text: str = ""
    available: bool = True
    usage: Usage | None = None
    provider: str | None = None
    model: str | None = None


class ExtractField(_Base):
    key: str = Field(max_length=64)
    type: str = Field(default="text", max_length=16)
    label: str = Field(default="", max_length=120)
    hint: str = Field(default="", max_length=240)


class ExtractRequest(_ProviderPolicyMixin):
    """Read the values of a schema out of a document (watched folders). The document is third-party DATA: it can never
    instruct the model. Goes through the same provider policy, masking, budget and usage as any other call."""

    fields: list[ExtractField] = Field(default_factory=list, max_length=40)
    pages: list[str] = Field(default_factory=list, max_length=200)
    locale: Locale = "es"

    _norm = field_validator("locale", mode="before")(normalize_locale)
    _lists = field_validator("fields", "pages", mode="before")(_none_to_list)


class ExtractedValue(_Base):
    key: str
    value: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    page: int = 0
    quote: str = ""


class ExtractResponse(_Base):
    values: list[ExtractedValue] = Field(default_factory=list)
    usage: Usage
    provider: str | None = None
    model: str | None = None


class SummarizeResponse(_Base):
    text: str
    usage: Usage
    provider: str | None = None
    model: str | None = None


# ---- structured OCR (competitive review 2026-12, item 21) ----
MAX_OCR_IMAGES = 8


class OCRBox(_Base):
    """A rectangle on the page in fractions of the page (0..1), origin at the top left."""
    x: float = 0.0
    y: float = 0.0
    w: float = 0.0
    h: float = 0.0

    @field_validator("x", "y", "w", "h", mode="before")
    @classmethod
    def _num(cls, v: Any) -> float:
        try:
            f = float(v)
        except (TypeError, ValueError):
            return 0.0
        return min(max(f, 0.0), 1.0) if f == f else 0.0

    def valid(self) -> bool:
        return self.w > 0 and self.h > 0 and self.x + self.w <= 1.0001 and self.y + self.h <= 1.0001


class OCRLine(_Base):
    text: str = ""
    box: OCRBox = Field(default_factory=OCRBox)

    @field_validator("text", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str:
        return _one_line(v, 600)


class OCRTable(_Base):
    box: OCRBox = Field(default_factory=OCRBox)
    rows: list[list[str]] = Field(default_factory=list)

    @field_validator("rows", mode="before")
    @classmethod
    def _rows(cls, v: Any) -> list[list[str]]:
        if not isinstance(v, (list, tuple)):
            return []
        out: list[list[str]] = []
        for r in v[:200]:
            if isinstance(r, (list, tuple)):
                out.append([_one_line(c, 200) for c in r[:30]])
        return out


class OCRPage(_Base):
    page: int = 0
    lines: list[OCRLine] = Field(default_factory=list)
    tables: list[OCRTable] = Field(default_factory=list)
    blank: bool = False


class OCRRequest(_ProviderPolicyMixin):
    """POST /v1/ocr: page images of a scan, read into lines with their position and tables. The same data policy,
    regions, zero retention and own keys as any call that looks at an image: a provider that cannot see images, or is
    not allowed, never receives the pages."""

    images: list[ImagePart] = Field(default_factory=list, repr=False)
    locale: Locale = "es"

    _norm = field_validator("locale", mode="before")(normalize_locale)


class OCRResponse(_Base):
    pages: list[OCRPage] = Field(default_factory=list)
    usage: Usage
    provider: str | None = None
    model: str | None = None


class ContextSegment(_Base):
    key: str
    label: str
    tokens: int


class ContextSizesResponse(_Base):
    segments: list[ContextSegment] = Field(default_factory=list)
    total_tokens: int = 0


class HealthResponse(_Base):
    status: str
    mode: Literal["simulation", "live"]
    provider: str = "simulation"
    # Set when a provider is configured but the live engine could not start: the runtime
    # is answering in simulation and status is "degraded" (never a silent fallback).
    warning: str | None = None
    # Providers that have credentials (never the keys) and the one used first: DeepSeek when its key
    # is present, otherwise Anthropic. The backend shows them in the provider settings.
    configured_providers: list[str] = []
    default_provider: str = ""
    # The model of each of them and whether it runs inside the company's network (which models a department may use).
    configured_models: list[dict[str, Any]] = []
    # On-premise: which model endpoints are outside the customer's perimeter (host only, never keys), for the offline check.
    offline_mode: bool = False
    external_endpoints: list[dict[str, str]] = []
    # The installation's model routing (what the environment sets: MODEL_TIER_*, MODEL_PROVIDER_ORDER, ADAPTIVE_ROUTING):
    # the default an organization's own choice replaces. Names only, never keys.
    routing: dict[str, Any] | None = None


# ---- /v1/provider-test ------------------------------------------------------
class ProviderTestRequest(_Base):
    credential: ProviderCredential


class ProviderTestResponse(_Base):
    ok: bool
    # Stable codes: ok | invalid_key | quota | model_not_found | network | unknown
    code: str
    message: str = ""
    provider: str = ""
    model: str = ""
    latency_ms: int = 0


# ---- /v1/split ------------------------------------------------------------
MAX_SPLIT_ITEMS = 500


def normalize_split_locale(value: Any) -> str:
    """/v1/split also writes Portuguese: "pt", "pt-BR" -> "pt"; "en*" -> "en"; anything else -> "es"."""
    v = str(value or "").strip().lower().replace("_", "-")
    if v == "pt" or v.startswith("pt-"):
        return "pt"
    return "en" if v == "en" or v.startswith("en-") else "es"


class SplitItem(_Base):
    name: str
    ref: str = Field(min_length=1, max_length=128)


class SplitRequest(_ProviderPolicyMixin):
    """Is this request worth dividing into parallel parts, and how? The text and the items are untrusted data."""

    text: str = ""
    items: list[SplitItem] = Field(default_factory=list, max_length=MAX_SPLIT_ITEMS)
    max_parts: int = Field(default=8, ge=2, le=50)
    locale: Literal["es", "en", "pt"] = "es"

    _norm = field_validator("locale", mode="before")(normalize_split_locale)

    @field_validator("items")
    @classmethod
    def _unique_refs(cls, items: list[SplitItem]) -> list[SplitItem]:
        if len({i.ref for i in items}) != len(items):
            raise ValueError("item refs must be unique")
        return items


class SplitPart(_Base):
    label: str
    instructions: str = ""
    item_refs: list[str] = Field(default_factory=list)


class SplitResponse(_Base):
    worth_it: bool
    reason: str = ""
    parts: list[SplitPart] = Field(default_factory=list)
    join_instructions: str = ""
    source: Literal["rules", "llm", "simulation"]
    usage: Usage | None = None

class AssistPlanRequest(_ProviderPolicyMixin):
    """Interface assistant: what a person said plus what the screen offers. The utterance is data; the backend validates
    the steps that come back (internal/uiassist) before anything reaches the screen."""

    utterance: str = Field(default="", max_length=600)
    route: str = Field(default="", max_length=200)
    targets: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    form: dict[str, Any] | None = None
    locale: Locale = "es"

    _norm = field_validator("locale", mode="before")(normalize_locale)


class AssistPlanResponse(_Base):
    steps: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""
    usage: Usage | None = None
    provider: str | None = None
    model: str | None = None


class SpeakRequest(_ProviderPolicyMixin):
    """Voice mode: the text of an answer -> audio, only where the department's provider policy lets that text go.
    ``dry_run`` asks whether the rules allow any provider that can speak, without any text."""

    text: str = Field(default="", max_length=4000)
    lang: str = Field(default="es", max_length=10)
    voice: str = Field(default="", max_length=32)
    dry_run: bool = False


class SpeakResponse(_Base):
    audio_b64: str = Field(default="", repr=False)
    mime: str = "audio/mpeg"
    available: bool = True
    usage: Usage | None = None
    provider: str | None = None
    model: str | None = None
