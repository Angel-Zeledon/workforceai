export type AgentState =
  | "idle" | "thinking" | "working" | "waiting" | "talking"
  | "reviewing" | "blocked" | "awaiting_approval" | "completed" | "error";

export interface AgentMetrics { tasks_completed: number; tasks_pending: number; avg_seconds: number; cost_usd: number }
export interface Agent {
  id: string; name: string; role: string; title: string; description: string;
  state: AgentState; activity: string; current_task_id: string | null; progress: number;
  tools: string[]; permissions: string[];
  autonomy: "suggest" | "approve_each" | "rules" | "autonomous";
  metrics: AgentMetrics;
}
export interface StructuredOutput {
  summary: string; findings: string[]; metrics: Record<string, string | number>;
  hypotheses: string[]; evidence: string[]; recommendations: string[];
  confidence: number; suggested_tasks: string[];
  /** B6 evidence chain: figures and their sources, checked by the backend (optional, additive) */
  citations?: import("./evidenceLogic").Citation[];
  /** What the task really read, recorded by the backend; `no_sources` flags a financial deliverable that read nothing */
  sources?: import("./sourcesLogic").OutputSource[] | null;
  no_sources?: boolean;
  reviewed_by?: import("./sourcesLogic").OutputReviewer[] | null;
  /** How each figure stands (sourced / calculated / unsupported), set by the backend after the evidence check */
  signals?: import("./answerSourcesLogic").ReviewSignals | null;
  /** The steps of the analysis as the agent declared them (not checked by the platform) */
  method?: string[];
}
export type TaskStatus = "pending" | "running" | "blocked" | "awaiting_approval" | "needs_input" | "done" | "failed";
export interface Task {
  id: string; request_id: string; workflow_id: string | null; title: string; description: string;
  agent_id: string; status: TaskStatus; depends_on: string[]; parent_task_id: string | null;
  created_at: string; started_at: string | null; finished_at: string | null; output: StructuredOutput | null;
  /** plain-language reason why this agent got the task (task.created.assigned_reason) */
  assigned_reason?: string | null;
  /** Office the request was made from (absent = General). */
  office_id?: string;
  /** Temporary helpers: this task is one part of a helper group (never an employee). Absent = a normal task. */
  helper?: { group_id: string; index: number; total: number; label: string };
}
export type MessageKind = "chat" | "delegation" | "consult" | "answer" | "system";
export interface Message {
  id: string; conversation_id: string; from: string; to: string; kind: MessageKind;
  text: string; task_id: string | null; ts: string;
  /** Office of the conversation turn (absent = General). */
  office_id?: string;
}
export interface Conversation { id: string; title: string; participants: string[]; request_id: string | null; last_message_at: string }
export interface Approval {
  id: string; task_id: string; agent_id: string; action: string; title: string; details: string;
  risk: "low" | "medium" | "high"; status: "pending" | "approved" | "rejected";
  /** Office of its request (absent = General). */
  office_id?: string;
  created_at: string; resolved_at: string | null;
  /** Governance (optional: older backends omit them). */
  required_approvals?: number; required_role?: string; requested_by?: string;
  /** Delegation of authority: the level an unanswered approval has gone up to (0 = its first approver) and the business approver the rule named. */
  /** Nobody else can decide it: the reader who asked for it may approve it themselves, leaving a reason (flagged for the direction). */
  self_only?: boolean;
  escalation_level?: number; levels?: number; approver_kind?: string; approver_ref?: string;
  decisions?: { by: string; role?: string; note?: string; ts: string; by_name?: string; via?: string; self_approved_no_other?: boolean; on_behalf_of?: { id: string; name?: string }[] }[];
  /** Standing approvals: set by the server only for internal, reversible actions of a project. */
  tool?: string; project_id?: string; standing_eligible?: boolean;
  /** The rule that asked for it (policy engine rule id) and, for connection-backed actions, the gateway context (flags). */
  policy_rule?: string; context?: { flags?: unknown; [k: string]: unknown };
  /** D3 (signed-in servers): whether the reader may decide it now, and the responsibles of its office who decide it. */
  can_decide?: boolean; approvers?: string[];
  /** Substitute approver: the absent responsibles the reader decides it for ("Aprobando en nombre de Ana"). */
  on_behalf_of?: { id: string; name?: string }[];
}

/** Devil's advocate (B8): the advisory review of a high-risk approval. Never a decision. */
export interface Counterargument {
  approval_id: string; counterargument: string; risks: string[]; checks: string[];
  advisory: boolean; cached?: boolean; cost_usd: number; created_at: string; model?: string;
}

/** Team debate (B5, docs/architecture/team-debates.md): advisory, and every turn is untrusted model output. */
export type DebateTurnKind = "position" | "objection" | "synthesis";
export interface DebateTurn { seq: number; agent_id: string; kind: DebateTurnKind; text: string }
export interface Debate {
  id: string; topic: string; trigger: "planner_decision" | "user_request"; request_id?: string; task_id?: string;
  options: string[]; participants: string[]; turns: DebateTurn[];
  synthesis: { choice: string; rationale: string; dissent: string[] };
  status: "done" | "failed" | "running"; fail_code?: string; max_turns: number; locale?: string; model?: string; provider?: string;
  cost_usd: number; created_by?: string; created_at: string; advisory: boolean; untrusted: boolean;
}

/** "Always allow this kind of action in this project" (docs/architecture/06-permisos-autonomia.md). */
export interface StandingApproval {
  id: string; project_id: string; agent_id: string; tool: string; action: string; approval_id?: string;
  created_by: string; created_at: string; expires_at: string; revoked_at?: string; revoked_by?: string;
  use_count: number; last_used_at?: string; status: "active" | "revoked" | "expired";
}
export interface Report {
  id: string; request_id: string; title: string; summary: string;
  sections: { heading: string; body: string }[]; contributors: string[]; cost_usd: number; created_at: string;
  /** F1: the company goal the request contributes to (absent when it points to none) */
  goal?: { id: string; title: string; status: string; office_name?: string };
}
export interface ActivityItem { id: string; ts: string; agent_id: string | null; kind: string; text: string; code?: string; ref?: string; key_source?: string }
export type RequestStatus =
  | "planning" | "running" | "awaiting_approval" | "awaiting_confirmation" | "paused" | "done" | "failed" | "cancelled";
export interface Request {
  id: string; text: string; status: RequestStatus; created_at: string; report_id: string | null; cost_usd: number;
  /** Office it was asked from (absent = General). */
  office_id?: string;
  /** F1: the company goal it contributes to (only GET /requests/{id} carries them) */
  goal_id?: string; goal?: { id: string; title: string; status: string; office_name?: string };
}
export interface Metrics {
  tasks_active: number; tasks_done: number; approvals_pending: number;
  cost_usd: number; budget_usd: number; errors: number; requests_total: number;
}
export interface PlanTask { id: string; title: string; agent_id: string; depends_on: string[] }
export interface MemoryItem { key: string; value: string; scope: string }
export interface AgentDetail {
  agent: Agent; tasks: Task[]; conversations: Conversation[]; memory: MemoryItem[]; recent_activity: ActivityItem[];
}
export interface WsFrame {
  id: string; type: string; ts: string; org_id?: string; agent_id?: string; payload: any;
}
export interface ErrorItem { id: string; ts: string; agent_id: string | null; message: string; code?: string; ref?: string; key_source?: string }

/** Chat routing contract (docs/architecture/chat-routing.md): conversation is "office" or "agent:<id>". */
export type ChatConversationId = string;

/** Temporary helpers (docs/superpowers/specs/2026-11-23-ayudantes-temporales-design.md): one owner splits a request into parts. */
export type HelperGroupStatus = "proposed" | "running" | "joining" | "done" | "stopped" | "failed" | "declined";
export type HelperPartStatus = "pending" | "running" | "done" | "failed" | "stopped";
export interface HelperPart { index: number; label: string; task_id?: string; status?: HelperPartStatus | string }
export interface HelperGroup {
  id: string; request_id: string; owner_agent_id: string; mode: "position" | "free"; count: number; max_count: number; parallel: number;
  parts: HelperPart[]; estimate: { min_usd: number; max_usd: number }; cap_usd: number; spent_usd: number;
  status: HelperGroupStatus; accepted_by?: string;
}
/** A drive file a chat message points to (never content): what an agent produced or the user attached. */
export interface FileRef {
  file_id?: string; path: string; name: string; mime?: string; size?: number; version?: number;
  /** write: produced by an agent; attach: attached by the user */
  action?: "write" | "attach" | "edit" | string;
  /** edit (fs.edit): the version before the edit and the lines added / removed, for the chat card with Keep / Undo */
  from_version?: number; added?: number; removed?: number;
}
export interface ChatMessage {
  /** result of a slash command, rendered as a system card (local to this browser) */
  card?: import("./commands/registry").CmdResult & { command?: string; error?: boolean };
  id: string; conversation: ChatConversationId; turn_id: string | null; from: string; to: string;
  kind: MessageKind; text: string; reply_to: string | null; ts: string;
  /** A system line that announces a failure carries the failure code, its support reference and who owned the model key. */
  code?: string; ref?: string; key_source?: string;
  /** Office this message belongs to; messages without it are General's. */
  office_id?: string;
  /** optional: the agent redirects the topic to this colleague (offers a quick action) */
  handoff_to?: string | null;
  /** the folded result of a helpers group (rendered as a block, not as text) */
  helper_group_id?: string;
  /** drive files of this message (cards in the chat) */
  files?: FileRef[];
  /** the request this message created or reports on (deep link from the chat history) */
  request_id?: string | null;
  /** chat history: the agents this message belongs to (where it was routed), for the badges */
  agent_ids?: string[];
  /** E0: the person who wrote a user message (id and display name); absent for agents, the system and old history */
  author_id?: string;
  author_name?: string;
  /** the model that gave this answer: its provider and whether it runs inside the company's network (absent = not known) */
  model_provider?: string;
  model_local?: boolean;
  /** E0: 1:1 history written before private threads existed (shared with the whole organization, read-only) */
  shared_legacy?: boolean;
}
export type TurnIntent = "smalltalk" | "question" | "task";
export interface RouteResponder { agent_id: string; role: "primary" | "contributor"; reason: string }
export interface RouteDecision {
  turn_id: string; intent: TurnIntent; topic: string; responders: RouteResponder[]; ts: string;
  /** llm | rules | local | handoff */ source?: string;
  /** topic of another area: who it would be handed to (questions) / reassigned to (tasks) */
  consult?: { agent_id: string; reason?: string } | null;
}
