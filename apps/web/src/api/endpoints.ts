/**
 * Typed API methods. One function per route the UI uses.
 *
 * Keep call sites small — TanStack Query wraps these.
 */

import type {
  DashboardDetail,
  DashboardList,
  DashboardRender,
  DashboardShareCreated,
  DashboardShareRow,
  DashboardSpec,
  DashboardVersionRow,
  RenderFilters,
} from '@/api/dashboardTypes';
import type { ExplanationError, ExplanationInfo, ExplanationItem } from '@/api/rai';
import type { TrialImpact } from '@/components/impact/impactMath';
import type { TrialGains } from '@/components/gains/gainsTypes';
import type { AskSchema, AskTurn } from './askTypes';
import type {
  ApplyToTargetResult,
  DeployTarget,
  DeployTargetCreateBody,
  DeployTargetList,
  DeployTargetTestResult,
  EdgeExportPreview,
  EdgeQuantization,
  ExternalModelRef,
  GpuPool,
  GpuPoolBody,
  GpuPoolList,
  ServingRuntimeLlm,
  TargetDeployBody,
  TargetDeployment,
  TargetDeploymentCreated,
  TargetDeploymentList,
  TargetRevisionBody,
  TargetScalingBody,
} from './types';
import type {
  DeploymentHealth,
  PredDestinationBody,
  PredSink,
  PredSinkBody,
  PredSinkDestination,
  PredSinkListItem,
  PredSinkLimits,
  PredSinkRows,
  PredWriteBack,
} from './predSinkTypes';
import type { CollabComment, CollabStatus, CollabTicket } from './types';
import type {
  ComputeCluster,
  ComputeClusterCheck,
  ComputeClusterCreate,
  ComputeOverview,
  ComputePool,
  ComputePoolNode,
  ComputePoolWrite,
  ComputeQueueItem,
  ComputeUsage,
  ProjectComputeQuota,
  ProjectComputeQuotaWrite,
} from './types';
import type {
  QueryColumn,
  QueryParamDef,
  QueryResult,
  QueryRunBody,
  QuerySchema,
  QuerySource,
  QuerySpec,
  SavedQuery,
  SavedQueryCreate,
  SavedQueryVersion,
} from './queryTypes';
import type {
  ExtractJob,
  ExtractOptions,
  ExtractSpecInput,
  ReviewProgress,
  ReviewQueue,
} from './extractTypes';
import type {
  Recommender,
  RecommenderCreate,
  RecommenderUpdate,
  CatalogItem,
  CatalogSummary,
  RecommendResult,
  SimilarResult,
} from '@/components/recsys/recsysTypes';
import type {
  DecisionRequest,
  DecisionResult,
  GroupsPreview,
  CustomAttribute,
  DecisionState,
  FairnessCheckRow,
  FairnessMonitorRequest,
  FairnessMonitorState,
} from '@/components/fairness/fairnessDecisionTypes';
import type {
  FairnessAnalysis,
  FairnessRequest,
  FairnessState,
} from '@/components/fairness/fairnessTypes';
import type { UpliftOptions, UpliftRequest, UpliftResult } from '@/components/uplift/upliftTypes';
import type {
  FeatureLineage,
  FeatureLookup,
  FeatureLookupInput,
  FeatureMaterialization,
  FeatureStatsResponse,
  FeatureView,
  FeatureViewCreate,
  FeatureViewCreated,
  FeatureViewPatch,
  MaterializeResult,
  OnlineResponse,
  TrainingSet,
  TrainingSetBody,
  TrainingSetPreview,
} from '@/components/featstore/featstoreTypes';
import { api } from './client';
import type {
  AgencyClient,
  AgencyOverview,
  AgencyProfile,
  ClientBody,
  ClientLink,
  ClientLinkCreated,
  ClientUsage,
  ShareCreateBody,
  ShareCreated,
  ShareList,
  ShareOptions,
  PublicForm,
  PublicFormCreated,
  PublicFormPatch,
  PublicFormState,
  SharePreview,
  ApiKeyCreateRequest,
  ApiKeyCreateResponse,
  ApiKeyRead,
  AuditExportParams,
  SsoConfig,
  SsoConfigWrite,
  SsoDiscover,
  WorkspaceApiKeyRead,
  AuditLogFilters,
  AuditLogRead,
  BatchJob,
  BillingOverview,
  ComputeAgent,
  ComputeAgentCreated,
  BootstrapRequest,
  DataSource,
  Deployment,
  DeploySuggestion,
  ModelIdentity,
  DeploymentEndpoint,
  SheetsKit,
  ExternalDeployment,
  ExternalDeploymentWithKey,
  DriftAlert,
  DriftAlertList,
  DriftAlertStatus,
  DriftCheckResult,
  DriftReportCreate,
  DriftReportRead,
  DriftSettings,
  DriftSettingsUpdate,
  EnsembleCreate,
  EnsembleOptions,
  RetrainDecisionList,
  RetrainSettings,
  Challenger,
  ChallengerComparison,
  ChallengerList,
  ChallengerMode,
  ChallengerPromoteResult,
  ComplianceState,
  AiRole,
  OptOutState,
  ComplianceCard,
  ComplianceText,
  RecordKeepingSettings,
  RiskAnswer,
  RiskQuestionnaire,
  RiskResult,
  ApprovalSettings,
  DeploymentValidation,
  FindingSeverity,
  ModelValidation,
  ValidationDecision,
  ValidationFinding,
  ModelValidationSettings,
  ValidationState,
  BatchDefinition,
  HoldoutEvaluation,
  ModelApproval,
  ModelApprovalState,
  PublicStatus,
  StatusIncident,
  StatusIncidentInput,
  StatusIncidentState,
  RetrainSettingsUpdate,
  Experiment,
  ExperimentCreate,
  InviteRequest,
  OwnershipImpact,
  OwnershipProposeBody,
  OwnershipTransfer,
  WorkspaceOwnership,
  LLMConsultationRead,
  LLMProviderSettingRead,
  LLMProviderSettingWrite,
  LoginRequest,
  AuthConfig,
  DemoSession,
  NotificationPrefs,
  NotificationPrefsResponse,
  SignupRequest,
  MemberRead,
  CustomRole,
  CustomRoleWrite,
  GroupMapping,
  GroupMappings,
  LoginMfaRequest,
  MfaConfirmResult,
  MfaStatus,
  MyPermissions,
  PermissionCatalogue,
  SamlConfig,
  SamlConfigWrite,
  SamlMetadataResult,
  SamlServiceProvider,
  ScimTokenCreated,
  ScimTokenList,
  SecurityPolicy,
  TotpSetup,
  WebauthnOptions,
  MetricCard,
  ModelCard,
  PatchRoleRequest,
  Pipeline,
  PipelineNode,
  PipelineFromTemplateRequest,
  PipelineSpecCloneRequest,
  PipelineSpecCreate,
  PipelineSpecDiff,
  PipelineSpecRead,
  PipelineSpecUpdate,
  PipelineSpecValidateResponse,
  PipelineStepPreviewRequest,
  PipelineStepPreviewResponse,
  PipelineTemplate,
  PlotEnvelope,
  Project,
  ProjectAccess,
  ProjectMember,
  ProjectMembers,
  ProjectRole,
  CommentList,
  CommentRead,
  CommentTargetType,
  RecommendationDismissals,
  RecommendationResponse,
  Run,
  RunCreate,
  RunEvent,
  SetupParamSchema,
  SetupStatus,
  StepCard,
  TaskType,
  TestConnectionResponse,
  TokenPair,
  AlertRule,
  Analysis,
  AnalysisKind,
  AnalysisResult,
  AnalysisRunRecord,
  AnalysisRunResponse,
  ApprovalWorkflow,
  AutoRefreshBody,
  AutoRefreshState,
  Connection,
  Dataset,
  GitRepository,
  LineageEdge,
  MetricPoint,
  Notebook,
  RefreshSummary,
  NotebookSessionRow,
  NotebookSessionStart,
  NotebookContent,
  NotebookDataSample,
  NotebookSaved,
  PublishResult,
  QueueRow,
  RegisteredModel,
  RegisteredModelVersion,
  Secret,
  Trial,
  TrialKind,
  TrialRecipe,
  SignupPending,
  User,
  WorkerRow,
  Workspace,
  ProjectRunList,
  TrackingCompare,
  TrackingPoint,
  TrackingRun,
  PredLink,
  PredPreview,
  PredRecipient,
  DriverDigest,
  DriverDigestInput,
  DriversConfig,
  DriversResult,
  DriversSchema,
  PredRun,
  PredSchedule,
  ActionCatalog,
  ActionDelivery,
  ActionDestination,
  ActionDestinationInput,
  ActionRule,
  ActionRuleInput,
  ActionTestResult,
  PredScheduleInput,
  AutoFeJob,
  HpoAnalysis,
  HpoDefaults,
  HpoOptions,
  HpoSpec,
  HpoStudy,
  HpoTrial,
  AutoFeKept,
  PipelineSpecStep,
  AutoFeLimitsRead,
  AutoFeStart,
  ModelSelection,
  EvidencePack,
  EvidencePackCreate,
  EvidenceVerifyResult,
} from './types';

// ───────────────────────────── setup

export const setupApi = {
  status: () => api.get<SetupStatus>('/setup/status').then((r) => r.data),
  bootstrap: (body: BootstrapRequest) =>
    api.post<TokenPair>('/setup/bootstrap', body).then((r) => r.data),
};

// ───────────────────────────── auth

export const authApi = {
  login: (body: LoginRequest) => api.post<TokenPair>('/auth/login', body).then((r) => r.data),
  config: () => api.get<AuthConfig>('/auth/config').then((r) => r.data),
  /** Start a temporary demo; the caller accepted the terms shown next to the button. */
  startDemo: () =>
    api.post<DemoSession>('/auth/demo', { accept_terms: true }).then((r) => r.data),
  signup: (body: SignupRequest) =>
    api.post<TokenPair | SignupPending>('/auth/signup', body).then((r) => r.data),
  /** Redeem an emailed verification link (needs the account's own session). */
  verifyEmail: (token: string) =>
    api.post<{ verified: boolean }>('/auth/verify-email', { token }).then((r) => r.data),
  resendVerification: () =>
    api.post<{ detail: string }>('/auth/resend-verification').then((r) => r.data),
  refresh: (refresh_token: string) =>
    api.post<TokenPair>('/auth/refresh', { refresh_token }).then((r) => r.data),
  /** Revoke a refresh token server-side (the access token expires on its own). */
  logout: (refresh_token: string) =>
    api.post<void>('/auth/logout', { refresh_token }, { timeout: 5_000 }).then((r) => r.data),
  /** Revoke like /auth/logout; `redirect_url` is the SAML IdP's logout page when the session came from one. */
  logoutSso: (refresh_token: string) =>
    api
      .post<{ redirect_url: string | null }>('/auth/logout/sso', { refresh_token }, { timeout: 5_000 })
      .then((r) => r.data),
  me: () => api.get<User>('/auth/me').then((r) => r.data),
  updateProfile: (body: { display_name: string | null }) =>
    api.patch<User>('/auth/me', body).then((r) => r.data),
  changePassword: (body: {
    current_password: string;
    new_password: string;
    refresh_token: string | null;
  }) => api.post<void>('/auth/change-password', body).then((r) => r.data),
  exportData: () =>
    api.get<Blob>('/auth/me/export', { responseType: 'blob' }).then((r) => r.data),
  forgotPassword: (email: string) =>
    api.post<{ detail: string }>('/auth/forgot-password', { email }).then((r) => r.data),
  resetPassword: (body: { token: string; new_password: string }) =>
    api.post<void>('/auth/reset-password', body).then((r) => r.data),
  getNotificationPrefs: () =>
    api.get<NotificationPrefsResponse>('/auth/me/notifications').then((r) => r.data),
  setNotificationPrefs: (body: NotificationPrefs) =>
    api.put<NotificationPrefsResponse>('/auth/me/notifications', body).then((r) => r.data),
  deleteAccount: (confirm_email: string) =>
    api.delete<void>('/auth/me', { data: { confirm_email } }).then((r) => r.data),
};

// ───────────────────────────── workspaces

export const workspacesApi = {
  list: () => api.get<Workspace[]>('/workspaces').then((r) => r.data),
  get: (id: string) => api.get<Workspace>(`/workspaces/${id}`).then((r) => r.data),
  create: (body: { name: string; description?: string }) =>
    api.post<Workspace>('/workspaces', body).then((r) => r.data),
  update: (id: string, body: { name?: string; description?: string | null }) =>
    api.patch<Workspace>(`/workspaces/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/workspaces/${id}`).then((r) => r.data),
};

// ───────────────────────────── workspace ownership transfer

export const ownershipApi = {
  get: (wsId: string) =>
    api.get<WorkspaceOwnership>(`/workspaces/${wsId}/ownership`).then((r) => r.data),
  impact: (wsId: string) =>
    api.get<OwnershipImpact>(`/workspaces/${wsId}/ownership/impact`).then((r) => r.data),
  propose: (wsId: string, body: OwnershipProposeBody) =>
    api.post<OwnershipTransfer>(`/workspaces/${wsId}/ownership/transfers`, body).then((r) => r.data),
  history: (wsId: string) =>
    api.get<OwnershipTransfer[]>(`/workspaces/${wsId}/ownership/transfers`).then((r) => r.data),
  cancel: (wsId: string, transferId: string) =>
    api.delete<void>(`/workspaces/${wsId}/ownership/transfers/${transferId}`).then((r) => r.data),
  recover: (wsId: string, body: { user_id: string; reason: string }) =>
    api.post<WorkspaceOwnership>(`/workspaces/${wsId}/ownership/recover`, body).then((r) => r.data),
  incoming: () => api.get<OwnershipTransfer[]>('/workspace-transfers').then((r) => r.data),
  read: (id: string) => api.get<OwnershipTransfer>(`/workspace-transfers/${id}`).then((r) => r.data),
  accept: (id: string) =>
    api.post<OwnershipTransfer>(`/workspace-transfers/${id}/accept`).then((r) => r.data),
  decline: (id: string) =>
    api.post<OwnershipTransfer>(`/workspace-transfers/${id}/decline`).then((r) => r.data),
};

// ───────────────────────────── projects

export const projectsApi = {
  /** `clientId`: only that client's projects; `'none'` = projects without a client. */
  list: (workspace_id: string, clientId?: string) =>
    api
      .get<Project[]>(`/workspaces/${workspace_id}/projects`, {
        params: clientId ? { client_id: clientId } : undefined,
      })
      .then((r) => r.data),
  get: (workspace_id: string, project_id: string) =>
    api
      .get<Project>(`/workspaces/${workspace_id}/projects/${project_id}`)
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: { name: string; description?: string; tags?: string[]; client_id?: string | null },
  ) =>
    api
      .post<Project>(`/workspaces/${workspace_id}/projects`, body)
      .then((r) => r.data),
  update: (
    workspace_id: string,
    project_id: string,
    body: { name?: string; description?: string | null; client_id?: string | null },
  ) =>
    api
      .patch<Project>(`/workspaces/${workspace_id}/projects/${project_id}`, body)
      .then((r) => r.data),
  remove: (workspace_id: string, project_id: string) =>
    api
      .delete<void>(`/workspaces/${workspace_id}/projects/${project_id}`)
      .then((r) => r.data),
};

// ───────────────────────────── project roles

export const projectMembersApi = {
  access: (project_id: string) =>
    api.get<ProjectAccess>(`/projects/${project_id}/access`).then((r) => r.data),
  list: (project_id: string) =>
    api.get<ProjectMembers>(`/projects/${project_id}/members`).then((r) => r.data),
  grant: (project_id: string, body: { user_id: string; role: ProjectRole }) =>
    api.post<ProjectMember>(`/projects/${project_id}/members`, body).then((r) => r.data),
  change: (project_id: string, user_id: string, role: ProjectRole) =>
    api
      .patch<ProjectMember>(`/projects/${project_id}/members/${user_id}`, { role })
      .then((r) => r.data),
  remove: (project_id: string, user_id: string) =>
    api.delete<void>(`/projects/${project_id}/members/${user_id}`).then((r) => r.data),
};

// ───────────────────────────── comments (experiments, pipeline specs, runs)

const COMMENT_BASE: Record<CommentTargetType, string> = {
  experiment: 'experiments',
  pipeline_spec: 'pipeline-specs',
  run: 'runs',
  registered_model: 'registered-models',
  deployment: 'deployments',
  dashboard: 'dashboards',
};

export const commentsApi = {
  list: (target: CommentTargetType, target_id: string) =>
    api
      .get<CommentList>(`/${COMMENT_BASE[target]}/${target_id}/comments`, {
        params: { limit: 200 },
      })
      .then((r) => r.data),
  create: (target: CommentTargetType, target_id: string, body: string) =>
    api
      .post<CommentRead>(`/${COMMENT_BASE[target]}/${target_id}/comments`, { body })
      .then((r) => r.data),
  update: (comment_id: string, body: string) =>
    api.patch<CommentRead>(`/comments/${comment_id}`, { body }).then((r) => r.data),
  remove: (comment_id: string) =>
    api.delete<void>(`/comments/${comment_id}`).then((r) => r.data),
};

// ───────────────────────────── experiments

export const experimentsApi = {
  list: (project_id: string) =>
    api.get<Experiment[]>(`/projects/${project_id}/experiments`).then((r) => r.data),
  get: (project_id: string, experiment_id: string) =>
    api
      .get<Experiment>(`/projects/${project_id}/experiments/${experiment_id}`)
      .then((r) => r.data),
  create: (project_id: string, body: ExperimentCreate) =>
    api
      .post<Experiment>(`/projects/${project_id}/experiments`, body)
      .then((r) => r.data),
  remove: (project_id: string, experiment_id: string) =>
    api
      .delete<void>(`/projects/${project_id}/experiments/${experiment_id}`)
      .then((r) => r.data),
};

// ───────────────────────────── engine introspection (drives dynamic form + dropdowns)

export const describeApi = {
  setupParams: (task: TaskType) =>
    api
      .get<SetupParamSchema>('/describe/setup-params', { params: { task } })
      .then((r) => r.data),
  models: (task: TaskType) =>
    api.get<ModelCard[]>('/describe/models', { params: { task } }).then((r) => r.data),
  model: (task: TaskType, id: string) =>
    api
      .get<ModelCard>(`/describe/models/${encodeURIComponent(id)}`, { params: { task } })
      .then((r) => r.data),
  metrics: (task: TaskType) =>
    api.get<MetricCard[]>('/describe/metrics', { params: { task } }).then((r) => r.data),
};

// ───────────────────────────── runs

/** Export formats served by `GET /runs/{id}/trials/{id}/export/{format}`. */
export type TrialExportFormat =
  | 'python_script'
  | 'notebook'
  | 'training_notebook'
  | 'joblib'
  | 'pickle'
  | 'onnx'
  | 'mlflow'
  | 'bundle'
  | 'kit';

/** Answer of `GET .../export/onnx/support`. */
export interface OnnxSupport {
  supported: boolean;
  /** Error code naming the reason when not supported (`onnx_step_unsupported` ...). */
  code: string | null;
  params: Record<string, unknown>;
}

/** Deployment-kit targets accepted by `export/kit?target=`. */
export type KitTarget =
  | 'docker'
  | 'aws-ecs'
  | 'aws-sagemaker'
  | 'azure-containerapps'
  | 'gcp-cloudrun'
  | 'kubernetes';

/** Relative API path (with query) of a deployment kit download. */
export const trialKitPath = (run_id: string, trial_id: string, target: KitTarget): string =>
  `${trialExportPath(run_id, trial_id, 'kit')}?target=${encodeURIComponent(target)}`;

/** Relative API path of a trial's export (the portable model bundle is `bundle`). */
export const trialExportPath = (
  run_id: string,
  trial_id: string,
  format: TrialExportFormat,
): string =>
  `/runs/${encodeURIComponent(run_id)}/trials/${encodeURIComponent(trial_id)}/export/${format}`;

/**
 * Fetch `path` through axios (so the bearer interceptor applies — a plain
 * `<a href download>` would skip it) and hand the blob to a click-once anchor.
 */
const edgeExportPath = (run_id: string, trial_id: string): string =>
  `/runs/${encodeURIComponent(run_id)}/trials/${encodeURIComponent(trial_id)}/edge-export`;

async function downloadBlob(path: string, filename: string): Promise<void> {
  const r = await api.get<Blob>(path, { responseType: 'blob' });
  const blob = r.data instanceof Blob ? r.data : new Blob([r.data]);
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export const trackingApi = {
  get: (run_id: string) => api.get<TrackingRun>(`/tracking/runs/${run_id}`).then((r) => r.data),
  metrics: (run_id: string, max_points = 500) =>
    api
      .get<{ metrics: Record<string, TrackingPoint[]> }>(`/tracking/runs/${run_id}/metrics`, {
        params: { max_points },
      })
      .then((r) => r.data.metrics),
  compare: (run_ids: string[]) =>
    api
      .get<TrackingCompare>('/tracking/compare', {
        params: { run_id: run_ids },
        paramsSerializer: { indexes: null },
      })
      .then((r) => r.data),
  /** Same-origin download link of a file (the session cookie / token is sent by `downloadFile`). */
  downloadFile: (run_id: string, name: string) =>
    api
      .get<Blob>(`/tracking/runs/${run_id}/files/${name.split('/').map(encodeURIComponent).join('/')}`, {
        responseType: 'blob',
      })
      .then((r) => r.data),
  registerModel: (
    run_id: string,
    body: { file: string; name: string; description?: string; input_columns?: string[] },
  ) => api.post<Pipeline>(`/tracking/runs/${run_id}/models`, body).then((r) => r.data),
};

export const runsApi = {
  listForProject: (
    project_id: string,
    params: { limit?: number; offset?: number; status?: string; q?: string } = {},
  ) =>
    api
      .get<ProjectRunList>(`/projects/${project_id}/runs`, { params })
      .then((r) => r.data),
  /** Runs of every project of the workspace the caller can read. */
  listForWorkspace: (
    ws_id: string,
    params: { limit?: number; offset?: number; status?: string; q?: string; project_id?: string } = {},
  ) =>
    api
      .get<ProjectRunList>(`/workspaces/${ws_id}/runs`, { params })
      .then((r) => r.data),
  listForExperiment: (experiment_id: string) =>
    api.get<Run[]>(`/experiments/${experiment_id}/runs`).then((r) => r.data),
  submit: (experiment_id: string, body: RunCreate) =>
    api.post<Run>(`/experiments/${experiment_id}/runs`, body).then((r) => r.data),
  get: (run_id: string) => api.get<Run>(`/runs/${run_id}`).then((r) => r.data),
  events: (
    run_id: string,
    opts?: { after_id?: string; limit?: number; tail?: boolean },
  ) =>
    api
      .get<RunEvent[]>(`/runs/${run_id}/events`, { params: opts })
      .then((r) => r.data),
  cancel: (run_id: string) => api.post<Run>(`/runs/${run_id}/cancel`).then((r) => r.data),
  wait: (run_id: string, timeout_s = 30) =>
    api
      .post<Run>(`/runs/${run_id}/wait`, null, { params: { timeout_s } })
      .then((r) => r.data),
  promote: (run_id: string, body: { name: string; description?: string; tags?: string[] }) =>
    api.post<Pipeline>(`/runs/${run_id}/promote`, body).then((r) => r.data),
  trials: (run_id: string) =>
    api
      .get<{
        run_id: string;
        items: Array<{
          id: string;
          run_id: string | null;
          model_id: string;
          name: string | null;
          rank: number | null;
          metrics: Record<string, number>;
          is_best: boolean;
          is_baseline?: boolean;
          status: 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';
          started_at: string | null;
          finished_at: string | null;
          duration_ms: number | null;
          error: string | null;
          fitted_pipeline_id: string | null;
          has_artifact: boolean;
          size_bytes: number | null;
          kind: TrialKind;
          parent_trial_ids: string[];
          created_at: string | null;
        }>;
      }>(`/runs/${run_id}/trials`)
      .then((r) => r.data),
  trial: (run_id: string, trial_id: string) =>
    api
      .get<{
        id: string;
        run_id: string;
        workspace_id: string;
        model_id: string;
        rank: number | null;
        metrics: Record<string, number>;
        is_best: boolean;
        fitted_pipeline_id: string | null;
        params: Record<string, unknown>;
        pipeline_steps: Array<{
          index: number;
          name: string;
          class: string;
          module: string;
          params: Record<string, unknown>;
          is_estimator: boolean;
        }>;
        pipeline_tree: PipelineNode | null;
        available_plots: string[];
        task: string | null;
        run_snapshot: Record<string, unknown>;
        notes: string | null;
        input_schema: {
          columns: Array<{ name: string; dtype: string }>;
          sample_row: Record<string, unknown>;
          target: string | null;
        } | null;
        stored_path: string | null;
        sha256: string | null;
        size_bytes: number | null;
        has_artifact: boolean;
        kind: TrialKind;
        is_baseline?: boolean;
        parent_trial_ids: string[];
        created_at: string | null;
        recipe?: TrialRecipe | null;
      }>(`/runs/${run_id}/trials/${trial_id}`)
      .then((r) => r.data),
  trialDownload: (run_id: string, trial_id: string, filename: string): Promise<void> =>
    downloadBlob(`/runs/${run_id}/trials/${trial_id}/download`, filename),
  /**
   * Download one of the six export formats served by
   * `GET /runs/{id}/trials/{id}/export/{format}`.
   *
   * A 422 here is a real answer, not a bug: `onnx` refuses model families
   * with no converter and `notebook` refuses a server without the
   * `notebook` extra. Callers should surface `errorMessage(err)` verbatim
   * — the backend's detail string names the missing package.
   */
  trialExport: (
    run_id: string,
    trial_id: string,
    format: TrialExportFormat,
    filename: string,
  ): Promise<void> =>
    downloadBlob(trialExportPath(run_id, trial_id, format), filename),
  /**
   * Whether the trial can be downloaded as ONNX (cheap check, nothing is
   * converted). When not, `code` + `params` explain why in both languages
   * (`errors:codes.*`).
   */
  trialOnnxSupport: (run_id: string, trial_id: string): Promise<OnnxSupport> =>
    api
      .get<OnnxSupport>(`${trialExportPath(run_id, trial_id, 'onnx')}/support`)
      .then((r) => r.data),
  /** Download a deployment kit (zip) for one platform target. */
  trialKit: (
    run_id: string,
    trial_id: string,
    target: KitTarget,
    filename: string,
  ): Promise<void> => downloadBlob(trialKitPath(run_id, trial_id, target), filename),
  /** Size and agreement of a quantized ONNX bundle, nothing is downloaded. */
  edgeExportPreview: (run_id: string, trial_id: string, quantization: EdgeQuantization) =>
    api
      .get<EdgeExportPreview>(`${edgeExportPath(run_id, trial_id)}/preview`, { params: { quantization } })
      .then((r) => r.data),
  edgeExport: (
    run_id: string,
    trial_id: string,
    opts: { quantization: EdgeQuantization; ort_format: boolean; accept_mismatch: boolean },
    filename: string,
  ): Promise<void> =>
    downloadBlob(
      `${edgeExportPath(run_id, trial_id)}?quantization=${opts.quantization}&ort_format=${opts.ort_format}&accept_mismatch=${opts.accept_mismatch}`,
      filename,
    ),
  trialPlot: (run_id: string, trial_id: string, kind: string) =>
    api
      .get<PlotEnvelope>(
        `/runs/${encodeURIComponent(run_id)}/trials/${encodeURIComponent(trial_id)}/plots/${encodeURIComponent(kind)}`,
      )
      .then((r) => r.data),
  promoteSuggestion: (run_id: string, trial_id: string) =>
    api
      .get<DeploySuggestion>(`/runs/${run_id}/trials/${trial_id}/promote-suggestion`)
      .then((r) => r.data),
  trialPromote: (
    run_id: string,
    trial_id: string,
    body: { name: string; description?: string; tags?: string[] },
  ) =>
    api
      .post<Pipeline>(`/runs/${run_id}/trials/${trial_id}/promote`, body)
      .then((r) => r.data),
  trialUnpromote: (run_id: string, trial_id: string) =>
    api
      .delete<void>(`/runs/${run_id}/trials/${trial_id}/promote`)
      .then((r) => r.data),
  trialTune: (
    run_id: string,
    trial_id: string,
    body: {
      n_iter?: number;
      optimize?: string;
      fold?: number;
    },
  ) =>
    api
      .post<{
        action: string;
        run_id: string;
        source_trial_id: string;
        status: string;
      }>(`/runs/${run_id}/trials/${trial_id}/tune`, body)
      .then((r) => r.data),
  trialEnsemble: (
    run_id: string,
    trial_id: string,
    body: {
      method: 'Bagging' | 'Boosting';
      n_estimators?: number;
      fold?: number;
    },
  ) =>
    api
      .post<{
        action: string;
        run_id: string;
        source_trial_id: string;
        status: string;
      }>(`/runs/${run_id}/trials/${trial_id}/ensemble`, body)
      .then((r) => r.data),
  /** Calibrate a classifier's probabilities as a new trial of the same run. */
  trialCalibrate: (run_id: string, trial_id: string, body: { method: 'sigmoid' | 'isotonic' }) =>
    api
      .post<{
        action: string;
        run_id: string;
        source_trial_id: string;
        status: string;
      }>(`/runs/${run_id}/trials/${trial_id}/calibrate`, body)
      .then((r) => r.data),
  /** Blend / Stack options for the results screen (eligibility per trial). */
  ensembleOptions: (run_id: string) =>
    api
      .get<EnsembleOptions>(`/runs/${encodeURIComponent(run_id)}/ensembles/options`)
      .then((r) => r.data),
  /**
   * Queue a Blend / Stack ensemble as a new trial of the same run. Returns the
   * queued trial; poll `trials` to see it run. 422 = invalid selection.
   */
  createEnsemble: (run_id: string, body: EnsembleCreate) =>
    api
      .post<{
        id: string;
        name: string | null;
        model_id: string;
        status: string;
        kind: TrialKind;
        parent_trial_ids: string[];
      }>(`/runs/${encodeURIComponent(run_id)}/ensembles`, body)
      .then((r) => r.data),
  trialPatch: (
    run_id: string,
    trial_id: string,
    body: { notes?: string | null },
  ) =>
    api
      .patch<{ id: string; notes: string | null }>(
        `/runs/${run_id}/trials/${trial_id}`,
        body,
      )
      .then((r) => r.data),
  trialPredict: (
    run_id: string,
    trial_id: string,
    body: { rows: Record<string, unknown>[] },
  ) =>
    api
      .post<{
        predictions: (string | number | boolean | null)[];
        probabilities?: number[][];
        classes?: (string | number | boolean | null)[];
        scores?: number[];
      }>(`/runs/${run_id}/trials/${trial_id}/predict`, body)
      .then((r) => r.data),
  trialCv: (run_id: string, trial_id: string, folds = 5) =>
    api
      .get<{
        task: string;
        folds: number;
        scoring: string[];
        rows: Array<{ fold: number } & Record<string, number>>;
        summary: Record<
          string,
          { mean: number; std: number; min: number; max: number }
        >;
      }>(`/runs/${run_id}/trials/${trial_id}/cv`, { params: { folds } })
      .then((r) => r.data),
  upliftOptions: (run_id: string) =>
    api.get<UpliftOptions>(`/runs/${run_id}/uplift`).then((r) => r.data),
  runUplift: (run_id: string, body: UpliftRequest) =>
    api.post<UpliftResult>(`/runs/${run_id}/uplift`, body).then((r) => r.data),
  trialFairness: (run_id: string, trial_id: string) =>
    api.get<FairnessState>(`/runs/${run_id}/trials/${trial_id}/fairness`).then((r) => r.data),
  runFairness: (run_id: string, trial_id: string, body: FairnessRequest) =>
    api.post<FairnessAnalysis>(`/runs/${run_id}/trials/${trial_id}/fairness`, body).then((r) => r.data),
  trialFairnessDecision: (run_id: string, trial_id: string) =>
    api
      .get<DecisionState>(`/runs/${run_id}/trials/${trial_id}/fairness/decision`)
      .then((r) => r.data),
  previewFairnessGroups: (
    run_id: string,
    trial_id: string,
    body: { custom_groups: CustomAttribute[]; test_only?: DecisionRequest['test_only'] },
  ) =>
    api
      .post<GroupsPreview>(`/runs/${run_id}/trials/${trial_id}/fairness/groups-preview`, body)
      .then((r) => r.data),
  runFairnessDecision: (run_id: string, trial_id: string, body: DecisionRequest) =>
    api
      .post<DecisionResult>(`/runs/${run_id}/trials/${trial_id}/fairness/decision`, body)
      .then((r) => r.data),
  trialImpact: (run_id: string, trial_id: string, positive_class?: string) =>
    api
      .get<TrialImpact>(`/runs/${run_id}/trials/${trial_id}/impact`, {
        params: positive_class ? { positive_class } : undefined,
      })
      .then((r) => r.data),
  /** Gains, lift and calibration of a classifier on its holdout, by tenth of the rows. */
  trialGains: (run_id: string, trial_id: string, positive_class?: string) =>
    api
      .get<TrialGains>(`/runs/${run_id}/trials/${trial_id}/gains`, {
        params: positive_class ? { positive_class } : undefined,
      })
      .then((r) => r.data),
  trialCohorts: (run_id: string, trial_id: string, column: string) =>
    api
      .get<{
        task: string;
        column: string | null;
        rows: Array<{
          value: string;
          n: number;
          metrics: Record<string, number>;
        }>;
        available_columns: string[];
      }>(`/runs/${run_id}/trials/${trial_id}/cohorts`, {
        params: column ? { column } : undefined,
      })
      .then((r) => r.data),
};

// ─────────────────────── Phase 0-v2 trial-centric read API
//
// Trials are owned by Runs directly (``Trial.run_id``). The
// ``runsApi.trials(...)`` route is the primary list surface. These
// endpoints exist for cross-experiment views + direct deep-linking.

export const trialsApi = {
  /** Every Trial in an Experiment, optionally narrowed by kind or run. */
  forExperiment: (
    experiment_id: string,
    opts?: { kind?: TrialKind; run_id?: string; limit?: number },
  ) =>
    api
      .get<{ experiment_id: string; items: Trial[] }>(
        `/experiments/${experiment_id}/trials`,
        { params: opts },
      )
      .then((r) => r.data),

  /** Fetch one Trial by id — no Run umbrella required. */
  get: (trial_id: string) =>
    api.get<Trial>(`/trials/${trial_id}`).then((r) => r.data),

  /** Update user-editable fields (``name``, ``notes``). */
  patch: (trial_id: string, body: { name?: string | null; notes?: string | null }) =>
    api.patch<Trial>(`/trials/${trial_id}`, body).then((r) => r.data),

  /** Delete the Trial. 409 if a Pipeline still references it via
   *  ``fitted_pipeline_id``. */
  delete: (trial_id: string) =>
    api.delete<void>(`/trials/${trial_id}`).then(() => undefined),
};

// ───────────────────────────── Phase 4: data catalog (secrets / connections / datasets / lineage)

export const secretsApi = {
  list: (workspace_id: string) =>
    api.get<Secret[]>(`/workspaces/${workspace_id}/secrets`).then((r) => r.data),
  create: (workspace_id: string, body: { name: string; value: string; kind?: string }) =>
    api.post<Secret>(`/workspaces/${workspace_id}/secrets`, body).then((r) => r.data),
  delete: (workspace_id: string, secret_id: string) =>
    api
      .delete<void>(`/workspaces/${workspace_id}/secrets/${secret_id}`)
      .then(() => undefined),
};

export const connectionsApi = {
  list: (workspace_id: string) =>
    api
      .get<Connection[]>(`/workspaces/${workspace_id}/connections`)
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: {
      name: string;
      kind: string;
      config?: Record<string, unknown>;
      secret_id?: string | null;
    },
  ) =>
    api
      .post<Connection>(`/workspaces/${workspace_id}/connections`, body)
      .then((r) => r.data),
  /** SQLite / DuckDB: upload the database file; the server creates the connection (read-only). */
  uploadDatabase: (workspace_id: string, file: File, name: string, kind: string) => {
    const fd = new FormData();
    fd.append('file', file);
    fd.append('name', name);
    fd.append('kind', kind);
    return api
      .post<Connection>(`/workspaces/${workspace_id}/connections/upload-database`, fd)
      .then((r) => r.data);
  },
  test: (workspace_id: string, connection_id: string) =>
    api
      .post<{
        ok: boolean;
        error: string | null;
        error_code?: string | null;
        /** A passing test that cannot see everything (e.g. Shopify's 60-day order window). */
        warnings?: { code: string; message: string }[];
      }>(`/workspaces/${workspace_id}/connections/${connection_id}/test`)
      .then((r) => r.data),
  /** Redirect URL of this install (from its public address) for an agency's Shopify app;
   *  null when the server has no public address. */
  shopifySetup: () =>
    api
      .get<{ redirect_uri: string | null; scopes: string[] }>('/connectors/shopify/setup')
      .then((r) => r.data),
  /** Shopify, client's store: the URL where the store owner approves the agency app. */
  shopifyAuthorize: (workspace_id: string, connection_id: string) =>
    api
      .post<{ authorize_url: string; redirect_uri: string }>(
        `/workspaces/${workspace_id}/connections/${connection_id}/shopify/authorize`,
      )
      .then((r) => r.data),
  delete: (workspace_id: string, connection_id: string) =>
    api
      .delete<void>(`/workspaces/${workspace_id}/connections/${connection_id}`)
      .then(() => undefined),
  kinds: () =>
    api
      .get<{
        kinds: string[];
        catalogue: {
          kind: string;
          maturity: 'stable' | 'beta' | 'experimental';
          /** False when the driver library is not installed on this server. */
          available?: boolean;
          missing_package?: string | null;
        }[];
      }>('/datasource-kinds')
      .then((r) => r.data),
  /** List the tables / objects exposed by a Connection's backend. The
   *  "Register as DataSource" flow drives off this list. */
  tables: (workspace_id: string, connection_id: string) =>
    api
      .get<{ connection_id: string; kind: string; tables: string[] }>(
        `/workspaces/${workspace_id}/connections/${connection_id}/tables`,
      )
      .then((r) => r.data),
  /** Register a Connection table as a DataSource. */
  registerAsDataSource: (
    workspace_id: string,
    body: {
      connection_id: string;
      table?: string;
      query?: string;
      name?: string;
      description?: string;
      /** Copy the data now so it can be trained on at once; nothing is saved when it fails. */
      snapshot?: boolean;
      /** Per-import choices: filter, projection, limit, incremental key ... */
      options?: Record<string, unknown>;
    },
  ) =>
    api
      .post<DataSource>(`/workspaces/${workspace_id}/data-sources/from-connection`, body)
      .then((r) => r.data),
  /** First rows of a table or SQL query, without registering anything. */
  preview: (
    workspace_id: string,
    connection_id: string,
    body: { table?: string; query?: string; limit?: number; options?: Record<string, unknown> },
  ) =>
    api
      .post<ConnectionPreview>(
        `/workspaces/${workspace_id}/connections/${connection_id}/preview`,
        body,
      )
      .then((r) => r.data),
};

export interface ConnectionPreview {
  columns: { name: string; dtype: string }[];
  row_count: number | null;
  sample_rows: Record<string, unknown>[];
}

export const datasetsApi = {
  list: (data_source_id: string) =>
    api
      .get<Dataset[]>(`/data-sources/${data_source_id}/datasets`)
      .then((r) => r.data),
  refresh: (data_source_id: string) =>
    api
      .post<Dataset & { refresh?: RefreshSummary }>(`/data-sources/${data_source_id}/refresh`)
      .then((r) => r.data),
};

/** Keep a data source up to date: schedule, history, schema changes, linked pipelines. */
export const autoRefreshApi = {
  get: (data_source_id: string) =>
    api
      .get<AutoRefreshState>(`/data-sources/${encodeURIComponent(data_source_id)}/auto-refresh`)
      .then((r) => r.data),
  put: (data_source_id: string, body: AutoRefreshBody) =>
    api
      .put<AutoRefreshState>(`/data-sources/${encodeURIComponent(data_source_id)}/auto-refresh`, body)
      .then((r) => r.data),
  /** Use a version a scheduled refresh held back because its columns changed. */
  accept: (data_source_id: string, dataset_id: string) =>
    api
      .post<AutoRefreshState>(
        `/data-sources/${encodeURIComponent(data_source_id)}/datasets/${encodeURIComponent(dataset_id)}/accept`,
      )
      .then((r) => r.data),
};

export const lineageApi = {
  forWorkspace: (
    workspace_id: string,
    opts?: { node_kind?: string; node_id?: string; depth?: number },
  ) =>
    api
      .get<{ edges: LineageEdge[]; nodes?: { kind: string; id: string }[] }>(
        `/workspaces/${workspace_id}/lineage`,
        { params: opts },
      )
      .then((r) => r.data),
};

// ───────────────────────────── Phase 5: Git integration

export const gitApi = {
  list: (workspace_id: string) =>
    api
      .get<GitRepository[]>(`/workspaces/${workspace_id}/git-repositories`)
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: {
      provider: GitRepository['provider'];
      url: string;
      project_id?: string;
      default_branch?: string;
      path_prefix?: string;
      secret_id?: string;
      auto_publish?: boolean;
    },
  ) =>
    api
      .post<GitRepository>(`/workspaces/${workspace_id}/git-repositories`, body)
      .then((r) => r.data),
  patch: (
    workspace_id: string,
    repo_id: string,
    body: Partial<{
      enabled: boolean;
      auto_publish: boolean;
      default_branch: string;
      path_prefix: string | null;
      project_id: string | null;
      secret_id: string | null;
    }>,
  ) =>
    api
      .patch<GitRepository>(
        `/workspaces/${workspace_id}/git-repositories/${repo_id}`,
        body,
      )
      .then((r) => r.data),
  delete: (workspace_id: string, repo_id: string) =>
    api
      .delete<void>(`/workspaces/${workspace_id}/git-repositories/${repo_id}`)
      .then(() => undefined),
  publish: (
    repo_id: string,
    body?: { commit_message?: string; project_id?: string },
  ) =>
    api.post<PublishResult>(`/git-repositories/${repo_id}/publish`, body).then((r) => r.data),
};

// ───────────────────────────── Phase 7: model registry

export const registryApi = {
  list: (workspace_id: string) =>
    api
      .get<RegisteredModel[]>(`/workspaces/${workspace_id}/registered-models`)
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: {
      name: string;
      description?: string;
      project_id?: string;
      tags?: string[];
    },
  ) =>
    api
      .post<RegisteredModel>(`/workspaces/${workspace_id}/registered-models`, body)
      .then((r) => r.data),
  get: (model_id: string) =>
    api.get<RegisteredModel>(`/registered-models/${model_id}`).then((r) => r.data),
  versions: (model_id: string) =>
    api
      .get<RegisteredModelVersion[]>(`/registered-models/${model_id}/versions`)
      .then((r) => r.data),
  // Removed in session 56: the standalone "create a new version" call.
  // Versions are now created automatically by runsApi.trialPromote — see
  // services/api/pycaret_server/api/runs.py::promote_trial. The old form
  // was always-broken (read attributes off Run that live on Trial) and had
  // zero test coverage, so its removal is forward-only.
  setStatus: (
    model_id: string,
    version_id: string,
    body: { status: RegisteredModelVersion['status']; set_current?: boolean; no_current?: boolean },
  ) =>
    api
      .post<RegisteredModelVersion>(
        `/registered-models/${model_id}/versions/${version_id}/promote`,
        body,
      )
      .then((r) => r.data),
  rollback: (model_id: string, version_id: string) =>
    api
      .post<RegisteredModelVersion>(
        `/registered-models/${model_id}/versions/${version_id}/rollback`,
      )
      .then((r) => r.data),
  /** Phase 12: open an ApprovalWorkflow to promote-to-production.
   *  Requester is auto-signed; with ``required_approvals=1`` this flips
   *  the workflow to ``approved`` immediately so the next step is just
   *  hitting Execute. */
  requestPromotion: (
    model_id: string,
    version_id: string,
    body?: { required_approvals?: number; comment?: string },
  ) =>
    api
      .post<{
        id: string;
        status: 'pending' | 'approved' | 'rejected' | 'executed' | 'cancelled';
        required_approvals: number;
        approvals: Array<{ user_id: string; approved_at?: string; comment?: string | null }>;
      }>(
        `/registered-models/${model_id}/versions/${version_id}/request-promotion`,
        body || {},
      )
      .then((r) => r.data),
  delete: (model_id: string) =>
    api
      .delete<void>(`/registered-models/${model_id}`)
      .then(() => undefined),
  /** Create a Deployment directly off a RegisteredModelVersion (Phase 7
   *  flow — no legacy pipeline detour). */
  deploySuggestion: (model_id: string, version_id: string) =>
    api
      .get<DeploySuggestion>(`/registered-models/${model_id}/versions/${version_id}/deploy-suggestion`)
      .then((r) => r.data),
  deploy: (
    model_id: string,
    version_id: string,
    body: { endpoint_slug: string; auth_mode?: 'workspace' | 'api-key' | 'public' },
  ) =>
    api
      .post<Deployment>(
        `/registered-models/${model_id}/versions/${version_id}/deployments`,
        body,
      )
      .then((r) => r.data),
};

// ───────────────────────────── Phase 10: monitoring

export const monitoringApi = {
  listRules: (workspace_id: string) =>
    api
      .get<AlertRule[]>(`/workspaces/${workspace_id}/alert-rules`)
      .then((r) => r.data),
  createRule: (
    workspace_id: string,
    body: Omit<AlertRule, 'id' | 'workspace_id' | 'last_fired_at' | 'last_status' | 'last_error' | 'created_at' | 'created_by' | 'enabled'> & { enabled?: boolean },
  ) =>
    api
      .post<AlertRule>(`/workspaces/${workspace_id}/alert-rules`, body)
      .then((r) => r.data),
  patchRule: (
    rule_id: string,
    body: Partial<Pick<AlertRule, 'enabled' | 'threshold' | 'comparator' | 'window_seconds' | 'destination_config'>>,
  ) => api.patch<AlertRule>(`/alert-rules/${rule_id}`, body).then((r) => r.data),
  deleteRule: (rule_id: string) =>
    api.delete<void>(`/alert-rules/${rule_id}`).then(() => undefined),
  metrics: (
    deployment_id: string,
    opts?: { metric?: string; since_seconds?: number; limit?: number },
  ) =>
    api
      .get<{
        deployment_id: string;
        since: string;
        points: MetricPoint[];
      }>(`/deployments/${deployment_id}/metrics`, { params: opts })
      .then((r) => r.data),
  ingest: (
    deployment_id: string,
    body: { metric: string; value: number; ts?: string; count?: number; extra?: Record<string, unknown> },
  ) =>
    api
      .post<{ id: string; ts: string }>(
        `/deployments/${deployment_id}/metrics`,
        body,
      )
      .then((r) => r.data),
};

// ───────────────────────────── Phase 12: governance

export const governanceApi = {
  list: (workspace_id: string, status?: string) =>
    api
      .get<ApprovalWorkflow[]>(`/workspaces/${workspace_id}/approvals`, {
        params: status ? { status_filter: status } : undefined,
      })
      .then((r) => r.data),
  open: (
    workspace_id: string,
    body: {
      target_kind: string;
      target_id?: string;
      action: string;
      required_approvals?: number;
      request_payload?: Record<string, unknown>;
    },
  ) =>
    api
      .post<ApprovalWorkflow>(`/workspaces/${workspace_id}/approvals`, body)
      .then((r) => r.data),
  approve: (approval_id: string, body?: { comment?: string }) =>
    api
      .post<ApprovalWorkflow>(`/approvals/${approval_id}/approve`, body || {})
      .then((r) => r.data),
  reject: (approval_id: string, body?: { comment?: string }) =>
    api
      .post<ApprovalWorkflow>(`/approvals/${approval_id}/reject`, body || {})
      .then((r) => r.data),
  execute: (approval_id: string) =>
    api
      .post<ApprovalWorkflow>(`/approvals/${approval_id}/execute`)
      .then((r) => r.data),
};

// ───────────────────────────── Phase 14: queue admin

export interface SystemInfo {
  runs_backend: string;
  redis: { url: string | null; healthy: boolean; error: string | null };
  gpu: {
    available: boolean;
    count: number;
    devices: string[];
    source: string;
    error: string | null;
  };
  worker_queues: string[];
}

export const queueAdminApi = {
  queues: () =>
    api.get<{ queues: QueueRow[]; as_of: string }>('/admin/queues').then((r) => r.data),
  workers: () =>
    api.get<{ workers: WorkerRow[] }>('/admin/workers').then((r) => r.data),
  system: () =>
    api.get<SystemInfo>('/admin/system').then((r) => r.data),
};

// ───────────────────────────── Phase 8: notebooks

export const notebooksApi = {
  forProject: (project_id: string) =>
    api
      .get<Notebook[]>(`/projects/${project_id}/notebooks`)
      .then((r) => r.data),
  create: (
    project_id: string,
    body: {
      name: string;
      kernel?: string;
      path?: string;
      description?: string;
      tags?: string[];
    },
  ) =>
    api
      .post<Notebook>(`/projects/${project_id}/notebooks`, body)
      .then((r) => r.data),
  get: (notebook_id: string) =>
    api.get<Notebook>(`/notebooks/${notebook_id}`).then((r) => r.data),
  patch: (
    notebook_id: string,
    body: Partial<Pick<Notebook, 'name' | 'description' | 'kernel' | 'path' | 'tags'>>,
  ) => api.patch<Notebook>(`/notebooks/${notebook_id}`, body).then((r) => r.data),
  delete: (notebook_id: string) =>
    api.delete<void>(`/notebooks/${notebook_id}`).then(() => undefined),

  content: (notebook_id: string) =>
    api.get<NotebookContent>(`/notebooks/${notebook_id}/content`).then((r) => r.data),
  /** `base_sha256`: digest of the version this edit started from (null: never saved). */
  saveContent: (
    notebook_id: string,
    content: Record<string, unknown>,
    base_sha256: string | null,
  ) =>
    api
      .put<NotebookSaved>(`/notebooks/${notebook_id}/content`, { content, base_sha256 })
      .then((r) => r.data),
  /** A dataset (or its first rows) as CSV bytes, capped by the server. */
  dataSample: (data_source_id: string): Promise<NotebookDataSample> =>
    api
      .get<ArrayBuffer>(`/data-sources/${data_source_id}/notebook-sample`, {
        responseType: 'arraybuffer',
      })
      .then((r) => ({
        bytes: r.data,
        rows: Number(r.headers['x-sample-rows'] ?? 0),
        truncated: r.headers['x-sample-truncated'] === '1',
      })),

  startSession: (
    notebook_id: string,
    body?: {
      cpu_limit?: number;
      memory_mb_limit?: number;
      idle_timeout_seconds?: number;
      env?: Record<string, string>;
    },
  ) =>
    api
      .post<NotebookSessionStart>(
        `/notebooks/${notebook_id}/sessions`,
        body || {},
      )
      .then((r) => r.data),
  listSessions: (notebook_id: string) =>
    api
      .get<NotebookSessionRow[]>(`/notebooks/${notebook_id}/sessions`)
      .then((r) => r.data),
  heartbeat: (session_id: string) =>
    api
      .post<{ ok: boolean; last_active_at: string }>(
        `/sessions/${session_id}/heartbeat`,
      )
      .then((r) => r.data),
  stopSession: (session_id: string) =>
    api.delete<void>(`/sessions/${session_id}`).then(() => undefined),
};

// ───────────────────────────── Phase 11: analyses (statistical computing)

export const analysesApi = {
  kinds: () =>
    api.get<{ kinds: AnalysisKind[] }>('/analysis-kinds').then((r) => r.data),
  forProject: (project_id: string) =>
    api.get<Analysis[]>(`/projects/${project_id}/analyses`).then((r) => r.data),
  create: (
    project_id: string,
    body: {
      name: string;
      kind: AnalysisKind;
      params: Record<string, unknown>;
      description?: string;
      data_source_id?: string;
    },
  ) =>
    api
      .post<Analysis>(`/projects/${project_id}/analyses`, body)
      .then((r) => r.data),
  get: (analysis_id: string) =>
    api.get<Analysis>(`/analyses/${analysis_id}`).then((r) => r.data),
  patch: (
    analysis_id: string,
    body: Partial<Pick<Analysis, 'name' | 'description' | 'params'>>,
  ) => api.patch<Analysis>(`/analyses/${analysis_id}`, body).then((r) => r.data),
  delete: (analysis_id: string) =>
    api.delete<void>(`/analyses/${analysis_id}`).then(() => undefined),

  run: (
    analysis_id: string,
    body?: {
      params_override?: Record<string, unknown>;
      inline_csv?: string;
      data_source_id?: string;
    },
  ) =>
    api
      .post<AnalysisRunResponse>(`/analyses/${analysis_id}/run`, body || {})
      .then((r) => r.data),

  runOnce: (body: {
    kind: AnalysisKind;
    params: Record<string, unknown>;
    inline_csv?: string;
    data_source_id?: string;
  }) =>
    api
      .post<{ kind: AnalysisKind; result: AnalysisResult }>(
        '/analyses/run-once',
        body,
      )
      .then((r) => r.data),

  results: (analysis_id: string, limit = 50) =>
    api
      .get<AnalysisRunRecord[]>(`/analyses/${analysis_id}/results`, {
        params: { limit },
      })
      .then((r) => r.data),
};

// ───────────────────────────── pipelines (workspace-scoped fitted-model registry)

export const pipelinesApi = {
  list: (workspace_id: string) =>
    api
      .get<Pipeline[]>(`/workspaces/${workspace_id}/pipelines`)
      .then((r) => r.data),
  get: (pipeline_id: string) =>
    api.get<Pipeline>(`/pipelines/${pipeline_id}`).then((r) => r.data),
  versions: (pipeline_id: string) =>
    api
      .get<{ family_id: string | null; items: Pipeline[] }>(
        `/pipelines/${pipeline_id}/versions`,
      )
      .then((r) => r.data),
  inputSchema: (pipeline_id: string) =>
    api
      .get<{
        columns: Array<{ name: string; dtype: string }>;
        sample_row: Record<string, unknown>;
        target: string | null;
      }>(`/pipelines/${pipeline_id}/input-schema`)
      .then((r) => r.data),
  remove: (pipeline_id: string) =>
    api.delete<void>(`/pipelines/${pipeline_id}`).then((r) => r.data),
};

// ───────────────────────────── Pipeline Studio (sub-project B)

export const pipelineStepsApi = {
  /** Every registered transform-step type. Fully data-driven — never
   *  hardcode a step id/category/param name against this response. */
  catalog: () => api.get<StepCard[]>('/pipeline-steps/catalog').then((r) => r.data),
};

export const pipelineSpecsApi = {
  listForProject: (project_id: string, dataset_id?: string) =>
    api
      .get<PipelineSpecRead[]>(`/projects/${project_id}/pipeline-specs`, {
        params: dataset_id ? { dataset_id } : undefined,
      })
      .then((r) => r.data),
  create: (project_id: string, body: PipelineSpecCreate) =>
    api
      .post<PipelineSpecRead>(`/projects/${project_id}/pipeline-specs`, body)
      .then((r) => r.data),
  get: (spec_id: string) =>
    api.get<PipelineSpecRead>(`/pipeline-specs/${spec_id}`).then((r) => r.data),
  /** The caller's dismissed recommendation rules for this spec's family and
   *  data source (persisted per user; see `api/recommendations.py`). */
  recommendationDismissals: (spec_id: string) =>
    api
      .get<RecommendationDismissals>(`/pipeline-specs/${spec_id}/recommendation-dismissals`)
      .then((r) => r.data),
  /** Dismiss one recommendation rule. Idempotent. */
  dismissRecommendation: (spec_id: string, rule: string) =>
    api
      .post<RecommendationDismissals>(`/pipeline-specs/${spec_id}/recommendation-dismissals`, {
        rule,
      })
      .then((r) => r.data),
  /** Bring back one dismissed rule, or every one when `rule` is omitted. */
  restoreRecommendations: (spec_id: string, rule?: string) =>
    api
      .delete<RecommendationDismissals>(`/pipeline-specs/${spec_id}/recommendation-dismissals`, {
        params: rule !== undefined ? { rule } : undefined,
      })
      .then((r) => r.data),
  /** Every version in this spec's family, oldest first. */
  versions: (family_id: string) =>
    api
      .get<PipelineSpecRead[]>(`/pipeline-specs/family/${family_id}/versions`)
      .then((r) => r.data),
  /** What changed from version `a` to version `b` of one pipeline, with the stored results. */
  diff: (a: string, b: string) =>
    api.get<PipelineSpecDiff>(`/pipeline-specs/${a}/diff/${b}`).then((r) => r.data),
  /** Save this version again as the newest one (history is never rewritten). */
  restore: (spec_id: string, body: { label?: string | null } = {}) =>
    api.post<PipelineSpecRead>(`/pipeline-specs/${spec_id}/restore`, body).then((r) => r.data),
  /** Editing never mutates — the response is the *next* version's row. */
  update: (spec_id: string, body: PipelineSpecUpdate) =>
    api.patch<PipelineSpecRead>(`/pipeline-specs/${spec_id}`, body).then((r) => r.data),
  validate: (spec_id: string, available_columns: Record<string, string>) =>
    api
      .post<PipelineSpecValidateResponse>(`/pipeline-specs/${spec_id}/validate`, {
        available_columns,
      })
      .then((r) => r.data),
  /** Before/after sample of one (possibly unsaved) step on the spec's data. */
  previewStep: (spec_id: string, body: PipelineStepPreviewRequest) =>
    api
      .post<PipelineStepPreviewResponse>(`/pipeline-specs/${spec_id}/preview-step`, body)
      .then((r) => r.data),
  /** Duplicate as a new family; `dataset_id` retargets (422 on bad columns). */
  clone: (spec_id: string, body: PipelineSpecCloneRequest) =>
    api.post<PipelineSpecRead>(`/pipeline-specs/${spec_id}/clone`, body).then((r) => r.data),
  /** Soft-deletes the whole family; runs keep their snapshots. */
  remove: (spec_id: string) => api.delete(`/pipeline-specs/${spec_id}`).then(() => undefined),
  saveAsTemplate: (spec_id: string, body: { name?: string | null; description?: string | null }) =>
    api
      .post<PipelineTemplate>(`/pipeline-specs/${spec_id}/save-as-template`, body)
      .then((r) => r.data),
  execute: (
    spec_id: string,
    body: {
      sklearn_dataset?: string | null;
      data_inline?: Record<string, unknown>[] | null;
      data_source_id?: string | null;
      /** Cost the user confirmed for the pipeline's LLM candidates (USD). */
      llm_confirm_usd?: number | null;
      /** Train on this compute agent of the workspace instead of the mymlflow server. */
      compute_agent_id?: string | null;
    },
  ) => api.post<Run>(`/pipeline-specs/${spec_id}/execute`, body).then((r) => r.data),
};

// ───────────────────────────── deployments (in-house serving)

export interface PredictRequest {
  rows: Record<string, unknown>[];
  /** Ask for the reasons behind the answer of the first rows. */
  explain?: boolean;
  explain_class?: string;
}
export interface PredictResponse {
  deployment_id: string;
  endpoint_slug: string;
  predictions: Array<{
    index: number;
    prediction: unknown;
    /** Per-class likelihood map. Present iff the underlying classifier
     *  supports predict_proba. Keys are class labels (string-coerced). */
    probabilities?: Record<string, number>;
    /** Present with `explain: true`, on the first rows only. */
    explanation?: ExplanationItem;
  }>;
  latency_ms: number;
  request_id: string;
  /** Trace id of the call (W3C `traceparent` when sent, else the request id). */
  trace_id?: string;
  /** Input columns the model was not trained on (dropped, not an error). */
  ignored_columns?: string[];
  /** The model that answered (additive; absent on old servers). */
  model?: ModelIdentity | null;
  explanation_info?: ExplanationInfo;
  explanation_error?: ExplanationError;
}

export const externalDeploymentsApi = {
  list: (workspace_id: string) =>
    api
      .get<ExternalDeployment[]>(`/workspaces/${workspace_id}/external-deployments`)
      .then((r) => r.data),
  /** The response carries the ingestion key once; never cache it. */
  create: (
    workspace_id: string,
    body: {
      name: string;
      platform: string;
      url?: string | null;
      /** Exactly one of `trial_id` / `model_ref`. */
      trial_id?: string;
      model_ref?: ExternalModelRef;
    },
  ) =>
    api
      .post<ExternalDeploymentWithKey>(`/workspaces/${workspace_id}/external-deployments`, body)
      .then((r) => r.data),
  rotateKey: (external_id: string) =>
    api
      .post<ExternalDeploymentWithKey>(`/external-deployments/${external_id}/rotate-key`)
      .then((r) => r.data),
  remove: (external_id: string) =>
    api.delete<void>(`/external-deployments/${external_id}`).then((r) => r.data),
};

export const deploymentsApi = {
  list: (workspace_id: string) =>
    api
      .get<Deployment[]>(`/workspaces/${workspace_id}/deployments`)
      .then((r) => r.data),
  get: (deployment_id: string) =>
    api.get<Deployment>(`/deployments/${deployment_id}`).then((r) => r.data),
  suggestion: (pipeline_id: string) =>
    api.get<DeploySuggestion>(`/pipelines/${pipeline_id}/deploy-suggestion`).then((r) => r.data),
  endpoint: (deployment_id: string) =>
    api.get<DeploymentEndpoint>(`/deployments/${deployment_id}/endpoint`).then((r) => r.data),
  /** The Apps Script, Excel add-in link and formulas for this deployment. */
  sheetsKit: (deployment_id: string) =>
    api.get<SheetsKit>(`/deployments/${deployment_id}/sheets-kit`).then((r) => r.data),
  /** Download the sample sheet (the model's headers plus one example row). */
  sheetTemplate: (
    deployment_id: string,
    format: 'csv' | 'xlsx',
    lang: 'en' | 'es',
    filename: string,
  ): Promise<void> =>
    downloadBlob(
      `/deployments/${deployment_id}/sheet-template?format=${format}&lang=${lang}`,
      filename,
    ),
  create: (
    pipeline_id: string,
    body: {
      endpoint_slug: string;
      auth_mode?: 'workspace' | 'api-key' | 'public';
    },
  ) =>
    api
      .post<Deployment>(`/pipelines/${pipeline_id}/deployments`, body)
      .then((r) => r.data),
  remove: (deployment_id: string) =>
    api.delete<void>(`/deployments/${deployment_id}`).then((r) => r.data),
  predict: (endpoint_slug: string, body: PredictRequest) =>
    api
      .post<PredictResponse>(`/deployments/${endpoint_slug}/predict`, body)
      .then((r) => r.data),
  predictionLogs: (
    deployment_id: string,
    opts?: { limit?: number; offset?: number; status_filter?: 'ok' | 'error' },
  ) =>
    api
      .get<{
        deployment_id: string;
        limit: number;
        offset: number;
        items: Array<{
          id: string;
          request_id: string;
          created_at: string;
          n_rows: number;
          latency_ms: number | null;
          status: 'ok' | 'error';
          error: string | null;
          request_sample: Array<Record<string, unknown>> | null;
          response_sample: Array<{ index: number; prediction: unknown }> | null;
          user_id: string | null;
          /** Audit trail: the trace (W3C `traceparent` or the request id), the registered version that answered, and a hash of the input rows. */
          trace_id?: string | null;
          model_version_id?: string | null;
          input_hash?: string | null;
        }>;
      }>(`/deployments/${deployment_id}/prediction-logs`, { params: opts })
      .then((r) => r.data),
  rollback: (deployment_id: string, body: { pipeline_id: string }) =>
    api
      .post<Deployment>(`/deployments/${deployment_id}/rollback`, body)
      .then((r) => r.data),
};

// ───────────────────────────── batch predictions (file in, file out)

export const batchPredictionsApi = {
  /**
   * Upload a CSV / Excel / Parquet file and queue a batch prediction.
   * `onProgress` reports the browser's upload progress (0..1).
   */
  create: (
    deployment_id: string,
    file: File,
    opts: { ignoreExtraColumns?: boolean; idColumn?: string; controlPct?: number } = {},
    onProgress?: (fraction: number) => void,
  ) => {
    const fd = new FormData();
    fd.append('file', file);
    return api
      .post<BatchJob>(`/deployments/${encodeURIComponent(deployment_id)}/batch`, fd, {
        // Always explicit: the API default is changing from strict to ignoring extras.
        params: {
          ignore_extra_columns: opts.ignoreExtraColumns ?? true,
          // Matches real outcomes to this file later; holds a control group out.
          ...(opts.idColumn ? { id_column: opts.idColumn } : {}),
          ...(opts.controlPct ? { control_pct: opts.controlPct } : {}),
        },
        // Large files can take longer than the default 30 s to upload.
        timeout: 0,
        onUploadProgress: (e) => {
          if (onProgress && e.total) onProgress(Math.min(1, e.loaded / e.total));
        },
      })
      .then((r) => r.data);
  },
  get: (batch_id: string) =>
    api.get<BatchJob>(`/batch-jobs/${encodeURIComponent(batch_id)}`).then((r) => r.data),
  list: (deployment_id: string, limit = 10) =>
    api
      .get<BatchJob[]>(`/deployments/${encodeURIComponent(deployment_id)}/batch-jobs`, {
        params: { limit },
      })
      .then((r) => r.data),
  /** Save the result file (fetched with the bearer token, then handed to the browser). */
  download: async (batch_id: string, filename: string): Promise<void> => {
    try {
      await downloadBlob(`/batch-jobs/${encodeURIComponent(batch_id)}/download`, filename);
    } catch (err) {
      throw await withJsonErrorBody(err);
    }
  },
};

/**
 * A blob request's error body arrives as a Blob; parse it back to JSON so
 * `errorMessage()` can show the server's `detail` instead of a bare status.
 */
async function withJsonErrorBody(err: unknown): Promise<unknown> {
  const res = (err as { response?: { data?: unknown } } | null)?.response;
  if (res && res.data instanceof Blob) {
    try {
      res.data = JSON.parse(await res.data.text());
    } catch {
      // Not JSON: leave it, errorMessage falls back to the status text.
    }
  }
  return err;
}

// ───────────────────────────── schedules

export type ScheduleKind =
  | 'drift_monitor'
  | 'retrain'
  | 'drift_check'
  | 'batch_predict'
  | 'dataset_refresh'
  | 'deployment_retrain'
  | 'fairness_check'
  /** Refresh of a feature view's online values; created and changed in the feature store. */
  | 'feature_materialize'
  | 'pipedag_run';

export interface Schedule {
  id: string;
  workspace_id: string;
  kind: ScheduleKind;
  target_id: string | null;
  schedule: { interval_seconds?: number; cron?: string };
  spec: Record<string, unknown> | null;
  enabled: boolean;
  last_run_at: string | null;
  last_status: string | null;
  last_error: string | null;
  /** Stable code for `last_error` (`schedule_run_failed`, ...); see `automation:schedules.errors`. */
  last_error_code?: string | null;
  last_error_params?: Record<string, unknown>;
  last_run_run_id: string | null;
}

export const schedulesApi = {
  list: (workspace_id: string) =>
    api
      .get<{ items: Schedule[] }>(`/workspaces/${workspace_id}/schedules`)
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: {
      kind: ScheduleKind;
      target_id: string;
      schedule: { interval_seconds?: number; cron?: string };
      spec?: Record<string, unknown> | null;
      enabled?: boolean;
    },
  ) =>
    api
      .post<Schedule>(`/workspaces/${workspace_id}/schedules`, body)
      .then((r) => r.data),
  patch: (
    job_id: string,
    body: {
      schedule?: { interval_seconds?: number; cron?: string };
      spec?: Record<string, unknown> | null;
      enabled?: boolean;
    },
  ) => api.patch<Schedule>(`/schedules/${job_id}`, body).then((r) => r.data),
  remove: (job_id: string) =>
    api.delete<void>(`/schedules/${job_id}`).then((r) => r.data),
  runNow: (job_id: string) =>
    api.post<Schedule>(`/schedules/${job_id}/run-now`).then((r) => r.data),
};

// ───────────────────────────── experiment templates

export interface ExperimentTemplate {
  id: string;
  workspace_id: string;
  name: string;
  description: string | null;
  task: string;
  setup_params: Record<string, unknown>;
  plan_params: Record<string, unknown> | null;
  created_at: string | null;
  updated_at: string | null;
}

export const templatesApi = {
  list: (workspace_id: string, task?: string) =>
    api
      .get<{ items: ExperimentTemplate[] }>(
        `/workspaces/${workspace_id}/experiment-templates`,
        { params: task ? { task } : undefined },
      )
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: {
      name: string;
      task: string;
      setup_params: Record<string, unknown>;
      description?: string;
      plan_params?: Record<string, unknown> | null;
    },
  ) =>
    api
      .post<ExperimentTemplate>(
        `/workspaces/${workspace_id}/experiment-templates`,
        body,
      )
      .then((r) => r.data),
  patch: (
    template_id: string,
    body: Partial<{
      name: string;
      description: string | null;
      setup_params: Record<string, unknown>;
      plan_params: Record<string, unknown> | null;
    }>,
  ) =>
    api
      .patch<ExperimentTemplate>(
        `/experiment-templates/${template_id}`,
        body,
      )
      .then((r) => r.data),
  remove: (template_id: string) =>
    api
      .delete<void>(`/experiment-templates/${template_id}`)
      .then((r) => r.data),
};

// ───────────────────────────── webhooks

export interface Webhook {
  id: string;
  workspace_id: string;
  url: string;
  event_types: string[];
  has_secret: boolean;
  filters: Record<string, unknown> | null;
  enabled: boolean;
  last_fired_at: string | null;
  last_status_code: number | null;
  last_error: string | null;
  /** `webhook_http_error` / `webhook_unreachable`; see `automation:webhooks.errors`. */
  last_error_code?: string | null;
  last_error_params?: Record<string, unknown>;
}

export const webhooksApi = {
  list: (workspace_id: string) =>
    api
      .get<{ items: Webhook[] }>(`/workspaces/${workspace_id}/webhooks`)
      .then((r) => r.data),
  create: (
    workspace_id: string,
    body: {
      url: string;
      event_types: string[];
      secret?: string;
      filters?: Record<string, unknown>;
      enabled?: boolean;
    },
  ) =>
    api
      .post<Webhook>(`/workspaces/${workspace_id}/webhooks`, body)
      .then((r) => r.data),
  patch: (
    webhook_id: string,
    body: Partial<{
      url: string;
      event_types: string[];
      secret: string | null;
      filters: Record<string, unknown> | null;
      enabled: boolean;
    }>,
  ) => api.patch<Webhook>(`/webhooks/${webhook_id}`, body).then((r) => r.data),
  remove: (webhook_id: string) =>
    api.delete<void>(`/webhooks/${webhook_id}`).then((r) => r.data),
  test: (webhook_id: string) =>
    api.post<Webhook>(`/webhooks/${webhook_id}/test`).then((r) => r.data),
};

// ───────────────────────────── model library (workspace-scoped, editable)

export interface ModelLibraryRow {
  id: string;
  workspace_id: string;
  task_type: string;
  model_id: string;
  name: string;
  enabled: boolean;
  custom_params: Record<string, unknown> | null;
  created_at: string | null;
  updated_at: string | null;
}

export const modelLibraryApi = {
  list: (workspace_id: string, task?: string) =>
    api
      .get<{ workspace_id: string; items: ModelLibraryRow[] }>(
        `/workspaces/${workspace_id}/model-library`,
        { params: task ? { task } : undefined },
      )
      .then((r) => r.data),
  patch: (
    workspace_id: string,
    row_id: string,
    body: { enabled?: boolean; custom_params?: Record<string, unknown> | null },
  ) =>
    api
      .patch<ModelLibraryRow>(
        `/workspaces/${workspace_id}/model-library/${row_id}`,
        body,
      )
      .then((r) => r.data),
  sync: (workspace_id: string, task?: string) =>
    api
      .post<{
        workspace_id: string;
        synced_tasks: string[];
        had_existing_rows: boolean;
      }>(
        `/workspaces/${workspace_id}/model-library/sync`,
        null,
        { params: task ? { task } : undefined },
      )
      .then((r) => r.data),
};

// ───────────────────────────── platform admin (superuser-only)

export interface UserAdminRead {
  id: string;
  email: string;
  display_name: string | null;
  is_superuser: boolean;
  is_active: boolean;
  workspace_count: number;
  created_at: string | null;
}

export const adminApi = {
  listUsers: (opts?: { limit?: number; offset?: number; q?: string }) =>
    api
      .get<{ items: UserAdminRead[]; limit: number; offset: number; total: number }>(
        '/admin/users',
        { params: opts },
      )
      .then((r) => r.data),
  patchUser: (
    user_id: string,
    body: { is_superuser?: boolean; is_active?: boolean },
  ) =>
    api
      .patch<UserAdminRead>(`/admin/users/${user_id}`, body)
      .then((r) => r.data),
  /** Remove every second factor of an account that lost its device (also signs it out everywhere). */
  resetMfa: (user_id: string) =>
    api.post<{ removed_factors: number }>(`/admin/users/${user_id}/mfa/reset`).then((r) => r.data),
};

// ───────────────────────────── data sources (listing + register; upload is separate)

// ───────────────────────────── LLM advisory surface

export const llmApi = {
  getSettings: (workspace_id: string) =>
    api
      .get<LLMProviderSettingRead | null>(
        `/workspaces/${workspace_id}/llm/settings`,
      )
      .then((r) => r.data),
  upsertSettings: (workspace_id: string, body: LLMProviderSettingWrite) =>
    api
      .put<LLMProviderSettingRead>(
        `/workspaces/${workspace_id}/llm/settings`,
        body,
      )
      .then((r) => r.data),
  deleteSettings: (workspace_id: string) =>
    api
      .delete<void>(`/workspaces/${workspace_id}/llm/settings`)
      .then((r) => r.data),
  testConnection: (workspace_id: string) =>
    api
      .post<TestConnectionResponse>(
        `/workspaces/${workspace_id}/llm/test-connection`,
      )
      .then((r) => r.data),
  analyzeDataset: (body: {
    workspace_id: string;
    data_source_id: string;
    task_type_hint?: string | null;
  }) =>
    api
      .post<LLMConsultationRead>('/llm/analyze-dataset', body)
      .then((r) => r.data),
  designExperiment: (body: {
    workspace_id: string;
    data_source_id: string;
    goal: string;
  }) =>
    api
      .post<LLMConsultationRead>('/llm/design-experiment', body)
      .then((r) => r.data),
  explainRun: (body: { run_id: string }) =>
    api.post<LLMConsultationRead>('/llm/explain-run', body).then((r) => r.data),
  debugRun: (body: { run_id: string }) =>
    api.post<LLMConsultationRead>('/llm/debug-run', body).then((r) => r.data),
  reviewDeployment: (body: { pipeline_id: string }) =>
    api
      .post<LLMConsultationRead>('/llm/review-deployment', body)
      .then((r) => r.data),
  analyzeDrift: (body: { drift_report_id: string }) =>
    api.post<LLMConsultationRead>('/llm/analyze-drift', body).then((r) => r.data),
  /** Advisory only: returns the persisted consultation (its `error` is set
   *  when the provider failed); never touches the spec. */
  suggestPipeline: (body: { pipeline_spec_id: string }) =>
    api
      .post<LLMConsultationRead>('/llm/suggest-pipeline', body)
      .then((r) => r.data),
  recordDecision: (id: string, decision: 'accepted' | 'rejected') =>
    api
      .post<LLMConsultationRead>(`/llm/consultations/${id}/decision`, { decision })
      .then((r) => r.data),
  listConsultations: (workspace_id: string, limit = 50) =>
    api
      .get<LLMConsultationRead[]>(
        `/workspaces/${workspace_id}/llm/consultations`,
        { params: { limit } },
      )
      .then((r) => r.data),
  getConsultation: (id: string) =>
    api.get<LLMConsultationRead>(`/llm/consultations/${id}`).then((r) => r.data),
};

// ───────────────────────────── workspace members

export const membersApi = {
  list: (workspace_id: string) =>
    api
      .get<MemberRead[]>(`/workspaces/${workspace_id}/members`)
      .then((r) => r.data),
  invite: (workspace_id: string, body: InviteRequest) =>
    api
      .post<MemberRead>(`/workspaces/${workspace_id}/members`, body)
      .then((r) => r.data),
  changeRole: (workspace_id: string, user_id: string, body: PatchRoleRequest) =>
    api
      .patch<MemberRead>(
        `/workspaces/${workspace_id}/members/${user_id}`,
        body,
      )
      .then((r) => r.data),
  remove: (workspace_id: string, user_id: string) =>
    api
      .delete<void>(`/workspaces/${workspace_id}/members/${user_id}`)
      .then((r) => r.data),
  /** Custom roles a member can be given (any member may read them). */
  customRoles: (workspace_id: string) =>
    api.get<CustomRole[]>(`/workspaces/${workspace_id}/roles`).then((r) => r.data),
};

// ───────────────────────────── API keys (personal programmatic tokens)

export const apiKeysApi = {
  list: () => api.get<ApiKeyRead[]>('/auth/api-keys').then((r) => r.data),
  create: (body: ApiKeyCreateRequest) =>
    api.post<ApiKeyCreateResponse>('/auth/api-keys', body).then((r) => r.data),
  revoke: (id: string) =>
    api.delete<void>(`/auth/api-keys/${id}`).then((r) => r.data),
};

// ───────────────────────────── compute agents (bring your own compute)

export const computeAgentsApi = {
  list: (workspace_id: string) =>
    api.get<ComputeAgent[]>(`/workspaces/${workspace_id}/compute-agents`).then((r) => r.data),
  create: (workspace_id: string, name: string) =>
    api
      .post<ComputeAgentCreated>(`/workspaces/${workspace_id}/compute-agents`, { name })
      .then((r) => r.data),
  rotate: (workspace_id: string, agent_id: string) =>
    api
      .post<ComputeAgentCreated>(`/workspaces/${workspace_id}/compute-agents/${agent_id}/rotate-token`)
      .then((r) => r.data),
  revoke: (workspace_id: string, agent_id: string) =>
    api.delete<void>(`/workspaces/${workspace_id}/compute-agents/${agent_id}`).then((r) => r.data),
};

// ───────────────────────────── drift reports + audit logs (session 21)

export const driftApi = {
  list: (deployment_id: string, limit = 50) =>
    api
      .get<DriftReportRead[]>(
        `/deployments/${deployment_id}/drift-reports`,
        { params: { limit } },
      )
      .then((r) => r.data),
  create: (deployment_id: string, body: DriftReportCreate) =>
    api
      .post<DriftReportRead>(
        `/deployments/${deployment_id}/drift-reports`,
        body,
      )
      .then((r) => r.data),
  get: (report_id: string) =>
    api.get<DriftReportRead>(`/drift-reports/${report_id}`).then((r) => r.data),
};

/** Per-deployment PSI thresholds, on-demand checks and the drift alert log. */
export const driftAlertsApi = {
  settings: (deployment_id: string) =>
    api.get<DriftSettings>(`/deployments/${deployment_id}/drift-settings`).then((r) => r.data),
  saveSettings: (deployment_id: string, body: DriftSettingsUpdate) =>
    api
      .put<DriftSettings>(`/deployments/${deployment_id}/drift-settings`, body)
      .then((r) => r.data),
  checkNow: (deployment_id: string) =>
    api.post<DriftCheckResult>(`/deployments/${deployment_id}/drift-check`).then((r) => r.data),
  list: (
    deployment_id: string,
    params: { status?: DriftAlertStatus; limit?: number; offset?: number } = {},
  ) =>
    api
      .get<DriftAlertList>(`/deployments/${deployment_id}/drift-alerts`, { params })
      .then((r) => r.data),
  listForWorkspace: (
    workspace_id: string,
    params: { status?: DriftAlertStatus; limit?: number; offset?: number } = {},
  ) =>
    api
      .get<DriftAlertList>(`/workspaces/${workspace_id}/drift-alerts`, { params })
      .then((r) => r.data),
  acknowledge: (alert_id: string) =>
    api.post<DriftAlert>(`/drift-alerts/${alert_id}/acknowledge`).then((r) => r.data),
};

/** Champion / challenger: shadow copies, A/B split, comparison, promotion. */
export const challengersApi = {
  list: (deployment_id: string) =>
    api.get<ChallengerList>(`/deployments/${deployment_id}/challengers`).then((r) => r.data),
  add: (
    deployment_id: string,
    body: { pipeline_id: string; mode: ChallengerMode; split_percent?: number; label?: string },
  ) =>
    api.post<Challenger>(`/deployments/${deployment_id}/challengers`, body).then((r) => r.data),
  update: (
    deployment_id: string,
    id: string,
    body: { mode?: ChallengerMode; split_percent?: number; label?: string },
  ) =>
    api
      .patch<Challenger>(`/deployments/${deployment_id}/challengers/${id}`, body)
      .then((r) => r.data),
  remove: (deployment_id: string, id: string) =>
    api.delete<void>(`/deployments/${deployment_id}/challengers/${id}`).then((r) => r.data),
  comparison: (deployment_id: string, days = 30) =>
    api
      .get<ChallengerComparison>(`/deployments/${deployment_id}/challengers/comparison`, {
        params: { days },
      })
      .then((r) => r.data),
  promote: (deployment_id: string, id: string, comment?: string) =>
    api
      .post<ChallengerPromoteResult>(`/deployments/${deployment_id}/challengers/${id}/promote`, {
        comment,
      })
      .then((r) => r.data),
};

/** Guarded scheduled retraining: schedule settings + decision log. */
export const retrainApi = {
  settings: (deployment_id: string) =>
    api
      .get<RetrainSettings>(`/deployments/${deployment_id}/retrain-settings`)
      .then((r) => r.data),
  saveSettings: (deployment_id: string, body: RetrainSettingsUpdate) =>
    api
      .put<RetrainSettings>(`/deployments/${deployment_id}/retrain-settings`, body)
      .then((r) => r.data),
  decisions: (deployment_id: string, params: { limit?: number; offset?: number } = {}) =>
    api
      .get<RetrainDecisionList>(`/deployments/${deployment_id}/retrain-decisions`, { params })
      .then((r) => r.data),
};

export const auditApi = {
  listAdmin: (filters?: AuditLogFilters) =>
    api
      .get<AuditLogRead[]>('/admin/audit-logs', { params: filters })
      .then((r) => r.data),
  listForWorkspace: (workspace_id: string, filters?: AuditLogFilters) =>
    api
      .get<AuditLogRead[]>(`/workspaces/${workspace_id}/audit-logs`, {
        params: filters,
      })
      .then((r) => r.data),
};

export const ssoApi = {
  get: (workspace_id: string) =>
    api.get<SsoConfig>(`/workspaces/${workspace_id}/sso`).then((r) => r.data),
  save: (workspace_id: string, body: SsoConfigWrite) =>
    api.put<SsoConfig>(`/workspaces/${workspace_id}/sso`, body).then((r) => r.data),
  remove: (workspace_id: string) =>
    api.delete<void>(`/workspaces/${workspace_id}/sso`).then((r) => r.data),
  test: (workspace_id: string) =>
    api
      .post<{ ok: boolean; code: string | null }>(`/workspaces/${workspace_id}/sso/test`)
      .then((r) => r.data),
  /** Public: does this email sign in through a workspace's identity provider? */
  discover: (email: string) =>
    api.post<SsoDiscover>('/auth/sso/discover', { email }).then((r) => r.data),
  /** Browser navigation target of the redirect to the identity provider. */
  startUrl: (email: string) => `/api/v1/auth/sso/start?email=${encodeURIComponent(email)}`,
};

export const auditExportApi = {
  /** The file plus how many rows it holds and whether the server cap cut it short. */
  download: async (workspace_id: string, params: AuditExportParams) => {
    try {
      const r = await api.get<Blob>(`/workspaces/${workspace_id}/audit-logs/export`, {
        params,
        responseType: 'blob',
        timeout: 0,
      });
      return {
        blob: r.data,
        rows: Number(r.headers['x-export-rows'] ?? 0),
        truncated: r.headers['x-export-truncated'] === 'true',
      };
    } catch (err) {
      // A refused export answers JSON; with a blob response type it arrives as a Blob.
      const res = (err as { response?: { data?: unknown } } | null)?.response;
      if (res?.data instanceof Blob) {
        try {
          res.data = JSON.parse(await res.data.text());
        } catch {
          // Not JSON: the message falls back to the status.
        }
      }
      throw err;
    }
  },
  getRetention: (workspace_id: string) =>
    api
      .get<{ days: number | null }>(`/workspaces/${workspace_id}/audit-retention`)
      .then((r) => r.data),
  setRetention: (workspace_id: string, days: number | null) =>
    api
      .put<{ days: number | null }>(`/workspaces/${workspace_id}/audit-retention`, { days })
      .then((r) => r.data),
};

export const workspaceKeysApi = {
  list: (workspace_id: string) =>
    api.get<WorkspaceApiKeyRead[]>(`/workspaces/${workspace_id}/api-keys`).then((r) => r.data),
  revoke: (workspace_id: string, key_id: string) =>
    api.delete<void>(`/workspaces/${workspace_id}/api-keys/${key_id}`).then((r) => r.data),
};

export interface ExcelSheet {
  name: string;
  rows: number;
  columns: number;
}
export interface ExcelInspection {
  sheets: ExcelSheet[];
  default_sheet: string;
}

function uploadFile(
  workspace_id: string,
  route: 'upload' | 'upload-excel' | 'upload-parquet' | 'upload-json',
  file: File,
  name: string,
  description?: string,
  onProgress?: (fraction: number) => void,
  sheetName?: string,
  signal?: AbortSignal,
) {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('name', name);
  if (description) fd.append('description', description);
  if (sheetName) fd.append('sheet_name', sheetName);
  return api
    .post<DataSource>(`/workspaces/${workspace_id}/data-sources/${route}`, fd, {
      signal,
      onUploadProgress: (e) => {
        if (onProgress && e.total) onProgress(Math.min(1, e.loaded / e.total));
      },
    })
    .then((r) => r.data);
}

export const dataSourcesApi = {
  list: (workspace_id: string) =>
    api
      .get<DataSource[]>(`/workspaces/${workspace_id}/data-sources`)
      .then((r) => r.data),
  get: (id: string) => api.get<DataSource>(`/data-sources/${id}`).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/data-sources/${id}`).then((r) => r.data),
  /** What still points at this source (experiments, analyses, retrain schedules). */
  usage: (id: string) =>
    api
      .get<{ experiments: number; analyses: number; schedules: number }>(
        `/data-sources/${id}/usage`,
      )
      .then((r) => r.data),
  /**
   * CSV upload — multipart/form-data. Returns the new DataSource row.
   * Axios sets the Content-Type + boundary automatically when we pass FormData.
   */
  uploadCsv: (
    workspace_id: string,
    file: File,
    name: string,
    description?: string,
    onProgress?: (fraction: number) => void,
    signal?: AbortSignal,
  ) => uploadFile(workspace_id, 'upload', file, name, description, onProgress, undefined, signal),
  /** Excel upload (.xlsx). The chosen sheet (default: first non-empty) is stored as CSV. */
  uploadExcel: (
    workspace_id: string,
    file: File,
    name: string,
    description?: string,
    onProgress?: (fraction: number) => void,
    sheetName?: string,
    signal?: AbortSignal,
  ) =>
    uploadFile(workspace_id, 'upload-excel', file, name, description, onProgress, sheetName, signal),
  /** Sheets of a workbook (nothing is stored) so the user can pick one. */
  inspectExcel: (workspace_id: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return api
      .post<ExcelInspection>(`/workspaces/${workspace_id}/data-sources/inspect-excel`, fd)
      .then((r) => r.data);
  },
  uploadJson: (
    workspace_id: string,
    file: File,
    name: string,
    description?: string,
    onProgress?: (fraction: number) => void,
    signal?: AbortSignal,
  ) => uploadFile(workspace_id, 'upload-json', file, name, description, onProgress, undefined, signal),
  uploadParquet: (
    workspace_id: string,
    file: File,
    name: string,
    description?: string,
    onProgress?: (fraction: number) => void,
    signal?: AbortSignal,
  ) => uploadFile(workspace_id, 'upload-parquet', file, name, description, onProgress, undefined, signal),
  profile: (id: string, sampleRows = 10, targetColumn?: string) =>
    api
      .get<DatasetProfile>(`/data-sources/${id}/profile`, {
        params: {
          sample_rows: sampleRows,
          ...(targetColumn !== undefined ? { target_column: targetColumn } : {}),
        },
      })
      .then((r) => r.data),
  /**
   * Deterministic (rule-based, no LLM) Pipeline Studio step
   * recommendations for this dataset, each carrying the reasoning that
   * produced it. See `services/api/pycaret_server/api/recommendations.py`.
   *
   * Both query params are optional and only sent when supplied, so the
   * server's own defaults stay authoritative:
   *   - `target_column` — the supervised label to hold out of every rule.
   *     Omit it and the server resolves the label itself from the
   *     Experiments bound to this DataSource; pass `''` to explicitly opt
   *     out of that resolution (the server treats `null`, not `''`, as
   *     "not supplied").
   *   - `sample_rows` — forwarded to the underlying profile computation.
   */
  recommendations: (
    id: string,
    opts?: { target_column?: string | null; sample_rows?: number },
  ) =>
    api
      .get<RecommendationResponse>(`/data-sources/${id}/recommendations`, {
        params: {
          ...(opts?.target_column != null ? { target_column: opts.target_column } : {}),
          ...(opts?.sample_rows != null ? { sample_rows: opts.sample_rows } : {}),
        },
      })
      .then((r) => r.data),
};

// ──────────────────────────────────────────── bundled sample datasets

export interface SampleDataset {
  name: string;
  data_types: string;
  default_task: string;
  target_1: string | null;
  target_2: string | null;
  instances: number;
  attributes: number;
  has_missing: boolean;
  size_bytes: number | null;
  available: boolean;
}

export const sampleDatasetsApi = {
  list: () =>
    api.get<SampleDataset[]>('/sample-datasets').then((r) => r.data),
  register: (workspace_id: string, sample_name: string, name?: string) =>
    api
      .post<DataSource>(
        `/workspaces/${workspace_id}/data-sources/from-sample`,
        { sample_name, name: name ?? null },
      )
      .then((r) => r.data),
  /** One transactional call: sample data source + dataset + project + pipeline. */
  quickstart: (workspace_id: string, sample_name = 'diabetes') =>
    api
      .post<QuickstartSampleResult>(`/workspaces/${workspace_id}/quickstart/sample`, {
        sample_name,
      })
      .then((r) => r.data),
};

// ─────────────────────────── data without a file: URL, gallery, synthetic copy

export type GalleryTask =
  | 'classification'
  | 'regression'
  | 'time_series'
  | 'anomaly'
  | 'clustering'
  | 'text';

export interface GalleryDataset {
  id: string;
  task: GalleryTask;
  target: string | null;
  title: { en: string; es: string };
  description: { en: string; es: string };
  rows: number;
  columns: number;
  origin: string;
  source: string;
  licence: string;
}

/** A data source created from the gallery, with what a pipeline over it should use. */
export interface GalleryCreated extends DataSource {
  suggested_task: TaskType;
  suggested_target: string | null;
}

export const dataImportApi = {
  /** Download a public CSV / TSV / JSON / Excel / Parquet link into a new data source. */
  fromUrl: (
    workspace_id: string,
    body: { url: string; name?: string; description?: string; sheet_name?: string },
    signal?: AbortSignal,
  ) =>
    api
      // The server fetches the file; allow for its own 60 s download limit.
      .post<DataSource>(`/workspaces/${workspace_id}/data-sources/from-url`, body, {
        signal,
        timeout: 90_000,
      })
      .then((r) => r.data),
  gallery: () =>
    api.get<{ datasets: GalleryDataset[] }>('/dataset-gallery').then((r) => r.data.datasets),
  fromGallery: (workspace_id: string, sample_id: string, name?: string) =>
    api
      .post<GalleryCreated>(`/workspaces/${workspace_id}/data-sources/from-gallery`, {
        sample_id,
        name: name || undefined,
      })
      .then((r) => r.data),
  /** A synthetic (made-up) copy of an uploaded data source. */
  synthetic: (
    data_source_id: string,
    body: { rows?: number; name?: string; seed?: number },
  ) =>
    api.post<DataSource>(`/data-sources/${data_source_id}/synthetic`, body).then((r) => r.data),
};

export interface OnboardingProgress {
  datasets: number;
  pipelines: number;
  runs: number;
  succeeded_run_id: string | null;
  first_project_id: string | null;
  first_pipeline_spec_id: string | null;
}

export const onboardingApi = {
  get: (workspace_id: string) =>
    api
      .get<OnboardingProgress>(`/workspaces/${workspace_id}/onboarding`)
      .then((r) => r.data),
};

export interface UseCaseColumn {
  name: string;
  role: 'id' | 'date' | 'feature' | 'target';
  kind: string;
  meaning: string;
}

export interface UseCaseStep {
  id: string;
  type: string;
  columns: string[];
  why: string;
}

export interface UseCaseTemplate {
  id: string;
  version: number;
  title: string;
  description: string;
  task: TaskType;
  sample_dataset: string;
  target: string | null;
  algorithms: string[];
  preprocessing: Array<{ id: string; type: string; columns: string[] }>;
  icon: string;
  minutes: number;
  /** Plain-language fields, in the language asked for. */
  problem: string;
  who: string;
  metric_why: string;
  models_why: string;
  own_data: string;
  /** What to do with the result, in the language asked for. */
  result_use: string;
  /** Score range measured by training the case on its own sample. */
  expected: { metric: string; low: number; high: number };
  columns: UseCaseColumn[];
  steps: UseCaseStep[];
  forecast: Record<string, unknown> | null;
  /** The case's default model selection (algorithms, folds, ranking metric, forecast settings). */
  model_selection?: ModelSelection;
}

export interface UseCaseUsage {
  project_id: string;
  project_name: string;
  pipeline_spec_id: string;
}

export interface UseCaseTemplateResult extends QuickstartSampleResult {
  template_id: string;
  template_version: number;
}

export const useCaseTemplatesApi = {
  list: (lang = 'en') =>
    api.get<UseCaseTemplate[]>('/use-case-templates', { params: { lang } }).then((r) => r.data),
  /** Cases that already have a project in the workspace, by template id. */
  usage: (workspace_id: string) =>
    api
      .get<Record<string, UseCaseUsage>>(`/workspaces/${workspace_id}/use-case-templates/usage`)
      .then((r) => r.data),
  /** Download the columns to fill with your own data (CSV or XLSX). */
  downloadTemplate: (template_id: string, format: 'csv' | 'xlsx', lang = 'en') =>
    downloadBlob(
      `/use-case-templates/${encodeURIComponent(template_id)}/data-template?format=${format}&lang=${encodeURIComponent(lang)}`,
      `${template_id}-template.${format}`,
    ),
  /** One transactional call: project + dataset + pipeline from a template. */
  use: (
    workspace_id: string,
    template_id: string,
    /** Names in the interface language; the server defaults to English. */
    names?: { project_name?: string; pipeline_name?: string; description?: string; client_id?: string },
  ) =>
    api
      .post<UseCaseTemplateResult>(
        `/workspaces/${workspace_id}/use-case-templates/${template_id}/use`,
        names ?? {},
      )
      .then((r) => r.data),
};

export interface QuickstartSampleResult {
  project_id: string;
  project_name: string;
  data_source_id: string;
  dataset_id: string;
  pipeline_spec_id: string;
}

// Schema for the rich EDA profile endpoint. See
// services/api/pycaret_server/api/data_sources.py:_compute_dataset_profile.
export type DatasetColumnKind =
  | 'numeric'
  | 'categorical'
  | 'datetime'
  | 'boolean'
  | 'text';

export interface DatasetColumn {
  name: string;
  dtype: string;
  kind: DatasetColumnKind;
  missing: number;
  missing_pct: number;
  unique: number;
  cardinality_pct: number;
  is_constant: boolean;
  is_id_like: boolean;
  stats: Record<string, number | string | null> | null;
  histogram: Array<{ bin_start: number; bin_end: number; count: number }>;
  top_values: Array<{ value: string; count: number; pct: number }>;
  sample_values: Array<string | number | boolean | null>;
}

export interface DatasetProfile {
  name: string | null;
  shape: { rows: number; cols: number };
  memory_bytes: number;
  duplicates: number;
  missing_total: number;
  missing_pct: number;
  type_counts: Record<string, number>;
  columns: DatasetColumn[];
  correlations: { columns: string[]; matrix: number[][] } | null;
  warnings: Array<{
    kind: string;
    severity: 'info' | 'warn' | 'error';
    column: string | null;
    message: string;
    /** Values for the localised sentence (`data:warningText.<kind>`). */
    params?: Record<string, unknown>;
  }>;
  sample: Array<Record<string, unknown>>;
  /** Resolved supervised target, when one is known. */
  target?: string | null;
  /** Groups of identical columns (each group has two or more names). */
  duplicate_columns?: string[][];
  leakage?: DatasetLeakage;
  class_balance?: DatasetClassBalance | null;
  /** 0-100 quality score with its component breakdown. */
  quality?: DatasetQuality | null;
  suggested_task?: DatasetSuggestedTask | null;
}

/** One feature's association with the target (leakage scoring). */
export interface DatasetLeakageScore {
  column: string;
  /** 0-1 association strength. */
  strength: number;
  /** Name of the statistic used (e.g. "normalised mutual information"). */
  measure: string;
  /** `pearson` or `nmi`; maps to `data:quality.measure.*`. */
  measure_code?: string;
}

/** Cost-cap metadata: tells the UI when leakage scoring saw only a subset. */
export interface DatasetLeakageSampling {
  rows_total: number;
  rows_used: number;
  sampled: boolean;
  features_eligible: number;
  features_scored: number;
  feature_cap: number;
  capped: boolean;
}

export interface DatasetLeakage {
  target: string | null;
  scores: DatasetLeakageScore[];
  suspicious_threshold: number;
  flagged: Array<string | null>;
  sampling?: DatasetLeakageSampling;
}

export interface DatasetClassBalance {
  target: string;
  n_classes: number;
  classes: Array<{ value: string; count: number; pct: number }>;
  majority_class: string;
  minority_class: string;
  imbalance_ratio: number;
}

export interface DatasetQualityComponent {
  name: string;
  weight: number;
  /** 0-1; 1 is the full penalty. */
  penalty: number;
  detail: string;
  /** Values for `data:quality.detail.<name>`. */
  params?: Record<string, unknown>;
}

export interface DatasetQuality {
  score: number;
  grade: string;
  components: DatasetQualityComponent[];
  applicable_weight: number;
  explanation: string;
}

export interface DatasetSuggestedTask {
  /** Null when no task is defensible (e.g. constant target). */
  task: TaskType | null;
  target: string | null;
  reason: string;
  /** Stable code for `data:quality.reason.*`; `reason` is the English fallback. */
  reason_code?: string;
  params?: Record<string, unknown>;
}

// ──────────────────────────────────────────────────────────── plots

import type { PlotRegistry } from './types';

/**
 * Note: the api client's baseURL already includes `/api/v1`. Other
 * endpoints in this file use bare paths like `/workspaces/...`.
 */
export const plotsApi = {
  registry: () => api.get<PlotRegistry>('/plots/registry').then((r) => r.data),
  forRun: (runId: string, kind: string) =>
    api
      .get<PlotEnvelope>(
        `/runs/${encodeURIComponent(runId)}/plots/${encodeURIComponent(kind)}`,
      )
      .then((r) => r.data),
  forDataset: (
    dataSourceId: string,
    kind: string,
    params?: { column?: string; feature?: string; target?: string },
  ) => {
    const q = new URLSearchParams();
    if (params?.column) q.set('column', params.column);
    if (params?.feature) q.set('feature', params.feature);
    if (params?.target) q.set('target', params.target);
    const suffix = q.toString() ? `?${q.toString()}` : '';
    return api
      .get<PlotEnvelope>(
        `/datasets/${encodeURIComponent(dataSourceId)}/plots/eda/${encodeURIComponent(kind)}${suffix}`,
      )
      .then((r) => r.data);
  },
};

export const pipelineTemplatesApi = {
  list: (workspace_id: string) =>
    api
      .get<PipelineTemplate[]>(`/workspaces/${workspace_id}/pipeline-templates`)
      .then((r) => r.data),
  remove: (template_id: string) =>
    api.delete(`/pipeline-templates/${template_id}`).then(() => undefined),
  createPipeline: (template_id: string, body: PipelineFromTemplateRequest) =>
    api
      .post<PipelineSpecRead>(`/pipeline-templates/${template_id}/create-pipeline`, body)
      .then((r) => r.data),
};

// ── Evaluation limits & usage ─────────────────────────────────────────

export const billingApi = {
  get: (workspace_id: string) =>
    api.get<BillingOverview>(`/workspaces/${workspace_id}/billing`).then((r) => r.data),
};

/** Public read-only links to a run's results (and the workspace switch). */
export const sharesApi = {
  preview: (run_id: string, body: ShareOptions) =>
    api.post<SharePreview>(`/runs/${run_id}/shares/preview`, body).then((r) => r.data),
  create: (run_id: string, body: ShareCreateBody) =>
    api.post<ShareCreated>(`/runs/${run_id}/shares`, body).then((r) => r.data),
  listForRun: (run_id: string) => api.get<ShareList>(`/runs/${run_id}/shares`).then((r) => r.data),
  revoke: (share_id: string) => api.delete(`/shares/${share_id}`).then(() => undefined),
  listForWorkspace: (workspace_id: string) =>
    api.get<ShareList>(`/workspaces/${workspace_id}/shares`).then((r) => r.data),
  settings: (workspace_id: string) =>
    api
      .get<{ public_sharing_enabled: boolean }>(`/workspaces/${workspace_id}/share-settings`)
      .then((r) => r.data),
  setEnabled: (workspace_id: string, public_sharing_enabled: boolean) =>
    api
      .put<{ public_sharing_enabled: boolean }>(`/workspaces/${workspace_id}/share-settings`, {
        public_sharing_enabled,
      })
      .then((r) => r.data),
};

// ───────────────────────────────────────────────────── ask your data

export const askDataApi = {
  schema: (data_source_id: string) =>
    api.get<AskSchema>(`/data-sources/${data_source_id}/ask/schema`).then((r) => r.data),
  /** Run a plan written in the query builder (no model involved). */
  run: (data_source_id: string, plan: unknown) =>
    api.post<AskTurn>(`/data-sources/${data_source_id}/ask/run`, { plan }).then((r) => r.data),
  /** A plain-language question: the model plans, the server runs it. */
  ask: (data_source_id: string, question: string) =>
    api.post<AskTurn>(`/llm/data-sources/${data_source_id}/ask`, { question }).then((r) => r.data),
  turns: (data_source_id: string) =>
    api.get<AskTurn[]>(`/data-sources/${data_source_id}/ask/turns`).then((r) => r.data),
  removeTurn: (data_source_id: string, turn_id: string) =>
    api.delete<void>(`/data-sources/${data_source_id}/ask/turns/${turn_id}`).then((r) => r.data),
  clear: (data_source_id: string) =>
    api.delete<void>(`/data-sources/${data_source_id}/ask/turns`).then((r) => r.data),
};

export const dashboardsApi = {
  list: (workspace_id: string) =>
    api.get<DashboardList>(`/workspaces/${workspace_id}/dashboards`).then((r) => r.data),
  create: (workspace_id: string, spec: DashboardSpec, note?: string) =>
    api
      .post<DashboardDetail>(`/workspaces/${workspace_id}/dashboards`, { spec, note })
      .then((r) => r.data),
  get: (id: string, version?: number) =>
    api
      .get<DashboardDetail>(`/dashboards/${id}`, { params: version ? { version } : undefined })
      .then((r) => r.data),
  /** Saves a new version; `base_version` must be the one you edited (else 409). */
  save: (id: string, spec: DashboardSpec, base_version: number, note?: string) =>
    api.patch<DashboardDetail>(`/dashboards/${id}`, { spec, base_version, note }).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/dashboards/${id}`).then((r) => r.data),
  versions: (id: string) =>
    api
      .get<{ current_version: number; items: DashboardVersionRow[] }>(`/dashboards/${id}/versions`)
      .then((r) => r.data),
  restore: (id: string, version: number) =>
    api.post<DashboardDetail>(`/dashboards/${id}/restore`, { version }).then((r) => r.data),
  render: (id: string, filters?: RenderFilters, version?: number) =>
    api
      .get<DashboardRender>(`/dashboards/${id}/render`, {
        params: {
          ...(filters && Object.keys(filters).length ? { filters: JSON.stringify(filters) } : {}),
          ...(version ? { version } : {}),
        },
      })
      .then((r) => r.data),
  shares: (id: string) =>
    api
      .get<{ sharing_enabled: boolean; items: DashboardShareRow[] }>(`/dashboards/${id}/shares`)
      .then((r) => r.data),
  share: (id: string, body: { expires_in_days: number | null; filters?: RenderFilters }) =>
    api.post<DashboardShareCreated>(`/dashboards/${id}/shares`, body).then((r) => r.data),
  unshare: (share_id: string) => api.delete<void>(`/dashboard-shares/${share_id}`).then((r) => r.data),
};

// ───────────────────────────── Scheduled reports and threshold alerts
export type ReportMode = 'report' | 'alert';
export type ReportAlertOp = 'gt' | 'gte' | 'lt' | 'lte' | 'rises_pct' | 'falls_pct';
export type ReportFrequency = 'daily' | 'weekly' | 'monthly' | 'interval';

export interface ReportAlert {
  op: ReportAlertOp;
  value: number;
  cooldown_minutes: number;
}

export type ReportSource =
  | {
      kind: 'metric';
      data_source_id: string;
      metric: string;
      group_by?: Array<{ column: string }>;
      filters?: unknown[];
      limit?: number;
    }
  | { kind: 'query_plan'; data_source_id?: string; plan?: unknown; turn_id?: string }
  | { kind: 'saved_query'; query_id: string }
  | { kind: 'dashboard'; dashboard_id: string }
  | { kind: 'deployment_kpi'; deployment_id: string; measure: string; days?: number };

export interface ReportTimetable {
  frequency: ReportFrequency | 'cron';
  hour?: number;
  minute?: number;
  weekday?: number;
  day?: number;
  cron?: string;
  every_minutes?: number;
}

export interface ReportDelivery {
  email: { enabled: boolean; user_ids: string[] };
  webhook: { enabled: boolean };
}

export interface ReportRunInfo {
  id: string;
  schedule_id: string;
  status: 'running' | 'succeeded' | 'failed';
  trigger: 'schedule' | 'manual';
  started_at: string | null;
  finished_at: string | null;
  created_at: string | null;
  duration_ms: number | null;
  rows: number | null;
  value: number | null;
  previous_value: number | null;
  alert_fired: boolean;
  error: string | null;
  error_code: string | null;
  error_params: Record<string, unknown>;
  delivered_to: { email?: string[]; webhook?: number };
  delivery: Record<string, { status?: string } | undefined>;
  notes: string[];
}

export interface ReportSchedule {
  id: string;
  workspace_id: string;
  name: string;
  language: 'en' | 'es';
  enabled: boolean;
  mode: ReportMode;
  source: ReportSource;
  source_info: {
    kind: string | null;
    metric: string | null;
    data_source_id: string | null;
    data_source_name: string | null;
    grouped: boolean;
    /** Saved query or dashboard name (kinds `saved_query`, `dashboard`). */
    name?: string | null;
  };
  timetable: ReportTimetable;
  timezone: string;
  delivery: ReportDelivery;
  alert: ReportAlert | null;
  alert_state: { breached: boolean; last_fired_at: string | null; last_value: number | null };
  next_run_at: string | null;
  last_run_at: string | null;
  last_status: string | null;
  consecutive_failures: number;
  last_run: ReportRunInfo | null;
  created_at: string | null;
  created_by: string | null;
}

export interface ReportList {
  items: ReportSchedule[];
  can_write: boolean;
  limits: {
    max_schedules: number | null;
    max_recipients: number;
    max_runs_per_day: number | null;
    runs_today: number;
    min_interval_minutes: number;
    kinds: string[];
  };
}

export interface ReportBody {
  name: string;
  source: ReportSource;
  timetable: ReportTimetable;
  timezone: string;
  language: 'en' | 'es';
  mode: ReportMode;
  alert: ReportAlert | null;
  delivery: ReportDelivery;
}

export interface ReportPreview {
  columns: string[];
  rows: unknown[][];
  row_count: number;
  value: number | null;
  value_label: string | null;
  unit: string | null;
  currency: string | null;
  definition: string | null;
  notes: string[];
  alert_breached_now: boolean | null;
}

export const reportsApi = {
  list: (workspace_id: string) =>
    api.get<ReportList>(`/workspaces/${workspace_id}/report-schedules`).then((r) => r.data),
  recipients: (workspace_id: string) =>
    api
      .get<{ items: Array<{ id: string; name: string; email: string }>; max: number }>(
        `/workspaces/${workspace_id}/report-recipients`,
      )
      .then((r) => r.data),
  create: (workspace_id: string, body: ReportBody) =>
    api.post<ReportSchedule>(`/workspaces/${workspace_id}/report-schedules`, body).then((r) => r.data),
  update: (id: string, body: Partial<ReportBody> & { clear_alert?: boolean }) =>
    api.patch<ReportSchedule>(`/report-schedules/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/report-schedules/${id}`).then((r) => r.data),
  preview: (workspace_id: string, source: ReportSource, alert?: ReportAlert | null) =>
    api
      .post<ReportPreview>(`/workspaces/${workspace_id}/report-schedules/preview`, { source, alert })
      .then((r) => r.data),
  sendNow: (id: string) =>
    api.post<ReportRunInfo>(`/report-schedules/${id}/send-now`).then((r) => r.data),
  pause: (id: string) => api.post<ReportSchedule>(`/report-schedules/${id}/pause`).then((r) => r.data),
  resume: (id: string) => api.post<ReportSchedule>(`/report-schedules/${id}/resume`).then((r) => r.data),
  runs: (id: string, limit = 30) =>
    api
      .get<{ items: ReportRunInfo[] }>(`/report-schedules/${id}/runs`, { params: { limit } })
      .then((r) => r.data.items),
};

export const extractApi = {
  options: (data_source_id: string) =>
    api.get<ExtractOptions>(`/data-sources/${data_source_id}/extract/options`).then((r) => r.data),
  preview: (data_source_id: string, spec: ExtractSpecInput) =>
    api
      .post<ExtractJob>(`/llm/data-sources/${data_source_id}/extract/preview`, spec)
      .then((r) => r.data),
  start: (job_id: string, budget_tokens: number, agreement_fraction?: number) =>
    api
      .post<ExtractJob>(`/llm/extract-jobs/${job_id}/start`, {
        budget_tokens,
        confirm_privacy: true,
        agreement_fraction,
      })
      .then((r) => r.data),
  reviewQueue: (job_id: string) =>
    api.get<ReviewQueue>(`/extract-jobs/${job_id}/review`).then((r) => r.data),
  reviewRow: (
    job_id: string,
    row: number,
    verdict: 'correct' | 'incorrect',
    values?: Record<string, string | number | null>,
  ) =>
    api
      .post<ReviewProgress>(`/llm/extract-jobs/${job_id}/review`, { row, verdict, values })
      .then((r) => r.data),
  undoReview: (job_id: string, row: number) =>
    api.delete<ReviewProgress>(`/llm/extract-jobs/${job_id}/review/${row}`).then((r) => r.data),
  exportCsv: (job_id: string, filename: string) =>
    downloadBlob(`/extract-jobs/${job_id}/export.csv`, filename),
  resume: (job_id: string, budget_tokens?: number) =>
    api
      .post<ExtractJob>(`/llm/extract-jobs/${job_id}/resume`, { budget_tokens, confirm_privacy: true })
      .then((r) => r.data),
  cancel: (job_id: string) =>
    api.post<ExtractJob>(`/llm/extract-jobs/${job_id}/cancel`).then((r) => r.data),
  get: (job_id: string) => api.get<ExtractJob>(`/extract-jobs/${job_id}`).then((r) => r.data),
  list: (data_source_id: string) =>
    api.get<ExtractJob[]>(`/data-sources/${data_source_id}/extract/jobs`).then((r) => r.data),
  remove: (job_id: string) => api.delete<void>(`/extract-jobs/${job_id}`).then((r) => r.data),
};

export const predSchedulesApi = {
  listForDeployment: (deployment_id: string) =>
    api
      .get<{ items: PredSchedule[] }>(
        `/deployments/${encodeURIComponent(deployment_id)}/prediction-schedules`,
      )
      .then((r) => r.data.items),
  listForWorkspace: (workspace_id: string) =>
    api
      .get<{ items: PredSchedule[] }>(`/workspaces/${workspace_id}/prediction-schedules`)
      .then((r) => r.data.items),
  recipients: (workspace_id: string) =>
    api
      .get<{ items: PredRecipient[]; max: number }>(`/workspaces/${workspace_id}/prediction-recipients`)
      .then((r) => r.data),
  create: (deployment_id: string, body: PredScheduleInput) =>
    api
      .post<PredSchedule>(`/deployments/${encodeURIComponent(deployment_id)}/prediction-schedules`, body)
      .then((r) => r.data),
  patch: (id: string, body: Partial<PredScheduleInput>) =>
    api.patch<PredSchedule>(`/prediction-schedules/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/prediction-schedules/${id}`).then((r) => r.data),
  preview: (
    deployment_id: string,
    body: { data_source_id: string; output: PredScheduleInput['output'] },
  ) =>
    api
      .post<PredPreview>(
        `/deployments/${encodeURIComponent(deployment_id)}/prediction-schedules/preview`,
        body,
        { timeout: 120_000 },
      )
      .then((r) => r.data),
  runNow: (id: string) =>
    api.post<PredRun>(`/prediction-schedules/${id}/run-now`).then((r) => r.data),
  runs: (id: string, limit = 30) =>
    api
      .get<{ items: PredRun[] }>(`/prediction-schedules/${id}/runs`, { params: { limit } })
      .then((r) => r.data.items),
  createLink: (id: string) =>
    api.post<PredLink>(`/prediction-schedules/${id}/link`).then((r) => r.data),
  revokeLink: (id: string) => api.delete<void>(`/prediction-schedules/${id}/link`).then((r) => r.data),
  /** Save one run's CSV (fetched with the bearer token, then handed to the browser). */
  download: async (run_id: string, filename: string): Promise<void> => {
    try {
      await downloadBlob(`/prediction-runs/${encodeURIComponent(run_id)}/download`, filename);
    } catch (err) {
      throw await withJsonErrorBody(err);
    }
  },
};

/** Actions after prediction: rules, destinations and the delivery log. */
export const actionsApi = {
  catalog: () => api.get<ActionCatalog>('/actions/catalog').then((r) => r.data),
  destinations: (workspace_id: string) =>
    api
      .get<{ items: ActionDestination[] }>(`/workspaces/${workspace_id}/action-destinations`)
      .then((r) => r.data.items),
  createDestination: (workspace_id: string, body: ActionDestinationInput) =>
    api
      .post<ActionDestination>(`/workspaces/${workspace_id}/action-destinations`, body)
      .then((r) => r.data),
  patchDestination: (id: string, body: Partial<ActionDestinationInput>) =>
    api.patch<ActionDestination>(`/action-destinations/${id}`, body).then((r) => r.data),
  removeDestination: (id: string) => api.delete<void>(`/action-destinations/${id}`).then((r) => r.data),
  testDestination: (id: string) =>
    api.post<ActionTestResult>(`/action-destinations/${id}/test`).then((r) => r.data),
  rules: (deployment_id: string) =>
    api
      .get<{ items: ActionRule[] }>(`/deployments/${encodeURIComponent(deployment_id)}/action-rules`)
      .then((r) => r.data.items),
  createRule: (deployment_id: string, body: ActionRuleInput) =>
    api
      .post<ActionRule>(`/deployments/${encodeURIComponent(deployment_id)}/action-rules`, body)
      .then((r) => r.data),
  patchRule: (id: string, body: Partial<ActionRuleInput>) =>
    api.patch<ActionRule>(`/action-rules/${id}`, body).then((r) => r.data),
  removeRule: (id: string) => api.delete<void>(`/action-rules/${id}`).then((r) => r.data),
  testRule: (id: string) => api.post<ActionDelivery>(`/action-rules/${id}/test`).then((r) => r.data),
  deliveries: (deployment_id: string, limit = 30) =>
    api
      .get<{ items: ActionDelivery[] }>(
        `/deployments/${encodeURIComponent(deployment_id)}/action-deliveries`,
        { params: { limit } },
      )
      .then((r) => r.data.items),
  retry: (delivery_id: string) =>
    api.post<ActionDelivery>(`/action-deliveries/${delivery_id}/retry`).then((r) => r.data),
};

/** A deployment's public prediction form (editors) and its link lifecycle. */
export const publicFormsApi = {
  get: (deployment_id: string) =>
    api.get<PublicFormState>(`/deployments/${deployment_id}/form`).then((r) => r.data),
  create: (deployment_id: string, body: { title?: string; description?: string } = {}) =>
    api.post<PublicFormCreated>(`/deployments/${deployment_id}/form`, body).then((r) => r.data),
  patch: (deployment_id: string, body: PublicFormPatch) =>
    api.patch<PublicForm>(`/deployments/${deployment_id}/form`, body).then((r) => r.data),
  rotate: (deployment_id: string) =>
    api.post<PublicFormCreated>(`/deployments/${deployment_id}/form/rotate`).then((r) => r.data),
  remove: (deployment_id: string) =>
    api.delete(`/deployments/${deployment_id}/form`).then(() => undefined),
  setLogo: (deployment_id: string, file: File) =>
    api
      .put<PublicForm>(`/deployments/${deployment_id}/form/logo`, file, {
        headers: { 'Content-Type': file.type },
      })
      .then((r) => r.data),
  removeLogo: (deployment_id: string) =>
    api.delete(`/deployments/${deployment_id}/form/logo`).then(() => undefined),
};


/** Agency mode (every account): clients, the agency's own profile, client view links, usage. */
export const agencyApi = {
  overview: (ws: string) => api.get<AgencyOverview>(`/workspaces/${ws}/clients`).then((r) => r.data),
  create: (ws: string, body: ClientBody & { name: string }) =>
    api.post<AgencyClient>(`/workspaces/${ws}/clients`, body).then((r) => r.data),
  update: (ws: string, id: string, body: ClientBody) =>
    api.patch<AgencyClient>(`/workspaces/${ws}/clients/${id}`, body).then((r) => r.data),
  remove: (ws: string, id: string) =>
    api.delete(`/workspaces/${ws}/clients/${id}`).then(() => undefined),
  setLogo: (ws: string, id: string, file: File) =>
    api
      .put<AgencyClient>(`/workspaces/${ws}/clients/${id}/logo`, file, {
        headers: { 'Content-Type': file.type },
      })
      .then((r) => r.data),
  removeLogo: (ws: string, id: string) =>
    api.delete(`/workspaces/${ws}/clients/${id}/logo`).then(() => undefined),
  /** The logo bytes (the route needs the bearer token, so an `<img src>` cannot fetch it). */
  logo: (ws: string, id: string, version: string | null) =>
    api
      .get<Blob>(`/workspaces/${ws}/clients/${id}/logo`, {
        responseType: 'blob',
        params: version ? { v: version } : undefined,
      })
      .then((r) => r.data),
  putProfile: (ws: string, body: { name?: string | null; show_prepared_by?: boolean }) =>
    api.put<AgencyProfile>(`/workspaces/${ws}/agency`, body).then((r) => r.data),
  setProfileLogo: (ws: string, file: File) =>
    api
      .put<AgencyProfile>(`/workspaces/${ws}/agency/logo`, file, {
        headers: { 'Content-Type': file.type },
      })
      .then((r) => r.data),
  removeProfileLogo: (ws: string) =>
    api.delete(`/workspaces/${ws}/agency/logo`).then(() => undefined),
  links: (ws: string, id: string) =>
    api
      .get<{ links: ClientLink[] }>(`/workspaces/${ws}/clients/${id}/links`)
      .then((r) => r.data.links),
  createLink: (ws: string, id: string, body: { label?: string; expires_in_days?: number }) =>
    api.post<ClientLinkCreated>(`/workspaces/${ws}/clients/${id}/links`, body).then((r) => r.data),
  revokeLink: (ws: string, id: string, linkId: string) =>
    api.delete(`/workspaces/${ws}/clients/${id}/links/${linkId}`).then(() => undefined),
  usage: (ws: string, month?: string) =>
    api
      .get<ClientUsage>(`/workspaces/${ws}/clients/usage`, { params: month ? { month } : undefined })
      .then((r) => r.data),
  /** Save the month's usage as a CSV file. */
  usageCsv: (ws: string, month: string) =>
    downloadBlob(`/workspaces/${ws}/clients/usage.csv?month=${encodeURIComponent(month)}`, `usage-${month}.csv`),
};

/** Automatic feature engineering: a background search for new columns that help. */
export const autofeApi = {
  limits: () => api.get<AutoFeLimitsRead>('/autofe/limits').then((r) => r.data),
  start: (project_id: string, body: AutoFeStart) =>
    api.post<AutoFeJob>(`/projects/${project_id}/autofe-jobs`, body).then((r) => r.data),
  list: (project_id: string) =>
    api.get<AutoFeJob[]>(`/projects/${project_id}/autofe-jobs`).then((r) => r.data),
  get: (job_id: string) => api.get<AutoFeJob>(`/autofe-jobs/${job_id}`).then((r) => r.data),
  cancel: (job_id: string) =>
    api.post<AutoFeJob>(`/autofe-jobs/${job_id}/cancel`).then((r) => r.data),
  keep: (job_id: string, candidate_ids: string[], existing_steps: PipelineSpecStep[]) =>
    api
      .post<AutoFeKept>(`/autofe-jobs/${job_id}/keep`, { candidate_ids, existing_steps })
      .then((r) => r.data),
};

/** EU compliance pack: model card, AI risk self-assessment, record keeping. */
export const complianceApi = {
  questionnaire: (lang: string) =>
    api
      .get<RiskQuestionnaire>('/compliance/risk-questionnaire', { params: { lang } })
      .then((r) => r.data),
  get: (deployment_id: string, lang: string) =>
    api
      .get<ComplianceState>(`/deployments/${deployment_id}/compliance`, { params: { lang } })
      .then((r) => r.data),
  saveText: (deployment_id: string, body: Partial<ComplianceText>, lang: string) =>
    api
      .put<ComplianceState>(`/deployments/${deployment_id}/compliance`, body, { params: { lang } })
      .then((r) => r.data),
  saveRisk: (deployment_id: string, answers: Record<string, RiskAnswer>, lang: string) =>
    api
      .put<RiskResult>(
        `/deployments/${deployment_id}/compliance/risk`,
        { answers },
        { params: { lang } },
      )
      .then((r) => r.data),
  saveRole: (deployment_id: string, role: AiRole | null, lang: string) =>
    api
      .put<ComplianceState>(`/deployments/${deployment_id}/compliance/role`, { role }, { params: { lang } })
      .then((r) => r.data),
  optOuts: (workspace_id: string) =>
    api.get<OptOutState>(`/workspaces/${workspace_id}/opt-outs`).then((r) => r.data),
  addOptOuts: (workspace_id: string, values: string[]) =>
    api
      .post<OptOutState & { added: number; ignored: number }>(`/workspaces/${workspace_id}/opt-outs`, { values })
      .then((r) => r.data),
  saveOptOutColumns: (workspace_id: string, columns: string[]) =>
    api.put<OptOutState>(`/workspaces/${workspace_id}/opt-outs/columns`, { columns }).then((r) => r.data),
  card: (deployment_id: string, lang: string) =>
    api
      .get<ComplianceCard>(`/deployments/${deployment_id}/model-card`, { params: { lang } })
      .then((r) => r.data),
  saveRecordKeeping: (deployment_id: string, body: RecordKeepingSettings, lang: string) =>
    api
      .put<ComplianceState>(`/deployments/${deployment_id}/record-keeping`, body, {
        params: { lang },
      })
      .then((r) => r.data),
};

/** Paths of the compliance downloads (see `fetchFile`). */
export const compliancePaths = {
  cardPdf: (id: string, lang: string) => `/deployments/${id}/model-card.pdf?lang=${lang}`,
  records: (id: string, format: 'csv' | 'jsonl') =>
    `/deployments/${id}/records/export?format=${format}`,
};

/** Evidence packs: signed ZIPs for auditors, and their verification. */
export const evidenceApi = {
  list: (deployment_id: string) =>
    api.get<EvidencePack[]>(`/deployments/${deployment_id}/evidence-packs`).then((r) => r.data),
  create: (deployment_id: string, body: EvidencePackCreate) =>
    api.post<EvidencePack>(`/deployments/${deployment_id}/evidence-packs`, body).then((r) => r.data),
  verify: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return api.post<EvidenceVerifyResult>('/evidence/verify', fd, { timeout: 0 }).then((r) => r.data);
  },
};

/** Path of an evidence pack download (see `fetchFile`). */
export const evidencePaths = {
  download: (id: string) => `/evidence-packs/${id}/download`,
};

/** Model approvals: the setting, the inbox, the history and the decisions. */
export const approvalsApi = {
  settings: (workspace_id: string) =>
    api.get<ApprovalSettings>(`/workspaces/${workspace_id}/approval-settings`).then((r) => r.data),
  saveSettings: (workspace_id: string, body: { required?: boolean; approver_ids?: string[] }) =>
    api
      .put<ApprovalSettings>(`/workspaces/${workspace_id}/approval-settings`, body)
      .then((r) => r.data),
  listWorkspace: (workspace_id: string, state?: ModelApprovalState) =>
    api
      .get<ModelApproval[]>(`/workspaces/${workspace_id}/model-approvals`, { params: { state } })
      .then((r) => r.data),
  listDeployment: (deployment_id: string) =>
    api.get<ModelApproval[]>(`/deployments/${deployment_id}/model-approvals`).then((r) => r.data),
  approve: (id: string, reason?: string) =>
    api.post<ModelApproval>(`/model-approvals/${id}/approve`, { reason }).then((r) => r.data),
  reject: (id: string, reason: string) =>
    api.post<ModelApproval>(`/model-approvals/${id}/reject`, { reason }).then((r) => r.data),
  requestAgain: (deployment_id: string, note?: string) =>
    api
      .post<ModelApproval>(`/deployments/${deployment_id}/approval-requests`, { note })
      .then((r) => r.data),
};

/** Independent model validation: settings, requests, findings and decisions. */
export const validationApi = {
  settings: (workspace_id: string) =>
    api.get<ModelValidationSettings>(`/workspaces/${workspace_id}/validation-settings`).then((r) => r.data),
  saveSettings: (
    workspace_id: string,
    body: { required?: boolean; project_ids?: string[]; validator_ids?: string[] },
  ) =>
    api
      .put<ModelValidationSettings>(`/workspaces/${workspace_id}/validation-settings`, body)
      .then((r) => r.data),
  list: (workspace_id: string, state?: ValidationState) =>
    api
      .get<ModelValidation[]>(`/workspaces/${workspace_id}/validations`, { params: { state } })
      .then((r) => r.data),
  forDeployment: (deployment_id: string) =>
    api.get<DeploymentValidation>(`/deployments/${deployment_id}/validation`).then((r) => r.data),
  request: (
    workspace_id: string,
    body: { pipeline_id?: string | null; registered_model_version_id?: string | null; note?: string },
  ) => api.post<ModelValidation>(`/workspaces/${workspace_id}/validations`, body).then((r) => r.data),
  addFinding: (
    id: string,
    body: { severity: FindingSeverity; text: string; due_date?: string },
  ) => api.post<ValidationFinding>(`/validations/${id}/findings`, body).then((r) => r.data),
  respond: (finding_id: string, response: string) =>
    api
      .post<ValidationFinding>(`/validation-findings/${finding_id}/respond`, { response })
      .then((r) => r.data),
  recheck: (finding_id: string, outcome: 'close' | 'reopen', note?: string) =>
    api
      .post<ValidationFinding>(`/validation-findings/${finding_id}/recheck`, { outcome, note })
      .then((r) => r.data),
  decide: (id: string, decision: ValidationDecision, rationale: string) =>
    api.post<ModelValidation>(`/validations/${id}/decision`, { decision, rationale }).then((r) => r.data),
};

/** Saved batch jobs of a deployment. */
export const batchDefinitionsApi = {
  list: (deployment_id: string) =>
    api.get<BatchDefinition[]>(`/deployments/${deployment_id}/batch-definitions`).then((r) => r.data),
  create: (deployment_id: string, body: { name: string; description?: string; ignore_extra_columns?: boolean }) =>
    api
      .post<BatchDefinition>(`/deployments/${deployment_id}/batch-definitions`, body)
      .then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/batch-definitions/${id}`).then(() => undefined),
  run: (id: string, file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return api
      .post<BatchJob>(`/batch-definitions/${id}/run`, fd, { timeout: 0 })
      .then((r) => r.data);
  },
  runs: (id: string) => api.get<BatchJob[]>(`/batch-definitions/${id}/runs`).then((r) => r.data),
};

/** Score a deployed model with your own file of real outcomes. */
export const evaluationsApi = {
  list: (deployment_id: string) =>
    api.get<HoldoutEvaluation[]>(`/deployments/${deployment_id}/evaluations`).then((r) => r.data),
  get: (id: string) => api.get<HoldoutEvaluation>(`/evaluations/${id}`).then((r) => r.data),
  create: (deployment_id: string, file: File, target?: string) => {
    const fd = new FormData();
    fd.append('file', file);
    if (target) fd.append('target', target);
    return api
      .post<HoldoutEvaluation>(`/deployments/${deployment_id}/evaluations`, fd, { timeout: 0 })
      .then((r) => r.data);
  },
  remove: (id: string) => api.delete<void>(`/evaluations/${id}`).then(() => undefined),
};

/** Public service status (no sign-in). */
export const statusApi = {
  get: () => api.get<PublicStatus>('/public/status').then((r) => r.data),
};

/** Platform admin: publish and resolve status incidents (superuser only). */
export const statusAdminApi = {
  list: () =>
    api.get<{ items: StatusIncident[] }>('/admin/status/incidents').then((r) => r.data.items),
  create: (body: StatusIncidentInput) =>
    api.post<StatusIncident>('/admin/status/incidents', body).then((r) => r.data),
  update: (
    id: string,
    body: { status: StatusIncidentState; message_en: string; message_es: string },
  ) => api.post<StatusIncident>(`/admin/status/incidents/${id}/updates`, body).then((r) => r.data),
};

export const driversApi = {
  schema: (data_source_id: string) =>
    api.get<DriversSchema>(`/data-sources/${data_source_id}/drivers/schema`).then((r) => r.data),
  analyze: (data_source_id: string, config: Partial<DriversConfig>) =>
    api
      .post<DriversResult>(
        `/data-sources/${data_source_id}/drivers/analyze`,
        { config },
        { timeout: 60_000 },
      )
      .then((r) => r.data),
  narrate: (data_source_id: string, config: Partial<DriversConfig>) =>
    api
      .post<DriversResult>(
        `/llm/data-sources/${data_source_id}/drivers/narrate`,
        { config },
        { timeout: 120_000 },
      )
      .then((r) => r.data),
  listDigests: (workspace_id: string, data_source_id?: string) =>
    api
      .get<{ items: DriverDigest[]; max: number }>(`/workspaces/${workspace_id}/driver-digests`, {
        params: data_source_id ? { data_source_id } : undefined,
      })
      .then((r) => r.data),
  createDigest: (workspace_id: string, body: DriverDigestInput) =>
    api
      .post<DriverDigest>(`/workspaces/${workspace_id}/driver-digests`, body, { timeout: 120_000 })
      .then((r) => r.data),
  patchDigest: (id: string, body: Partial<DriverDigestInput>) =>
    api.patch<DriverDigest>(`/driver-digests/${id}`, body, { timeout: 120_000 }).then((r) => r.data),
  deleteDigest: (id: string) => api.delete<void>(`/driver-digests/${id}`).then((r) => r.data),
  runDigest: (id: string) =>
    api.post<DriverDigest>(`/driver-digests/${id}/run-now`, undefined, { timeout: 120_000 }).then((r) => r.data),
};

// ───────────────────────────────────────────── customer pack (orders -> customers)

export type CustomerRole =
  | 'customer'
  | 'date'
  | 'amount'
  | 'order_id'
  | 'product'
  | 'channel'
  | 'email'
  | 'status'
  | 'test'
  | 'refund'
  | 'tax'
  | 'shipping'
  | 'cost'
  | 'currency';
export type CustomerMapping = Partial<Record<CustomerRole, string | null>>;

export interface CustomerFinding {
  code: string;
  severity: 'info' | 'warning' | 'blocker';
  params: Record<string, string | number>;
}
export interface CustomerSegment {
  segment: string;
  customers: number;
  share_customers: number;
  revenue: number;
  share_revenue: number;
  avg_recency_days: number;
  avg_orders: number;
  avg_spend: number;
}
export interface AbcTable {
  classes: {
    class: 'A' | 'B' | 'C';
    items: number;
    share_items: number;
    revenue: number;
    share_revenue: number;
  }[];
  top: { id: string; revenue: number; class: 'A' | 'B' | 'C' }[];
}
export interface CustomerAnalysis {
  mapping: Partial<Record<CustomerRole, string | null>>;
  columns: string[];
  kpis: {
    customers: number;
    orders: number;
    revenue: number;
    avg_order_value: number;
    orders_per_customer: number;
    repeat_rate: number;
    top10_share: number;
    first_date: string;
    last_date: string;
    history_days: number;
    /** ``net`` | ``net_computed`` (total minus tax and shipping) | ``gross`` | ``as_given``. */
    revenue_basis?: 'net' | 'net_computed' | 'gross' | 'as_given';
    currency?: string | null;
    guest_orders?: number;
    guest_revenue?: number;
    excluded_orders?: number;
    has_margin?: boolean;
  };
  findings: CustomerFinding[];
  segments: CustomerSegment[];
  abc: { customers: AbcTable; products: AbcTable | null };
  cohorts: {
    months: number[];
    rows: {
      cohort: string;
      customers: number;
      retention: (number | null)[];
      revenue_per_customer: number;
    }[];
  };
  watch_list: {
    customer: string;
    orders: number;
    spent: number;
    days_since_last: number;
    usual_gap_days: number;
    lapse_ratio: number;
  }[];
  watch_total: number;
  churn_days: number;
  value_days: number;
  churn_window?: {
    days: number;
    source: 'user' | 'derived' | 'default';
    suggested: number | null;
    repeat_gaps: number;
  };
  churn_mode?: CustomerChurnMode;
  rfm_cuts?: { frequency_mode: 'bands' | 'percentiles'; one_time_share: number; frequency_bands?: string[] };
  value_outlook?: {
    cutoff: string;
    days: number;
    basis: 'revenue' | 'margin';
    segments: { segment: string; customers: number; bought_again: number; avg_next: number }[];
    deciles: { decile: number; customers: number; bought_again: number; avg_next: number; share_next: number }[];
  } | null;
  /** Why the value estimate may be rough (little history or few repeat customers); never a block. */
  value_warnings?: CustomerFinding[];
  prices_include_tax?: boolean;
  vat_rate?: number | null;
}
export type CustomerChurnMode = 'rhythm' | 'fixed';
export interface CustomerAnalyzeBody {
  mapping?: CustomerMapping;
  /** Empty: derived from the orders (8 in 10 returning customers reorder within it). */
  churn_days?: number | null;
  churn_mode?: CustomerChurnMode;
  value_days?: number;
  /** Uploaded files only: the amounts include VAT (tax column subtracted, else divided by the rate). */
  prices_include_tax?: boolean;
  vat_rate?: number | null;
}
export interface CustomerBuildResult {
  project_id: string;
  churn_pipeline_spec_id: string;
  value_pipeline_spec_id: string;
  churn_data_source_id: string;
  value_data_source_id: string;
  scoring_data_source_id: string;
  cutoff: string;
  cutoffs?: string[];
  data_until?: string;
  churn_days: number;
  churn_mode?: CustomerChurnMode;
  value_days: number;
  value_target?: 'spend_next' | 'margin_next';
  churn_rate: number;
  training_rows: number;
  scoring_rows: number;
  inactive_not_scored?: number;
  auto_refresh?: boolean;
  value_warnings?: CustomerFinding[];
}

export const customersApi = {
  example: (workspace_id: string) =>
    api.post<DataSource>(`/workspaces/${workspace_id}/customers/example`).then((r) => r.data),
  analyze: (data_source_id: string, body: CustomerAnalyzeBody) =>
    api
      .post<CustomerAnalysis>(`/data-sources/${data_source_id}/customers/analyze`, body)
      .then((r) => r.data),
  exportCsv: (
    data_source_id: string,
    body: CustomerAnalyzeBody & { kind: 'segments' | 'watch_list'; control_percent?: number },
  ) =>
    api
      .post<Blob>(`/data-sources/${data_source_id}/customers/export`, body, {
        responseType: 'blob',
      })
      .then((r) => (r.data instanceof Blob ? r.data : new Blob([r.data]))),
  build: (
    data_source_id: string,
    body: CustomerAnalyzeBody & { lang: 'en' | 'es'; project_name?: string },
  ) =>
    api
      .post<CustomerBuildResult>(`/data-sources/${data_source_id}/customers/build`, body)
      .then((r) => r.data),
};

/** Product recommenders (build from an orders table, ask for suggestions). */
export const recommendersApi = {
  list: (workspace_id: string) =>
    api.get<Recommender[]>(`/workspaces/${workspace_id}/recommenders`).then((r) => r.data),
  /** Training runs inside the request (up to about a minute), hence the longer timeout. */
  create: (workspace_id: string, body: RecommenderCreate) =>
    api
      .post<Recommender>(`/workspaces/${workspace_id}/recommenders`, body, { timeout: 120_000 })
      .then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/recommenders/${id}`).then((r) => r.data),
  update: (id: string, body: RecommenderUpdate) =>
    api.patch<Recommender>(`/recommenders/${id}`, body).then((r) => r.data),
  /** Learns again from the table as it is now (same training budget as a build). */
  refresh: (id: string) =>
    api.post<Recommender>(`/recommenders/${id}/refresh`, undefined, { timeout: 120_000 }).then((r) => r.data),
  setCatalog: (id: string, items: CatalogItem[]) =>
    api.put<{ summary: CatalogSummary }>(`/recommenders/${id}/catalog`, { items }).then((r) => r.data),
  removeCatalog: (id: string) => api.delete<void>(`/recommenders/${id}/catalog`).then((r) => r.data),
  recommend: (id: string, user: string, k: number) =>
    api.post<RecommendResult>(`/recommenders/${id}/recommend`, { user, k }).then((r) => r.data),
  similar: (id: string, item: string, k: number) =>
    api.post<SimilarResult>(`/recommenders/${id}/similar`, { item, k }).then((r) => r.data),
};

export const fairnessMonitorApi = {
  get: (deployment_id: string) =>
    api
      .get<FairnessMonitorState>(`/deployments/${deployment_id}/fairness-monitor`)
      .then((r) => r.data),
  put: (deployment_id: string, body: FairnessMonitorRequest) =>
    api
      .put<FairnessMonitorState>(`/deployments/${deployment_id}/fairness-monitor`, body)
      .then((r) => r.data),
  check: (deployment_id: string) =>
    api.post<FairnessCheckRow>(`/deployments/${deployment_id}/fairness-check`).then((r) => r.data),
};

/** Feature store: reusable features, point-in-time training sets, online values. */
export const featureStoreApi = {
  list: (
    workspace_id: string,
    params: { q?: string; tag?: string; project_id?: string; include_archived?: boolean } = {},
  ) =>
    api
      .get<{ items: FeatureView[] }>(`/workspaces/${workspace_id}/feature-views`, { params })
      .then((r) => r.data.items),
  get: (id: string) => api.get<FeatureView>(`/feature-views/${id}`).then((r) => r.data),
  /** Publishing right away reads the whole dataset, hence the longer timeout. */
  create: (workspace_id: string, body: FeatureViewCreate) =>
    api
      .post<FeatureViewCreated>(`/workspaces/${workspace_id}/feature-views`, body, { timeout: 120_000 })
      .then((r) => r.data),
  update: (id: string, body: FeatureViewPatch) =>
    api.patch<FeatureView>(`/feature-views/${id}`, body, { timeout: 120_000 }).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/feature-views/${id}`).then((r) => r.data),
  versions: (id: string) =>
    api.get<{ items: FeatureView[] }>(`/feature-views/${id}/versions`).then((r) => r.data.items),
  materialize: (id: string) =>
    api
      .post<MaterializeResult>(`/feature-views/${id}/materialize`, undefined, { timeout: 120_000 })
      .then((r) => r.data),
  materializations: (id: string) =>
    api
      .get<{ items: FeatureMaterialization[] }>(`/feature-views/${id}/materializations`)
      .then((r) => r.data.items),
  stats: (id: string) => api.get<FeatureStatsResponse>(`/feature-views/${id}/stats`).then((r) => r.data),
  online: (id: string, entities: Record<string, unknown>[], features?: string[]) =>
    api
      .post<OnlineResponse>(`/feature-views/${id}/online`, { entities, ...(features ? { features } : {}) })
      .then((r) => r.data),
  lineage: (id: string) => api.get<FeatureLineage>(`/feature-views/${id}/lineage`).then((r) => r.data),
  trainingSets: (workspace_id: string) =>
    api
      .get<{ items: TrainingSet[] }>(`/workspaces/${workspace_id}/training-sets`)
      .then((r) => r.data.items),
  previewTrainingSet: (workspace_id: string, body: TrainingSetBody) =>
    api
      .post<TrainingSetPreview>(`/workspaces/${workspace_id}/training-sets/preview`, body, { timeout: 120_000 })
      .then((r) => r.data),
  buildTrainingSet: (workspace_id: string, body: TrainingSetBody) =>
    api
      .post<TrainingSet>(`/workspaces/${workspace_id}/training-sets`, body, { timeout: 120_000 })
      .then((r) => r.data),
  lookups: (deployment_id: string) =>
    api
      .get<{ items: FeatureLookup[] }>(`/deployments/${deployment_id}/feature-lookups`)
      .then((r) => r.data.items),
  setLookups: (deployment_id: string, lookups: FeatureLookupInput[]) =>
    api
      .put<{ items: FeatureLookup[] }>(`/deployments/${deployment_id}/feature-lookups`, { lookups })
      .then((r) => r.data.items),
};

/** Hyperparameter optimization studies (search, early stopping, ask / report / tell). */
export const hpoApi = {
  options: (ws: string, task: 'classification' | 'regression') =>
    api.get<HpoOptions>(`/workspaces/${ws}/optimization/options`, { params: { task } }).then((r) => r.data),
  defaults: (run: string, trial: string) =>
    api.get<HpoDefaults>(`/runs/${run}/trials/${trial}/optimization-defaults`).then((r) => r.data),
  list: (project: string) =>
    api.get<{ items: HpoStudy[] }>(`/projects/${project}/optimization-studies`).then((r) => r.data.items),
  create: (
    project: string,
    body: {
      name?: string;
      source_trial_id?: string;
      spec: Partial<HpoSpec>;
      start?: boolean;
      agent_id?: string;
      train_best?: boolean;
    },
  ) => api.post<HpoStudy>(`/projects/${project}/optimization-studies`, body).then((r) => r.data),
  get: (id: string) => api.get<HpoStudy>(`/optimization-studies/${id}`).then((r) => r.data),
  trials: (id: string) =>
    api.get<{ items: HpoTrial[] }>(`/optimization-studies/${id}/trials`).then((r) => r.data.items),
  analysis: (id: string) => api.get<HpoAnalysis>(`/optimization-studies/${id}/analysis`).then((r) => r.data),
  cancel: (id: string) => api.post<HpoStudy>(`/optimization-studies/${id}/cancel`).then((r) => r.data),
  resume: (id: string, max_trials?: number) =>
    api.post<HpoStudy>(`/optimization-studies/${id}/resume`, { max_trials }).then((r) => r.data),
  remove: (id: string) => api.delete(`/optimization-studies/${id}`).then(() => undefined),
  trainBest: (id: string, trial_number?: number) =>
    api.post(`/optimization-studies/${id}/train-best`, { trial_number }).then((r) => r.data),
};

// ─── Model serving (dedicated runtimes, scaling, rollouts, async, streams) ───

import type {
  AsyncPrediction,
  DeploymentServing,
  DeploymentServingConfigUpdate,
  LoadTestBody,
  LoadTestReport,
  ManifestFormat,
  Rollout,
  RolloutAction,
  RolloutStartBody,
  ServingRuntime,
  ServingRuntimeBody,
  ServingRuntimeHealth,
  ServingRuntimeList,
  StreamConsumer,
  StreamConsumerCreate,
  StreamConsumerList,
  StreamConsumerUpdate,
} from './types';

/** Serving runtimes of a workspace (where dedicated deployments run, and how they scale). */
export const servingRuntimesApi = {
  list: (workspace_id: string) =>
    api.get<ServingRuntimeList>(`/workspaces/${workspace_id}/serving-runtimes`).then((r) => r.data),
  create: (workspace_id: string, body: ServingRuntimeBody & { name: string }) =>
    api
      .post<ServingRuntime>(`/workspaces/${workspace_id}/serving-runtimes`, body)
      .then((r) => r.data),
  get: (id: string) => api.get<ServingRuntime>(`/serving-runtimes/${id}`).then((r) => r.data),
  update: (id: string, body: ServingRuntimeBody) =>
    api.patch<ServingRuntime>(`/serving-runtimes/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/serving-runtimes/${id}`).then((r) => r.data),
  health: (id: string) =>
    api.get<ServingRuntimeHealth>(`/serving-runtimes/${id}/health`).then((r) => r.data),
  start: (id: string) =>
    api.post<ServingRuntime>(`/serving-runtimes/${id}/start`).then((r) => r.data),
  stop: (id: string) => api.post<ServingRuntime>(`/serving-runtimes/${id}/stop`).then((r) => r.data),
  applyToTarget: (id: string, body: { target_id: string; image?: string }) =>
    api.post<ApplyToTargetResult>(`/serving-runtimes/${id}/apply-to-target`, body).then((r) => r.data),
  llm: (id: string) => api.get<ServingRuntimeLlm>(`/serving-runtimes/${id}/llm`).then((r) => r.data),
  /** Saves the rendered Kubernetes / compose manifest as a file. */
  downloadManifests: (id: string, name: string, format: ManifestFormat) =>
    downloadBlob(
      `/serving-runtimes/${id}/manifests?format=${format}`,
      `${name}-${format === 'kubernetes' ? 'k8s' : 'compose'}.yaml`,
    ),
};

/** Where and how one deployment is served: runtime, batching, SLO, rollouts, load test. */
export const servingApi = {
  get: (deployment_id: string) =>
    api.get<DeploymentServing>(`/deployments/${deployment_id}/serving`).then((r) => r.data),
  update: (deployment_id: string, body: DeploymentServingConfigUpdate) =>
    api.put<DeploymentServing>(`/deployments/${deployment_id}/serving`, body).then((r) => r.data),
  rollouts: (deployment_id: string) =>
    api.get<{ items: Rollout[] }>(`/deployments/${deployment_id}/rollouts`).then((r) => r.data),
  startRollout: (deployment_id: string, body: RolloutStartBody) =>
    api.post<Rollout>(`/deployments/${deployment_id}/rollouts`, body).then((r) => r.data),
  rolloutAction: (rollout_id: string, action: RolloutAction) =>
    api.post<Rollout>(`/rollouts/${rollout_id}/${action}`).then((r) => r.data),
  /** Runs inside the request (capped number of calls), hence the longer timeout. */
  loadTest: (deployment_id: string, body: LoadTestBody) =>
    api
      .post<LoadTestReport>(`/deployments/${deployment_id}/load-test`, body, { timeout: 180_000 })
      .then((r) => r.data),
};

/** Predictions answered later (queue + polling / callback). */
export const asyncPredictionsApi = {
  list: (deployment_id: string) =>
    api
      .get<{ items: AsyncPrediction[] }>(`/deployments/${deployment_id}/async-predictions`)
      .then((r) => r.data),
  get: (id: string) => api.get<AsyncPrediction>(`/async-predictions/${id}`).then((r) => r.data),
};

/** Stream consumers: read messages from a queue, write predictions back. */
export const streamConsumersApi = {
  list: (deployment_id: string) =>
    api
      .get<StreamConsumerList>(`/deployments/${deployment_id}/stream-consumers`)
      .then((r) => r.data),
  create: (deployment_id: string, body: StreamConsumerCreate) =>
    api
      .post<StreamConsumer>(`/deployments/${deployment_id}/stream-consumers`, body)
      .then((r) => r.data),
  get: (id: string) => api.get<StreamConsumer>(`/stream-consumers/${id}`).then((r) => r.data),
  update: (id: string, body: StreamConsumerUpdate) =>
    api.patch<StreamConsumer>(`/stream-consumers/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/stream-consumers/${id}`).then((r) => r.data),
  start: (id: string) =>
    api.post<StreamConsumer>(`/stream-consumers/${id}/start`).then((r) => r.data),
  stop: (id: string) => api.post<StreamConsumer>(`/stream-consumers/${id}/stop`).then((r) => r.data),
};

// ───────────────────────────── orchestration (DAG pipelines)

import type {
  ExportFormat,
  ExportResult,
  OrchLimits,
  OrchPipeline,
  OrchRun,
  OrchTrigger,
  OrchVersion,
  Paged,
  PipelineDefinition,
  SchedulerStatus,
  StepTypeInfo,
  TriggerKind,
  ValidateResult,
} from './orchestrationTypes';

/** The definition goes either as an object (`spec`) or as YAML text (`yaml`). */
export type SpecInput = { spec: PipelineDefinition; yaml?: undefined } | { yaml: string; spec?: undefined };

export const orchestrationApi = {
  stepTypes: (ws: string) =>
    api.get<{ items: StepTypeInfo[] }>(`/workspaces/${ws}/orchestration/step-types`).then((r) => r.data),
  validate: (body: SpecInput) =>
    api.post<ValidateResult>('/orchestration/validate', body).then((r) => r.data),
  list: (ws: string, params?: { q?: string; limit?: number; offset?: number }) =>
    api.get<Paged<OrchPipeline>>(`/workspaces/${ws}/orchestration/pipelines`, { params }).then((r) => r.data),
  create: (ws: string, body: SpecInput & { name: string; description?: string; note?: string; source?: string }) =>
    api.post<OrchPipeline>(`/workspaces/${ws}/orchestration/pipelines`, body).then((r) => r.data),
  get: (id: string) => api.get<OrchPipeline>(`/orchestration/pipelines/${id}`).then((r) => r.data),
  patch: (id: string, body: { name?: string; description?: string; enabled?: boolean }) =>
    api.patch<OrchPipeline>(`/orchestration/pipelines/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/orchestration/pipelines/${id}`).then((r) => r.data),
  versions: (id: string) =>
    api.get<Paged<OrchVersion>>(`/orchestration/pipelines/${id}/versions`).then((r) => r.data),
  version: (id: string, n: number) =>
    api.get<OrchVersion>(`/orchestration/pipelines/${id}/versions/${n}`).then((r) => r.data),
  saveVersion: (id: string, body: SpecInput & { note?: string; source?: string }) =>
    api.post<OrchVersion>(`/orchestration/pipelines/${id}/versions`, body).then((r) => r.data),
  exportAs: (id: string, format: ExportFormat, version?: number) =>
    api
      .get<ExportResult>(`/orchestration/pipelines/${id}/export`, { params: { format, version } })
      .then((r) => r.data),
  run: (id: string, body: { params?: Record<string, unknown>; version?: number }) =>
    api.post<OrchRun>(`/orchestration/pipelines/${id}/runs`, body).then((r) => r.data),
  clearCache: (id: string) =>
    api.post<{ cleared: number }>(`/orchestration/pipelines/${id}/cache/clear`).then((r) => r.data),
  runs: (
    ws: string,
    params?: { pipeline_id?: string; status?: string; trigger_kind?: string; limit?: number; offset?: number },
  ) => api.get<Paged<OrchRun>>(`/workspaces/${ws}/orchestration/runs`, { params }).then((r) => r.data),
  getRun: (id: string) => api.get<OrchRun>(`/orchestration/runs/${id}`).then((r) => r.data),
  stepLogs: (runId: string, key: string) =>
    api
      .get<{ logs: string }>(`/orchestration/runs/${runId}/steps/${encodeURIComponent(key)}/logs`)
      .then((r) => r.data),
  cancelRun: (id: string) => api.post<OrchRun>(`/orchestration/runs/${id}/cancel`).then((r) => r.data),
  rerun: (id: string, body: { from_step?: string; params?: Record<string, unknown> }) =>
    api.post<OrchRun>(`/orchestration/runs/${id}/rerun`, body).then((r) => r.data),
  triggers: (id: string) =>
    api.get<Paged<OrchTrigger>>(`/orchestration/pipelines/${id}/triggers`).then((r) => r.data),
  createTrigger: (
    id: string,
    body: {
      kind: TriggerKind;
      config: Record<string, unknown>;
      params?: Record<string, unknown>;
      enabled?: boolean;
      min_interval_seconds?: number;
    },
  ) => api.post<OrchTrigger>(`/orchestration/pipelines/${id}/triggers`, body).then((r) => r.data),
  patchTrigger: (
    id: string,
    body: { config?: Record<string, unknown>; params?: Record<string, unknown>; enabled?: boolean; min_interval_seconds?: number },
  ) => api.patch<OrchTrigger>(`/orchestration/triggers/${id}`, body).then((r) => r.data),
  removeTrigger: (id: string) => api.delete<void>(`/orchestration/triggers/${id}`).then((r) => r.data),
  rotateSecret: (id: string) =>
    api.post<OrchTrigger>(`/orchestration/triggers/${id}/rotate-secret`).then((r) => r.data),
  scheduler: (ws: string) =>
    api.get<SchedulerStatus>(`/workspaces/${ws}/orchestration/scheduler`).then((r) => r.data),
  limits: (ws: string) => api.get<OrchLimits>(`/workspaces/${ws}/orchestration/limits`).then((r) => r.data),
};
// ───────────────────────────── Wave 13: notebook servers, versions, jobs, device sign-in
export { deviceAuthApi, notebookMgmtApi, notebookServersApi } from '@/api/notebookServers';


/** Deploy targets: clusters and clouds where the customer runs the model. */
export const deployTargetsApi = {
  list: (ws: string) => api.get<DeployTargetList>(`/workspaces/${ws}/deploy-targets`).then((r) => r.data),
  create: (ws: string, body: DeployTargetCreateBody) =>
    api.post<DeployTarget>(`/workspaces/${ws}/deploy-targets`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/deploy-targets/${id}`).then((r) => r.data),
  test: (id: string) => api.post<DeployTargetTestResult>(`/deploy-targets/${id}/test`).then((r) => r.data),
  deployments: (id: string) =>
    api.get<TargetDeploymentList>(`/deploy-targets/${id}/deployments`).then((r) => r.data),
  deploy: (id: string, body: TargetDeployBody) =>
    api.post<TargetDeploymentCreated>(`/deploy-targets/${id}/deployments`, body).then((r) => r.data),
  getDeployment: (id: string) => api.get<TargetDeployment>(`/target-deployments/${id}`).then((r) => r.data),
  removeDeployment: (id: string, forget: boolean) =>
    api.delete<void>(`/target-deployments/${id}`, { params: forget ? { forget: true } : undefined }).then((r) => r.data),
  sync: (id: string) => api.post<TargetDeployment>(`/target-deployments/${id}/sync`).then((r) => r.data),
  addRevision: (id: string, body: TargetRevisionBody) =>
    api.post<TargetDeployment>(`/target-deployments/${id}/revisions`, body).then((r) => r.data),
  setTraffic: (id: string, traffic: Record<string, number>) =>
    api.put<TargetDeployment>(`/target-deployments/${id}/traffic`, { traffic }).then((r) => r.data),
  rollback: (id: string, to_revision_id?: string) =>
    api
      .post<TargetDeployment>(`/target-deployments/${id}/rollback`, to_revision_id ? { to_revision_id } : {})
      .then((r) => r.data),
  scaling: (id: string, body: TargetScalingBody) =>
    api.patch<TargetDeployment>(`/target-deployments/${id}/scaling`, body).then((r) => r.data),
};

/** GPU pools: a named capacity of accelerators that LLM runtimes and target deployments draw from. */
export const gpuPoolsApi = {
  list: (ws: string) => api.get<GpuPoolList>(`/workspaces/${ws}/gpu-pools`).then((r) => r.data),
  create: (ws: string, body: GpuPoolBody & { name: string; accelerator: string; gpu_capacity: number }) =>
    api.post<GpuPool>(`/workspaces/${ws}/gpu-pools`, body).then((r) => r.data),
  update: (id: string, body: GpuPoolBody) => api.patch<GpuPool>(`/gpu-pools/${id}`, body).then((r) => r.data),
  remove: (id: string) => api.delete<void>(`/gpu-pools/${id}`).then((r) => r.data),
};

// ───────────────────────────── two-factor authentication

/** `password` re-confirms the account password (omitted for password-less SSO accounts). */
const reauth = (password?: string) => (password ? { password } : {});

export const mfaApi = {
  status: () => api.get<MfaStatus>('/auth/mfa').then((r) => r.data),
  totpSetup: (password?: string) =>
    api.post<TotpSetup>('/auth/mfa/totp/setup', reauth(password)).then((r) => r.data),
  totpConfirm: (code: string, name?: string) =>
    api
      .post<MfaConfirmResult>('/auth/mfa/totp/confirm', name ? { code, name } : { code })
      .then((r) => r.data),
  /** `passkey`: a discoverable credential with user verification that can sign in alone. */
  webauthnRegisterOptions: (password?: string, passkey = false) =>
    api
      .post<WebauthnOptions>(
        '/auth/mfa/webauthn/register/options',
        passkey ? { ...reauth(password), passkey: true } : reauth(password),
      )
      .then((r) => r.data),
  webauthnRegisterVerify: (body: { state: string; name: string; credential: Record<string, unknown> }) =>
    api.post<MfaConfirmResult>('/auth/mfa/webauthn/register/verify', body).then((r) => r.data),
  removeFactor: (factor_id: string, password?: string) =>
    api
      .post<MfaStatus>(`/auth/mfa/factors/${encodeURIComponent(factor_id)}/remove`, reauth(password))
      .then((r) => r.data),
  regenerateRecoveryCodes: (password?: string) =>
    api
      .post<{ recovery_codes: string[] }>('/auth/mfa/recovery-codes', reauth(password))
      .then((r) => r.data),
  /** Second sign-in step after a 401 `mfa_required`; answers like /auth/login. */
  loginMfa: (body: LoginMfaRequest) =>
    api.post<TokenPair>('/auth/login/mfa', body).then((r) => r.data),
  loginWebauthnOptions: (mfa_token: string) =>
    api.post<WebauthnOptions>('/auth/login/mfa/webauthn/options', { mfa_token }).then((r) => r.data),
  /** Password-less sign-in: a challenge any passkey for this site may answer. */
  passkeyOptions: () => api.post<WebauthnOptions>('/auth/passkey/options', {}).then((r) => r.data),
  /** Answers like /auth/login; the passkey counts as both steps. */
  passkeyLogin: (body: { state: string; credential: Record<string, unknown> }) =>
    api.post<TokenPair>('/auth/passkey/login', body).then((r) => r.data),
};

// ───────────────────────────── workspace roles, group mappings, security policy

export const workspaceRolesApi = {
  catalogue: (workspace_id: string) =>
    api.get<PermissionCatalogue>(`/workspaces/${workspace_id}/permissions`).then((r) => r.data),
  myPermissions: (workspace_id: string) =>
    api.get<MyPermissions>(`/workspaces/${workspace_id}/my-permissions`).then((r) => r.data),
  list: (workspace_id: string) =>
    api.get<CustomRole[]>(`/workspaces/${workspace_id}/roles`).then((r) => r.data),
  create: (workspace_id: string, body: CustomRoleWrite) =>
    api.post<CustomRole>(`/workspaces/${workspace_id}/roles`, body).then((r) => r.data),
  update: (workspace_id: string, role_id: string, body: Partial<CustomRoleWrite>) =>
    api.patch<CustomRole>(`/workspaces/${workspace_id}/roles/${role_id}`, body).then((r) => r.data),
  remove: (workspace_id: string, role_id: string) =>
    api.delete<void>(`/workspaces/${workspace_id}/roles/${role_id}`).then((r) => r.data),
  groupMappings: (workspace_id: string) =>
    api.get<GroupMappings>(`/workspaces/${workspace_id}/group-mappings`).then((r) => r.data),
  saveGroupMappings: (workspace_id: string, mappings: GroupMapping[]) =>
    api
      .put<GroupMappings>(`/workspaces/${workspace_id}/group-mappings`, { mappings })
      .then((r) => r.data),
  securityPolicy: (workspace_id: string) =>
    api.get<SecurityPolicy>(`/workspaces/${workspace_id}/security-policy`).then((r) => r.data),
  saveSecurityPolicy: (workspace_id: string, body: SecurityPolicy) =>
    api.put<SecurityPolicy>(`/workspaces/${workspace_id}/security-policy`, body).then((r) => r.data),
};

// ───────────────────────────── SAML single sign-on + SCIM provisioning

export const samlApi = {
  /** `null` until the workspace has a SAML configuration. */
  get: (workspace_id: string) =>
    api.get<SamlConfig | null>(`/workspaces/${workspace_id}/saml`).then((r) => r.data ?? null),
  save: (workspace_id: string, body: SamlConfigWrite) =>
    api.put<SamlConfig>(`/workspaces/${workspace_id}/saml`, body).then((r) => r.data),
  remove: (workspace_id: string) =>
    api.delete<void>(`/workspaces/${workspace_id}/saml`).then((r) => r.data),
  /** Our SP values (entity ID, ACS URL, …); available before anything is saved. */
  serviceProvider: (workspace_id: string) =>
    api.get<SamlServiceProvider>(`/workspaces/${workspace_id}/saml/service-provider`).then((r) => r.data),
  /** Parse identity-provider metadata (pasted XML or a URL); nothing is saved. */
  parseMetadata: (workspace_id: string, body: { xml?: string; url?: string }) =>
    api
      .post<SamlMetadataResult>(`/workspaces/${workspace_id}/saml/metadata`, body)
      .then((r) => r.data),
};

export const scimApi = {
  list: (workspace_id: string) =>
    api.get<ScimTokenList>(`/workspaces/${workspace_id}/scim-tokens`).then((r) => r.data),
  create: (workspace_id: string, name: string) =>
    api.post<ScimTokenCreated>(`/workspaces/${workspace_id}/scim-tokens`, { name }).then((r) => r.data),
  revoke: (workspace_id: string, token_id: string) =>
    api.delete<void>(`/workspaces/${workspace_id}/scim-tokens/${token_id}`).then((r) => r.data),
};

// ───────────────────────────── managed compute (Kubernetes pools, quotas)

export const computePoolsApi = {
  overview: (ws: string) => api.get<ComputeOverview>(`/workspaces/${ws}/compute`).then((r) => r.data),
  createCluster: (ws: string, body: ComputeClusterCreate) =>
    api.post<ComputeCluster>(`/workspaces/${ws}/compute/clusters`, body).then((r) => r.data),
  deleteCluster: (ws: string, id: string) =>
    api.delete<void>(`/workspaces/${ws}/compute/clusters/${id}`).then((r) => r.data),
  checkCluster: (ws: string, id: string) =>
    api.post<ComputeClusterCheck>(`/workspaces/${ws}/compute/clusters/${id}/check`).then((r) => r.data),
  createPool: (ws: string, body: ComputePoolWrite) =>
    api.post<ComputePool>(`/workspaces/${ws}/compute/pools`, body).then((r) => r.data),
  updatePool: (ws: string, id: string, body: ComputePoolWrite) =>
    api.patch<ComputePool>(`/workspaces/${ws}/compute/pools/${id}`, body).then((r) => r.data),
  deletePool: (ws: string, id: string) =>
    api.delete<void>(`/workspaces/${ws}/compute/pools/${id}`).then((r) => r.data),
  nodes: (ws: string, id: string) =>
    api.get<ComputePoolNode[]>(`/workspaces/${ws}/compute/pools/${id}/nodes`).then((r) => r.data),
  queue: (ws: string, id: string) =>
    api.get<ComputeQueueItem[]>(`/workspaces/${ws}/compute/pools/${id}/queue`).then((r) => r.data),
  scaleDown: (ws: string, id: string) =>
    api.post<{ stopped: number }>(`/workspaces/${ws}/compute/pools/${id}/scale-down`).then((r) => r.data),
  usage: (ws: string) => api.get<ComputeUsage>(`/workspaces/${ws}/compute/usage`).then((r) => r.data),
  putQuota: (projectId: string, body: ProjectComputeQuotaWrite) =>
    api.put<ProjectComputeQuota>(`/projects/${projectId}/compute-quota`, body).then((r) => r.data),
  deleteQuota: (projectId: string) =>
    api.delete<void>(`/projects/${projectId}/compute-quota`).then((r) => r.data),
};

/** SQL editor: read-only runs on a connection or an uploaded file, visual designs, saved queries. */
export const queriesApi = {
  run: (workspace_id: string, body: QueryRunBody) =>
    api.post<QueryResult>(`/workspaces/${workspace_id}/queries/run`, body, { timeout: 150_000 }).then((r) => r.data),
  compile: (
    workspace_id: string,
    body: QuerySource & { spec: QuerySpec; parameters?: QueryParamDef[] },
  ) =>
    api
      .post<{ sql: string; dialect: string }>(`/workspaces/${workspace_id}/queries/compile`, body)
      .then((r) => r.data),
  schema: (workspace_id: string, source: QuerySource) =>
    api
      .get<QuerySchema>(`/workspaces/${workspace_id}/queries/schema`, {
        params: { connection_id: source.connection_id ?? undefined, data_source_id: source.data_source_id ?? undefined },
      })
      .then((r) => r.data),
  columns: (workspace_id: string, connection_id: string, table: string) =>
    api
      .get<{ table: string; columns: QueryColumn[] }>(`/workspaces/${workspace_id}/queries/schema/columns`, {
        params: { connection_id, table },
      })
      .then((r) => r.data.columns),
  saved: {
    list: (workspace_id: string, params: { q?: string } = {}) =>
      api
        .get<{ items: SavedQuery[]; total: number }>(`/workspaces/${workspace_id}/queries/saved`, { params })
        .then((r) => r.data),
    get: (workspace_id: string, id: string) =>
      api.get<SavedQuery>(`/workspaces/${workspace_id}/queries/saved/${id}`).then((r) => r.data),
    create: (workspace_id: string, body: SavedQueryCreate) =>
      api.post<SavedQuery>(`/workspaces/${workspace_id}/queries/saved`, body).then((r) => r.data),
    update: (workspace_id: string, id: string, body: Partial<SavedQueryCreate>) =>
      api.patch<SavedQuery>(`/workspaces/${workspace_id}/queries/saved/${id}`, body).then((r) => r.data),
    remove: (workspace_id: string, id: string) =>
      api.delete<void>(`/workspaces/${workspace_id}/queries/saved/${id}`).then((r) => r.data),
    versions: (workspace_id: string, id: string) =>
      api
        .get<{ items: SavedQueryVersion[]; current: number }>(`/workspaces/${workspace_id}/queries/saved/${id}/versions`)
        .then((r) => r.data),
    run: (
      workspace_id: string,
      id: string,
      body: { params?: Record<string, unknown>; limit?: number | null },
      version?: number,
    ) =>
      api
        .post<QueryResult>(`/workspaces/${workspace_id}/queries/saved/${id}/run`, body, {
          params: { version },
          timeout: 150_000,
        })
        .then((r) => r.data),
  },
};

// ───────────────────────────── predictions and model health as data (pred-to-data)

export const predSinkApi = {
  get: (deployment_id: string) =>
    api.get<PredSink>(`/deployments/${deployment_id}/prediction-sink`).then((r) => r.data),
  put: (deployment_id: string, body: PredSinkBody) =>
    api.put<PredSink>(`/deployments/${deployment_id}/prediction-sink`, body).then((r) => r.data),
  disable: (deployment_id: string) =>
    api.delete<PredSink>(`/deployments/${deployment_id}/prediction-sink`).then((r) => r.data),
  sync: (deployment_id: string) =>
    api
      .post<PredSink & { result: Record<string, unknown> }>(`/deployments/${deployment_id}/prediction-sink/sync`)
      .then((r) => r.data),
  rows: (deployment_id: string, limit = 20) =>
    api
      .get<PredSinkRows>(`/deployments/${deployment_id}/prediction-sink/rows`, { params: { limit } })
      .then((r) => r.data),
  health: (deployment_id: string, days = 30) =>
    api.get<DeploymentHealth>(`/deployments/${deployment_id}/health`, { params: { days } }).then((r) => r.data),
  dashboard: (deployment_id: string, language: 'en' | 'es') =>
    api
      .post<{ dashboard_id: string; title: string }>(
        `/deployments/${deployment_id}/prediction-sink/dashboard`,
        undefined,
        { params: { language } },
      )
      .then((r) => r.data),
  destinations: (deployment_id: string) =>
    api
      .get<{ items: PredSinkDestination[]; kinds: string[] }>(`/deployments/${deployment_id}/prediction-sink/destinations`)
      .then((r) => r.data),
  addDestination: (deployment_id: string, body: PredDestinationBody) =>
    api
      .post<PredSinkDestination>(`/deployments/${deployment_id}/prediction-sink/destinations`, body)
      .then((r) => r.data),
  patchDestination: (id: string, body: Partial<PredDestinationBody>) =>
    api.patch<PredSinkDestination>(`/prediction-sink-destinations/${id}`, body).then((r) => r.data),
  removeDestination: (id: string) =>
    api.delete<void>(`/prediction-sink-destinations/${id}`).then((r) => r.data),
  push: (id: string) =>
    api
      .post<{ result: Record<string, unknown>; destination: PredSinkDestination }>(
        `/prediction-sink-destinations/${id}/push`,
      )
      .then((r) => r.data),
  workspace: (workspace_id: string) =>
    api
      .get<{ items: PredSinkListItem[]; limits: PredSinkLimits }>(`/workspaces/${workspace_id}/prediction-sinks`)
      .then((r) => r.data),
  writeBack: (workspace_id: string, connection_id: string) =>
    api
      .get<PredWriteBack>(`/workspaces/${workspace_id}/connections/${connection_id}/write-back`)
      .then((r) => r.data),
  setWriteBack: (
    workspace_id: string,
    connection_id: string,
    body: { enabled: boolean; allowed_schema?: string | null },
  ) =>
    api
      .put<PredWriteBack>(`/workspaces/${workspace_id}/connections/${connection_id}/write-back`, body)
      .then((r) => r.data),
};

/** Live co-editing of a notebook (collab-notebooks). */
export const collabApi = {
  status: (notebook_id: string) =>
    api.get<CollabStatus>(`/notebooks/${notebook_id}/collab/status`).then((r) => r.data),
  ticket: (notebook_id: string) =>
    api.post<CollabTicket>(`/notebooks/${notebook_id}/collab/ticket`).then((r) => r.data),
  snapshot: (notebook_id: string, content: Record<string, unknown>, message?: string) =>
    api
      .post<{ version: number | null; changed: boolean }>(`/notebooks/${notebook_id}/collab/snapshot`, {
        content,
        message,
      })
      .then((r) => r.data),
  restore: (notebook_id: string, version: number) =>
    api
      .post<{ restored_from: number; epoch: number; version: number | null }>(
        `/notebooks/${notebook_id}/collab/restore`,
        { version },
      )
      .then((r) => r.data),
  comments: (notebook_id: string, params?: { cell_id?: string; resolved?: boolean }) =>
    api
      .get<{ items: CollabComment[]; total: number }>(`/notebooks/${notebook_id}/collab/comments`, { params })
      .then((r) => r.data),
  comment: (
    notebook_id: string,
    body: { cell_id: string; body: string; parent_id?: string | null; quote?: string | null },
  ) => api.post<CollabComment>(`/notebooks/${notebook_id}/collab/comments`, body).then((r) => r.data),
  editComment: (notebook_id: string, comment_id: string, body: { body?: string; resolved?: boolean }) =>
    api
      .patch<CollabComment>(`/notebooks/${notebook_id}/collab/comments/${comment_id}`, body)
      .then((r) => r.data),
  deleteComment: (notebook_id: string, comment_id: string) =>
    api.delete<void>(`/notebooks/${notebook_id}/collab/comments/${comment_id}`).then(() => undefined),
};
