/** Project / workflow visualization contracts (docs/architecture/workflow-visualization.md). Additive: legacy Task/Request are untouched. */
import type { TaskAudit } from "../auditLogic";

export type NodeKind = "task" | "subtask" | "consult" | "group" | "milestone" | "gate" | "wait" | "review";
export type NodeState =
  | "draft" | "pending" | "ready" | "running" | "awaiting_approval" | "waiting" | "needs_input"
  | "paused" | "blocked" | "done" | "skipped" | "failed" | "cancelled";
/** partial: it ended, but a person skipped a step and some objective was left without a result. */
export type ProjectStatus = "draft" | "planning" | "ready" | "running" | "paused" | "waiting_human" | "done" | "partial" | "failed" | "cancelled";
export type ProjectControl = "active" | "paused" | "cancelled";
export type Complexity = "S" | "M" | "L" | "XL";
export type Light = "green" | "amber" | "red";
export type Risk = "low" | "medium" | "high";

export interface ProjectNode {
  id: string;
  project_id: string;
  objective_id: string;
  /** workflow / group node id (null for workflow groups themselves) */
  parent_id: string | null;
  kind: NodeKind;
  /** resolved text (project locale at creation); `title_key` re-localizes it until the user edits the title */
  title: string;
  title_key?: string;
  title_params?: Record<string, string>;
  agent_id: string | null;
  /** orchestrator task behind a launched leaf node (additive; used by the office to match tasks with project estimates) */
  task_id?: string;
  state: NodeState;
  attempt: number;
  max_attempts: number;
  progress: number;
  depends_on: string[];
  delegation_depth: number;
  delegation_chain: string[];
  /** topological layer: layout only, never capped */
  dag_level: number;
  wbs_path: string;
  complexity: Complexity;
  est_cost_usd: number;
  est_seconds: number;
  cost_usd: number;
  /** offsets in ms from project start (planned schedule, computed at launch) */
  plan_start_ms: number | null;
  plan_end_ms: number | null;
  started_at: string | null;
  finished_at: string | null;
  rev: number;
  approval_action?: string;
  /** a human skipped this failed node (W2) */
  skipped?: boolean;
  skip_reason?: string;
  /** left undone because a person skipped a step it depends on (needs your help) */
  omitted?: boolean;
  /** drive paths the node's task wrote */
  files?: string[];
  /** Q1: checkable criteria the output is reviewed against, and the verdict of that review */
  acceptance?: string[];
  review?: NodeReview | null;
  /** B7: the internal auditor's stamp when this node is a finished audit task */
  audit?: TaskAudit | null;
  /** added by this plan change (Q2) */
  plan_change_id?: string;
  /** replaced or removed by a plan change: out of the plan, state is cancelled (Q2) */
  superseded?: "replaced" | "removed";
  error?: string | null;
}

export type ReviewVerdict = "pass" | "rework" | "fail";
export interface NodeReview {
  verdict: ReviewVerdict;
  reasons: string[];
  criteria?: { criterion: string; met: boolean; note?: string }[];
  evidence?: string[];
  reviewer: string;
  reworks: number;
  rework_exhausted?: boolean;
  at?: string;
}
export type ReviewMode = "off" | "low_confidence" | "always";

export interface ProjectObjective { id: string; title: string; title_key?: string; title_params?: Record<string, string>; position: number }

export interface ProjectApproval {
  id: string; project_id: string; node_id: string; agent_id: string | null;
  action: string; title: string; details: string; risk: Risk;
  status: "pending" | "approved" | "rejected"; created_at: string; resolved_at: string | null;
  /** D3 (signed-in servers): whether the reader may decide it now, and the responsibles of its office who decide it. */
  can_decide?: boolean; approvers?: string[];
}

export interface BudgetPolicy { mode: "hard" | "soft"; warn_at: number[]; on_hard: "pause_and_ask" | "fail"; reserve_pct: number }

export interface ProjectEstimate {
  basis: "priors" | "calibrated";
  model: string;
  confidence: "low" | "medium" | "high";
  total: { p50_usd: number; p90_usd: number; calls: number };
  duration: { p50_seconds: number; p90_seconds: number; human_wait_seconds: number };
  by_objective: { id: string; p50_usd: number; p90_usd: number; nodes: number }[];
  by_agent: { agent_id: string; p50_usd: number; calls: number }[];
  warnings: { key: string; params?: Record<string, string | number> }[];
  /** Q3: total.p50_usd = tasks_usd + synthesis_usd; the planner is already spent (reported, not added) */
  breakdown?: { tasks_usd: number; synthesis_usd: number; synthesis_calls: number; synthesis_model: string; planner_usd: number; planner_calls: number };
  /** Q3: task cost by the model each agent is routed to; priced=false keeps the deepseek-chat prior */
  by_model?: { model: string; p50_usd: number; calls: number; priced: boolean }[];
}

export interface ProjectSummary {
  id: string; name: string; name_key?: string; goal: string;
  status: ProjectStatus; control: ProjectControl;
  template_id: string | null;
  budget_usd: number; spent_usd: number;
  tasks_done: number; tasks_total: number; running: number; awaiting: number; failed: number;
  /** the batch (one template for many customers) the project belongs to */
  batch_id?: string;
  /** Office it belongs to (absent = General). */
  office_id?: string;
  /** F1: the company goal it contributes to (older backends omit it) */
  goal_id?: string;
  /** tasks whose agent asked a person and waits for the answer (older backends omit it) */
  needs_input?: number;
  light: Light;
  created_at: string; started_at: string | null; finished_at: string | null; deadline_at: string | null;
  objectives_count: number;
  /** highest budget early-warning threshold already crossed, as a fraction (0.8 = 80%); absent when none (W5) */
  budget_warn_pct?: number;
}

export interface ProjectDetail {
  project: ProjectSummary;
  objectives: ProjectObjective[];
  nodes: ProjectNode[];
  approvals: ProjectApproval[];
  budget: BudgetPolicy;
  estimate: ProjectEstimate | null;
  structure_version: number;
  max_parallel: number;
  /** while the hierarchical planner is still producing nodes */
  planning: { done: number; total: number } | null;
  /** how the plan of a goal-based project was produced; failures and fallbacks are shown, never silent */
  planner?: PlannerInfo | null;
  /** Q1: quality-review setting; absent = off */
  quality?: { review: ReviewMode } | null;
  /** H1: the data the project needs and what was provided; absent when the template needs none */
  inputs?: ProjectInputs | null;
}

// ---- H1: project inputs ("Antes de empezar") ----
export type InputKind = "file" | "folder" | "text" | "number" | "select";
export interface InputFileRef { path: string; name: string; size: number; source: "upload" | "drive" | "demo"; added_by?: string; added_at: string }
export interface ProjectInputItem {
  key: string; label: string; description: string; kind: InputKind; accept?: string[]; required: boolean; example?: string;
  options?: string[]; min_files?: number; files: InputFileRef[]; value?: string; satisfied: boolean;
}
export interface ProjectInputs {
  folder?: string; items: ProjectInputItem[]; missing: string[]; ready: boolean;
  waived?: { by?: string; at: string; missing: string[] } | null; demo_set?: string; demo_used?: boolean;
}

export interface PlannerInfo {
  mode: "hierarchical" | "flat" | "generic";
  status: "ok" | "running" | "degraded" | "failed";
  /** stable reason: planner_unavailable | planner_timeout | planner_invalid | budget_exceeded | no_runtime | no_agents | planner_interrupted | phases_failed */
  code?: string;
  message?: string;
  fell_back_from?: string;
  phases?: number;
  tasks?: number;
  failed_phases?: string[];
}

export type TemplateParamType = "text" | "number" | "list";
export type TemplateCategory = "finance" | "operations" | "legal" | "sales" | "marketing" | "hr" | "it" | "compliance" | "general";
export interface TemplateParam {
  key: string; label_key?: string; label?: string; default: string; default_key?: string;
  type?: TemplateParamType; item_name?: string; min?: number; max?: number;
}
export interface TemplateNode {
  key: string; kind?: NodeKind; title_key: string; title?: string; description?: string; agent?: string; complexity?: Complexity;
  acceptance?: string[]; deps?: string[]; secs?: number;
  approval?: { action: string; risk: Risk };
  /** the agent delegates a subtask to another agent at runtime (fork/join, delegation_depth+1) */
  delegate?: { agent: string; title_key: string; complexity?: Complexity };
  fail_once?: boolean;
}
/** `repeat`: list parameter keys; the block is repeated once per item (two lists = cartesian product). A dependency "key^list" = same block, previous item of that list. */
export interface TemplateWorkflow { key: string; title_key: string; title?: string; nodes: TemplateNode[]; repeat?: string[] }
export interface TemplateObjective { key: string; title_key: string; title?: string; workflows: TemplateWorkflow[] }
/** size of a template at its default and at its maximum parameters */
export interface TemplateStat { objectives: number; tasks: number; tasks_max: number; gates: number }
export interface ProjectTemplate {
  id: string; key: string; version: number; name_key?: string; name: string; description_key?: string; description: string;
  params: TemplateParam[]; objectives: TemplateObjective[]; builtin: boolean;
  budget_hint?: { p50_usd: number; p90_usd: number; basis: "priors" | "calibrated" };
  // organization templates (all additive)
  category?: TemplateCategory | string; shared?: boolean; forked_from?: string; created_by?: string; updated_by?: string;
  created_at?: string; updated_at?: string; stats?: TemplateStat;
  /** H1: the data the template needs (labels already in the user's language) */
  inputs?: { key: string; label: string; description: string; kind: InputKind; accept?: string[]; required: boolean; example?: string }[];
  demo_set?: string;
}

// ---- customizable templates: what the builder sends and the API answers ----
export interface TemplateInputParam { key: string; label: string; type: TemplateParamType; item_name?: string; min?: number; max?: number; default: string }
export interface TemplateInputNode {
  key: string; kind?: "task" | "gate" | "milestone" | "wait"; title: string; description?: string; agent?: string; complexity?: Complexity;
  acceptance?: string[]; deps?: string[]; approval?: { action: string; risk: Risk };
}
export interface TemplateInput {
  name: string; description: string; category: string; shared?: boolean;
  params: TemplateInputParam[];
  objectives: { key: string; title: string; workflows: { key: string; title: string; repeat?: string[]; nodes: TemplateInputNode[] }[] }[];
  base_version?: number; note?: string;
}
export interface TemplateIssue { severity: "error" | "warn"; node_id?: string; code: string }
export interface TemplateValidation { ok: boolean; issues: TemplateIssue[] }
export interface TemplatePreviewRequest { template_id?: string; template?: TemplateInput; params?: Record<string, string>; goal?: string; locale?: string }
export interface TemplatePreview {
  name: string; tasks: number; gates: number; workflows: number; objectives: number; nodes: number;
  /** longest dependency chain */
  levels: number;
  /** widest level */
  parallel: number;
  agents: string[];
  estimate?: (Pick<ProjectEstimate, "total"> & Partial<ProjectEstimate>) | null;
  issues: TemplateIssue[];
  sample?: string[];
}
export interface TemplateVersionInfo { template_id: string; version: number; name: string; saved_by: string; saved_at: string; note?: string }
export interface SaveTemplateOpts { name?: string; description?: string; category?: string; shared?: boolean }

export interface ProjectHealth {
  project_id: string; computed_at: string; light: Light;
  progress: { tasks_done: number; tasks_total: number; weighted_pct: number };
  schedule: { deadline_at: string | null; eta_p50: string | null; eta_p90: string | null; slip_seconds_p50: number | null; calibration_factor?: number; calibration_samples?: number };
  critical_path: { length_seconds: number; node_ids: string[]; blocked_on_human: number };
  budget: { limit_usd: number; spent_usd: number; burn_usd_per_h: number; forecast_at_completion_usd: number; forecast_p90_usd: number; warning: "none" | "p90_near_limit" | "over" };
  waiting_human: { count: number; oldest_age_seconds: number; blocking_critical: number };
  risks: { kind: "retry" | "agent_saturated" | "failed"; node_ids: string[]; agent_id?: string; count: number }[];
  by_objective: { id: string; pct: number; state: NodeState | "running" | "done"; spent_usd: number }[];
}

/** WS-like frames for the projects channel (project.created / status_changed / delta / plan.draft_progress). */
export interface ProjectFrame {
  type: "project.created" | "project.status_changed" | "project.delta" | "project.budget_warning" | "plan.draft_progress";
  payload: {
    project: ProjectSummary;
    nodes?: ProjectNode[];
    objectives?: ProjectObjective[];
    approvals?: ProjectApproval[];
    planning?: { done: number; total: number } | null;
    structure_version?: number;
    estimate?: ProjectEstimate | null;
    removed_node_ids?: string[];
  };
}

export type PlanOp =
  | { op: "update"; id: string; fields: { title?: string; agent_id?: string; acceptance?: string[] } }
  | { op: "set_quality"; id?: string; fields: { review: ReviewMode } };

export interface NewProjectBody { goal: string; template_id?: string; params?: Record<string, string>; budget_usd?: number; /** F1: the company goal the project contributes to */ goal_id?: string; /** the office it is created from */ office_id?: string }
export interface LaunchBody { approved_budget_usd: number; acknowledge_underbudget?: boolean; max_parallel?: number; proceed_without_inputs?: boolean }
export type ControlAction = "pause" | "resume" | "cancel";

// ---- Q2: plan changes (mid-flight replanning) ----
export interface ProposedTask { key: string; title: string; description?: string; agent_id?: string; complexity?: string; depends_on?: string[]; parent_id?: string }
export interface PlanChangeOp {
  op: "add_task" | "replace_task" | "remove_pending_task" | "update_pending_task";
  node_id?: string;
  tasks?: ProposedTask[];
  fields?: { title?: string; agent_id?: string; description?: string };
}
export interface PlanChangeImpact {
  added: number; replaced: number; removed: number; updated: number;
  est_cost_delta_usd: number; est_seconds_delta: number; projected_cost_usd: number; budget_usd: number; exceeds_budget: boolean; nodes_after: number;
}
export interface PlanChange {
  id: string; project_id: string;
  proposed_by: "agent" | "human"; actor: string;
  source: "suggested_tasks" | "replan" | "manual"; source_node_id?: string;
  reason: string; ops: PlanChangeOp[];
  status: "pending" | "approved" | "rejected" | "applied";
  impact: PlanChangeImpact; risk: Risk;
  approval_id?: string; required_approvals?: number; approvals?: number;
  decided_by?: string; applied_at?: string; error?: string; created_at: string;
}
