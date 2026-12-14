"""Pydantic request/response models shared across routes."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# ---------------------------------------------------------------- auth


class BootstrapRequest(BaseModel):
    """First-run admin + workspace bootstrap."""

    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str | None = None
    workspace_name: str = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def _password_fits_bcrypt(cls, v: str) -> str:
        return _check_bcrypt_len(v)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPairResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int  # seconds until access_token expiry


class UserResponse(BaseModel):
    id: str
    # Plain ``str`` on output: demo accounts live on the reserved
    # ``demo.invalid`` domain, which email validation (rightly) rejects.
    email: str
    display_name: str | None
    is_active: bool
    is_superuser: bool
    created_at: datetime
    terms_accepted_at: datetime | None = None
    terms_version: str | None = None
    email_verified_at: datetime | None = None
    # True while this user must verify their address before using the app
    # (the web app shows its verify screen instead of the shell).
    email_verification_pending: bool = False
    # Temporary demo account (POST /auth/demo): the web shows a banner with
    # the time left, computed from ``demo_expires_at``.
    is_demo: bool = False
    demo_expires_at: datetime | None = None


def _check_bcrypt_len(v: str) -> str:
    """Reject passwords bcrypt would silently truncate (> 72 UTF-8 bytes)."""
    if len(v.encode("utf-8")) > 72:
        raise ValueError("password must be at most 72 bytes when UTF-8 encoded")
    return v


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=10, max_length=256)
    # Plaintext refresh token of the calling session; that session survives.
    # When omitted every session is revoked.
    refresh_token: str | None = Field(default=None, max_length=512)

    @field_validator("new_password")
    @classmethod
    def _new_password_fits_bcrypt(cls, v: str) -> str:
        return _check_bcrypt_len(v)


class DeleteAccountRequest(BaseModel):
    confirm_email: str = Field(min_length=1, max_length=256)


class AuthConfigResponse(BaseModel):
    allow_public_signup: bool
    terms_version: str
    # True when SMTP is configured: the web shows "Forgot password?" only then.
    email_enabled: bool = False
    # True when new accounts must verify their email (sign-up answers 202).
    email_verification_required: bool = False
    # True when visitors may start a temporary demo (POST /auth/demo).
    demo_enabled: bool = False
    # True when "Continue with Google" is configured (client id + secret + base URL).
    google_enabled: bool = False
    # True when at least one workspace signs in through its own identity provider (OIDC).
    sso_enabled: bool = False
    # Notebook runtime: ``local`` (stub), ``docker`` or ``lite`` (in the browser).
    notebook_backend: str = "local"
    # Origin that serves JupyterLite (lite backend only; never this app's origin).
    notebook_origin: str | None = None
    # Largest .ipynb a save may store / dataset sample "Add data" may send.
    notebook_max_bytes: int = 0
    notebook_sample_max_bytes: int = 0
    # False where registering ONNX models from code is switched off (the hosted service).
    tracking_onnx_enabled: bool = True
    # Live co-editing of notebooks is switched on (``PYCARET_COLLAB_ENABLED``).
    collab_enabled: bool = False


class DemoRequest(BaseModel):
    """Start a demo. The visitor accepts the terms, as on sign-up."""

    accept_terms: Literal[True]

    @field_validator("accept_terms", mode="before")
    @classmethod
    def _terms_is_json_true(cls, v: object) -> object:
        if v is not True:
            raise ValueError("accept_terms must be the boolean true")
        return v


class DemoInfo(BaseModel):
    expires_at: datetime
    workspace_id: str
    # The seeded project and pipeline (None if the template was unavailable).
    project_id: str | None = None
    pipeline_spec_id: str | None = None


class DemoSessionResponse(TokenPairResponse):
    """A signed-in session for the new demo account, plus where to land."""

    demo: DemoInfo


class SignupPendingResponse(BaseModel):
    """Sign-up answer while verification is on: identical for new and taken addresses."""

    detail: str
    verification_required: bool = True


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=16, max_length=256)
    # Same rules as sign-up: min 10 chars, at most 72 UTF-8 bytes (bcrypt).
    new_password: str = Field(min_length=10, max_length=256)

    @field_validator("new_password")
    @classmethod
    def _new_password_fits_bcrypt(cls, v: str) -> str:
        return _check_bcrypt_len(v)


class NotificationPrefs(BaseModel):
    run_finished: bool
    run_failed: bool
    drift_alert: bool
    # Budget alert emails (costs); omitted by older clients, which keeps the stored value.
    cost_alert: bool | None = None


class NotificationPrefsResponse(NotificationPrefs):
    # False when the server has no SMTP: preferences save but nothing is sent.
    email_enabled: bool


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=256)
    display_name: str | None = Field(default=None, max_length=128)
    # Consent record: must be the JSON literal ``true`` ("yes", 1, false -> 422).
    accept_terms: Literal[True]

    @field_validator("accept_terms", mode="before")
    @classmethod
    def _terms_is_json_true(cls, v: object) -> object:
        # Literal[True] alone lets the integer 1 through (1 == True).
        if v is not True:
            raise ValueError("accept_terms must be the boolean true")
        return v

    @field_validator("password")
    @classmethod
    def _password_fits_bcrypt(cls, v: str) -> str:
        return _check_bcrypt_len(v)


# ---------------------------------------------------------------- workspaces


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=128)
    description: str | None = None


class WorkspaceUpdate(BaseModel):
    """Partial workspace update; omitted fields are left untouched."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None


class WorkspaceResponse(BaseModel):
    id: str
    name: str
    description: str | None
    created_at: datetime
    created_by: str


# ---------------------------------------------------------------- projects


class ProjectCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    tags: list[str] = Field(default_factory=list)
    client_id: str | None = Field(
        default=None, description="Agency mode (Team): the client this project is done for."
    )


class ProjectUpdate(BaseModel):
    """Partial project update; omitted fields are left untouched."""

    model_config = ConfigDict(str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=128)
    description: str | None = None
    client_id: str | None = Field(
        default=None,
        description="Agency mode (Team): set a client, or null to remove the project's client.",
    )


class ProjectResponse(BaseModel):
    id: str
    workspace_id: str
    name: str
    description: str | None
    tags: list[str]
    created_at: datetime
    created_by: str
    # The caller's effective project role (viewer | editor | owner).
    my_role: str | None = None
    # Agency mode: the client of the project (``null`` = none).
    client_id: str | None = None


# ---------------------------------------------------------------- experiments


class ExperimentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    task: str = Field(
        description="classification | regression | clustering | anomaly | time_series"
    )
    target: str | None = Field(default=None, max_length=128)
    setup_params: dict = Field(default_factory=dict)
    data_source_id: str | None = None


class RunStats(BaseModel):
    """Aggregate of every Run under one experiment — drives the list-row
    status chip so users can spot stalled or failing experiments at a glance."""

    total: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    running: int = 0
    queued: int = 0
    last_status: str | None = None
    last_finished_at: datetime | None = None


class ExperimentResponse(BaseModel):
    id: str
    project_id: str
    name: str
    task: str
    target: str | None
    setup_params: dict
    data_source_id: str | None
    created_at: datetime
    created_by: str
    run_stats: RunStats = Field(default_factory=RunStats)


# ---------------------------------------------------------------- pipeline specs


def _canonical_steps(steps: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """Rewrite retired step ``type`` ids (e.g. ``"embeddings"``) to their
    current id on the way in and out, so stored specs that predate a rename
    keep working and clients only ever see catalogue ids."""
    if steps is None:
        return None
    from pycaret.steps.base import canonicalize_steps

    return canonicalize_steps(steps)


class PipelineSpecCreate(BaseModel):
    name: str
    task: str
    target_column: str | None = Field(default=None, max_length=128)
    dataset_id: str | None = None
    steps: list[dict[str, Any]] = Field(default_factory=list)
    model_selection: dict[str, Any] = Field(default_factory=dict)
    #: Named alternative step lists (``[{id, name, steps}]``) a model entry can
    #: pick with ``recipe: {mode: "custom", variant_id}``. Stored inside
    #: ``model_selection`` (``recipe_variants``); validated like ``steps``.
    recipe_variants: list[dict[str, Any]] | None = None

    canonical_step_types = field_validator("steps")(_canonical_steps)


class PipelineSpecUpdate(BaseModel):
    name: str | None = None
    expect_latest: bool = False
    steps: list[dict[str, Any]] | None = None
    model_selection: dict[str, Any] | None = None
    #: ``None`` keeps the current variants; a list replaces them.
    recipe_variants: list[dict[str, Any]] | None = None
    #: Optional short message for the new version ("what I changed").
    label: str | None = Field(default=None, max_length=140)

    canonical_step_types = field_validator("steps")(_canonical_steps)


class PipelineSpecForkOrigin(BaseModel):
    """Where a duplicated pipeline came from (``None`` when the source is gone)."""

    spec_id: str
    version: int
    name: str
    #: The source pipeline was deleted (its versions stay readable by id).
    deleted: bool = False


class PipelineSpecRestoreRequest(BaseModel):
    """Body for ``POST /pipeline-specs/{id}/restore``."""

    label: str | None = Field(default=None, max_length=140)


class PipelineSpecResponse(BaseModel):
    """``dataset_id`` points at a ``Dataset`` snapshot; ``data_source_id`` is
    the ``DataSource`` that snapshot was cut from (``Dataset.data_source_id``),
    resolved here so clients don't have to scan the workspace for it. ``None``
    when the spec has no dataset, or its ``Dataset`` row no longer exists."""

    id: str
    experiment_id: str
    dataset_id: str | None
    data_source_id: str | None = None
    name: str
    family_id: str
    version: int
    steps: list[dict[str, Any]]
    model_selection: dict[str, Any]
    #: Mirror of ``model_selection.recipe_variants`` (``[]`` when there are none).
    recipe_variants: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    created_by: str
    #: Optional commit-style message of this version.
    label: str | None = None
    #: Version of the same family this one was restored from, if any.
    restored_from_version: int | None = None
    #: The pipeline version this one was duplicated from, if any.
    forked_from: PipelineSpecForkOrigin | None = None

    canonical_step_types = field_validator("steps")(_canonical_steps)


class PipelineSpecDiffSide(BaseModel):
    """One end of a version comparison."""

    id: str
    version: int
    name: str
    label: str | None = None
    restored_from_version: int | None = None
    created_at: datetime
    created_by: str
    deleted: bool = False


class PipelineSpecDiffResponse(BaseModel):
    """``GET /pipeline-specs/{a}/diff/{b}``: ``diff`` is the structured change set
    (``steps``, ``recipes``, ``models``, ``validation``, ``forecast``, ``dataset``,
    ``target``, ``name``, ``summary``, ``identical``, ``truncated``); ``results`` the
    best stored metric of each side's finished runs (``metric``, ``a``, ``b``,
    ``delta``, ``improved``, ``runs_a``, ``runs_b``; ``a`` / ``b`` are ``null`` when that
    version has no scored run)."""

    a: PipelineSpecDiffSide
    b: PipelineSpecDiffSide
    task: str | None = None
    diff: dict[str, Any]
    results: dict[str, Any]


class PipelineSpecCloneRequest(BaseModel):
    """Body for ``POST /pipeline-specs/{id}/clone``.

    ``dataset_id`` retargets the copy onto another ``Dataset`` of the same
    workspace; the steps' column references are re-validated against it.
    ``target_column`` defaults to the source's target.
    """

    name: str | None = Field(default=None, max_length=128)
    dataset_id: str | None = None
    target_column: str | None = Field(default=None, max_length=128)


class PipelineTemplateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str | None = Field(default=None, max_length=2000)
    task: str
    steps: list[dict[str, Any]] = Field(default_factory=list)
    model_selection: dict[str, Any] = Field(default_factory=dict)

    canonical_step_types = field_validator("steps")(_canonical_steps)


class PipelineTemplateFromSpec(BaseModel):
    name: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=2000)


class PipelineTemplateResponse(BaseModel):
    id: str
    workspace_id: str
    name: str
    description: str | None
    task: str
    steps: list[dict[str, Any]]
    model_selection: dict[str, Any]
    created_at: datetime
    created_by: str

    canonical_step_types = field_validator("steps")(_canonical_steps)


class PipelineFromTemplateRequest(BaseModel):
    """Body for ``POST /pipeline-templates/{id}/create-pipeline``."""

    project_id: str
    name: str = Field(max_length=128)
    dataset_id: str | None = None
    target_column: str | None = Field(default=None, max_length=128)
    task: str | None = None


class PipelineSpecValidateRequest(BaseModel):
    """``available_columns`` maps each column name to a dtype-kind string
    drawn from the same vocabulary as ``StepCard.applicable_dtypes``:
    "numeric", "categorical", "datetime", "text", "boolean", or "any".
    ``/validate`` uses this to flag a step whose ``applicable_dtypes``
    don't match the actual type of the column(s) it targets."""

    available_columns: dict[str, str]
    #: Variants to check too (default: the ones saved with the spec).
    recipe_variants: list[dict[str, Any]] | None = None


class PipelineSpecValidationError(BaseModel):
    """``code`` / ``params`` let the web render the problem in the user's language."""

    step_id: str
    message: str
    #: Machine-readable code and params (same as an ``ApiError``) when known,
    #: so the client can localize the message.
    code: str | None = None
    params: dict[str, Any] | None = None
    #: Set when the problem is in a recipe variant's steps.
    variant_id: str | None = None


class PipelineSpecExecuteRequest(BaseModel):
    """Request body for ``POST /api/v1/pipeline-specs/{id}/execute``.

    Same data-source shape as ``RunCreate`` — at most one of these three;
    ``dispatch_run`` validates that. With none, the run uses the pipeline's
    own dataset (400 when the pipeline has none).
    """

    sklearn_dataset: str | None = None
    data_inline: list[dict[str, Any]] | None = None
    data_source_id: str | None = None
    #: Cost (USD) the user confirmed for the pipeline's LLM candidates; required when it has
    #: any, and at least the server's own estimate (``POST .../llm-vs/preview`` shows it).
    llm_confirm_usd: float | None = Field(default=None, ge=0, le=1_000_000)
    #: Train on this compute agent of the workspace instead of the mymlflow server.
    compute_agent_id: str | None = Field(default=None, max_length=36)
    #: Train the trials on this compute pool (managed Kubernetes nodes) of the workspace.
    compute_pool_id: str | None = Field(default=None, max_length=36)


class PipelinePreflightRequest(PipelineSpecExecuteRequest):
    """Body for ``POST /pipeline-specs/{id}/preflight``.

    Without a data source the pipeline's own dataset is checked; ``steps`` and
    ``model_selection`` default to the saved ones.
    """

    steps: list[dict[str, Any]] | None = Field(default=None, max_length=200)
    model_selection: dict[str, Any] | None = None
    #: Also judge every algorithm of the catalogue (the Models step).
    suitability: bool = False

    @field_validator("steps")
    @classmethod
    def _canonical(cls, steps: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
        return _canonical_steps(steps) if steps is not None else None


class PreflightFix(BaseModel):
    """One change that solves an issue; the web applies it in one click."""

    action: str
    params: dict[str, Any] = Field(default_factory=dict)


class PreflightIssue(BaseModel):
    """A problem found before training; ``code`` + ``params`` are its localized text."""

    code: str
    severity: str
    params: dict[str, Any] = Field(default_factory=dict)
    model_id: str | None = None
    step_id: str | None = None
    fixes: list[PreflightFix] = Field(default_factory=list)
    message: str = ""


class PipelinePreflightResponse(BaseModel):
    #: ``ok`` (checked) or ``unavailable`` (the data cannot be read here).
    status: str
    rows: int | None = None
    issues: list[PreflightIssue] = Field(default_factory=list)
    suitability: dict[str, list[PreflightIssue]] = Field(default_factory=dict)


class PipelineSpecValidateResponse(BaseModel):
    valid: bool
    errors: list[PipelineSpecValidationError] = Field(default_factory=list)
    remaining_columns: list[str] = Field(default_factory=list)


class PipelineStepPreviewRequest(BaseModel):
    """Body for ``POST /pipeline-specs/{id}/preview-step``.

    ``steps`` is the editor's *unsaved* step list (the candidate included) so
    a step can be previewed before it is added; ``step_id`` names the
    candidate. ``available_columns`` uses the ``/validate`` vocabulary and
    turns on the same dtype check.
    """

    steps: list[dict[str, Any]] = Field(max_length=200)
    step_id: str
    available_columns: dict[str, str] | None = None
    rows: int = Field(default=5, ge=1, le=20)
    #: Preview the steps one model would train with: ``recipe`` is
    #: ``{mode: base|auto|custom, variant_id?}`` and ``model_id`` the
    #: algorithm; ``recipe_variants`` overrides the saved variants. For
    #: ``custom`` the candidate step is looked up in the variant's steps.
    recipe: dict[str, Any] | None = None
    model_id: str | None = None
    recipe_variants: list[dict[str, Any]] | None = None

    canonical_step_types = field_validator("steps")(_canonical_steps)


class PipelineStepPreviewSample(BaseModel):
    columns: list[str] = Field(default_factory=list)
    rows: list[list[Any]] = Field(default_factory=list)


class PipelineStepPreviewResponse(BaseModel):
    """``status`` is ``ok``, ``invalid`` (the step would be rejected; see
    ``error``) or ``unavailable`` (no readable data to preview on, e.g. a
    non-CSV source; the step itself may still be fine)."""

    status: str
    error: PipelineSpecValidationError | None = None
    message: str | None = None
    input_columns: list[str] = Field(default_factory=list)
    output_columns: list[str] = Field(default_factory=list)
    added_columns: list[str] = Field(default_factory=list)
    removed_columns: list[str] = Field(default_factory=list)
    before: PipelineStepPreviewSample = Field(default_factory=PipelineStepPreviewSample)
    after: PipelineStepPreviewSample = Field(default_factory=PipelineStepPreviewSample)
    sample_rows: int = 0
    #: Coded notes of the recipe resolution (auto mode), ``{code, params}`` each.
    recipe_notes: list[dict[str, Any]] = Field(default_factory=list)


# --------------------------------------------------------- recommendations


class TargetResolution(BaseModel):
    """How the target column applied to a request was chosen."""

    column: str | None = None
    source: Literal["request", "experiment", "experiment_latest"]
    # Experiment sources only. When Experiments disagree the most recently
    # updated one wins and ``candidates`` lists every distinct label; only
    # Experiments in projects the caller can see are considered.
    experiment_id: str | None = None
    experiment_name: str | None = None
    candidates: list[str] = Field(default_factory=list)


class RecommendationResponse(BaseModel):
    """Response envelope for ``GET /data-sources/{id}/recommendations``.

    ``recommendations`` items come straight out of
    ``pycaret.steps.recommender.recommend_steps`` — kept as plain
    ``dict`` (not a nested Pydantic model) for the same reason
    ``PipelineSpecResponse.steps`` is: the step shape is engine-owned
    (``{id, type, columns, params, enabled}``) and already JSON-safe.
    """

    data_source_id: str
    # The target actually applied to the rules — either the caller's
    # ``target_column`` query param or the one resolved server-side from
    # the Experiments bound to this DataSource. Echoed back so the UI can
    # say *which* column was held out instead of silently differing from
    # a previous response ("no mystery meat").
    target_column: str | None = None
    # How ``target_column`` was chosen: ``{column, source: "request" |
    # "experiment" | "experiment_latest", experiment_id, experiment_name,
    # candidates}`` (the last three only for experiment sources; when
    # Experiments disagree the most recently updated wins and ``candidates``
    # lists every distinct label). ``None`` when no target resolved.
    target_resolution: TargetResolution | None = None
    recommendations: list[dict[str, Any]] = Field(default_factory=list)


# ``pipelines`` or ``draft:<family id>:<spec id>``.
PROJECT_STATE_KEY_PATTERN = (
    r"^(pipelines|impact:[A-Za-z0-9_-]{1,40}|draft:[A-Za-z0-9_-]{1,40}:[A-Za-z0-9_-]{1,40})$"
)


class ProjectStateWrite(BaseModel):
    """Request body for ``PUT /projects/{id}/my-state/{key}``."""

    value: dict[str, Any]


class ProjectStateItem(BaseModel):
    """One of the caller's own values in a project; ``value`` is null when unset."""

    key: str
    value: dict[str, Any] | None = None
    updated_at: datetime | None = None


class ProjectStateList(BaseModel):
    items: list[ProjectStateItem] = Field(default_factory=list)


# Engine rule ids are snake_case (``impute_numeric``, ``pca_many_variables``).
RECOMMENDATION_RULE_PATTERN = r"^[a-z0-9_]{1,64}$"


class RecommendationDismissalCreate(BaseModel):
    """Request body for ``POST /pipeline-specs/{id}/recommendation-dismissals``."""

    rule: str = Field(pattern=RECOMMENDATION_RULE_PATTERN)


class RecommendationDismissalsResponse(BaseModel):
    """The caller's dismissed recommendation rules for one spec family.

    Scoped to the family's current data source: ``data_source_id`` is
    ``None`` (and ``rules`` empty) when the spec has no dataset yet.
    """

    spec_family_id: str
    data_source_id: str | None = None
    rules: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- runs


class RunCreate(BaseModel):
    """Request body for ``POST /api/v1/experiments/{id}/runs``.

    Exactly one input source must be provided — ``sklearn_dataset`` (a tiny
    built-in sklearn frame, handy for tutorials and tests) or ``data_inline``
    (a list of row dicts). S3 / CSV uploads will be added alongside the data
    sources router.
    """

    plan: str = Field(
        default="setup",
        description="One of: setup | create | compare.",
    )
    model_id: str | None = Field(
        default=None,
        description="Required when plan='create'; model id (e.g. 'lr'; see GET /describe/models).",
    )
    plan_params: dict = Field(default_factory=dict)

    sklearn_dataset: str | None = None
    data_inline: list[dict] | None = None
    data_source_id: str | None = Field(
        default=None,
        description="UUID of a DataSource (csv_upload) registered in the workspace.",
    )
    target: str | None = Field(
        default=None,
        description=(
            "Target column override. Required when the data source doesn't embed "
            "one (e.g. CSV uploads)."
        ),
    )
    compute_agent_id: str | None = Field(
        default=None,
        max_length=36,
        description=(
            "Train on this compute agent of the workspace instead of the mymlflow server "
            "(see GET /workspaces/{id}/compute-agents). 409 compute_agent_offline when it is not online."
        ),
    )
    sample: dict | None = Field(
        default=None,
        description=(
            "Training sample of a large data source (one with a partitioned copy, see "
            "POST /data-sources/{id}/scale/materialize): {rows, strategy: auto | random | "
            "stratified | time_recent | time_ordered, time_column, seed}. Model search runs on "
            "the sample; algorithms that can learn from every row are refit on the whole data "
            "with POST /runs/{id}/trials/{trial_id}/full-fit."
        ),
    )

    compute_pool_id: str | None = Field(
        default=None,
        max_length=36,
        description=(
            "Train the trials on this compute pool (nodes the platform launches on Kubernetes, see "
            "GET /workspaces/{id}/compute/pools). The pool must take automl work."
        ),
    )


class RunResponse(BaseModel):
    id: str
    experiment_id: str
    project_id: str | None = None
    workspace_id: str | None = None
    status: str
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: float | None
    error: str | None
    #: Stable code + params for ``error`` (``runs/failure_codes.py``); the web localizes them.
    error_code: str | None = None
    error_params: dict = {}
    leaderboard: list[dict] | dict | None
    metrics_summary: dict | None
    snapshot: dict | None
    created_at: datetime
    created_by: str
    pipeline_spec_id: str | None = None
    pipeline_spec_version: int | None = None
    #: Metric the trials were ranked by (additive; ``None`` for runs finished before
    #: it was recorded, or when no metric applied).
    ranked_by: str | None = None
    #: ``"code"`` for a run logged from the user's own code; ``None`` for AutoML runs.
    source: str | None = None
    #: Name given by the code that logged the run (``source == "code"`` only).
    tracking_name: str | None = None


class ProjectRunItem(BaseModel):
    """One row of the project-wide runs list (``GET /projects/{id}/runs``)."""

    id: str
    experiment_id: str
    project_id: str | None = None
    project_name: str | None = None
    experiment_name: str | None = None
    status: str
    pipeline_spec_id: str | None = None
    pipeline_name: str | None = None
    #: Version of the pipeline this run trained (additive).
    pipeline_spec_version: int | None = None
    best_model_id: str | None = None
    best_model_name: str | None = None
    primary_metric: str | None = None
    primary_metric_value: float | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_ms: float | None = None
    created_at: datetime
    #: ``"code"`` for a run logged from the user's own code; ``None`` for AutoML runs.
    source: str | None = None
    tracking_name: str | None = None


class ProjectRunListResponse(BaseModel):
    items: list[ProjectRunItem]
    total: int
    limit: int
    offset: int


class EventResponse(BaseModel):
    id: str
    run_id: str
    kind: str
    message: str | None
    payload: dict | None
    duration_ms: float | None
    emitted_at: datetime


# ---------------------------------------------------------------- setup/bootstrap


class SetupStatusResponse(BaseModel):
    is_bootstrapped: bool
    user_count: int
    workspace_count: int
