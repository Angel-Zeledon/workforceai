import { visibleRequestText } from "./requestText";
import { create } from "zustand";
import { api, toChatMessage } from "./api";
import type { QuestionItem } from "./questionsLogic";
import { registerRoleTemplates } from "./meta";
import { singleFlight } from "./singleFlight";
import { getLocale } from "./i18n-core";
import { useArtifacts } from "./artifacts";
import { isCostFrame, useCost } from "./cost";
import { isRewardsFrame, useRewards } from "./rewards";
import { isConnectionsFrame, useConnections } from "./connections/store";
import { useRituals } from "./rituals";
import { isShieldFrame, useShield } from "./shield";
import { isHelpersFrame, useHelpers } from "./helpers";
import { isRehearsalFrame, useRehearsal } from "./rehearsal";
import { LINK_IMPORT_EVENT, useLinkImportsLive } from "./linkImportsApi";
import { isNeedsYouFrame } from "./needsYouLogic";
import { refreshNeedsYou } from "./needsYou";
import type {
  ActivityItem, Agent, Approval, ChatMessage, Conversation, Debate, ErrorItem, Message, Metrics, PlanTask,
  Report, Request, RouteDecision, Task, WsFrame,
} from "./types";
import type { DebateClock } from "@/components/office/officeState";

const DEBATE_CLOCK_TTL = 10 * 60_000;
/** Keeps the clocks of recent debates only (the office plays one at a time; history lives in the meetings view). */
function pruneClocks(c: Record<string, DebateClock>, now: number): Record<string, DebateClock> {
  const out: Record<string, DebateClock> = {};
  for (const [k, v] of Object.entries(c)) if (now - v.startedAt < DEBATE_CLOCK_TTL) out[k] = v;
  return out;
}
const emptyDebate = (id: string, p: any): Debate => ({
  id, topic: String(p.topic ?? ""), trigger: p.trigger === "planner_decision" ? "planner_decision" : "user_request", request_id: p.request_id || undefined,
  task_id: p.task_id || undefined, options: [], participants: Array.isArray(p.participants) ? p.participants.map(String) : [], turns: [],
  synthesis: { choice: "", rationale: "", dissent: [] }, status: "running", max_turns: Number(p.max_turns) || 0, cost_usd: 0,
  created_at: new Date().toISOString(), advisory: true, untrusted: true,
});

/** file.activity: an agent listed, read, searched, wrote, moved or deleted a drive path. */
export interface FileActivity { agent_id: string; task_id?: string; action: string; path: string; ts: number }

export interface Link { id: string; from: string; to: string; kind: string; text: string; ts: number; /** from chat.message: bubble only, no 3D line */ chat?: boolean }

interface State {
  connected: boolean;
  loaded: boolean;
  mode: "office" | "dashboard";
  selectedAgentId: string | null;
  agents: Record<string, Agent>;
  agentOrder: string[];
  tasks: Record<string, Task>;
  requests: Record<string, Request>;
  plans: Record<string, PlanTask[]>;
  conversations: Record<string, Conversation>;
  messages: Record<string, Message[]>;
  /** 1:1 and office chat, keyed by "office" | "agent:<id>" */
  chat: Record<string, ChatMessage[]>;
  /** routing decisions by turn_id (who answers and why) */
  routes: Record<string, RouteDecision>;
  lastTurnId: string | null;
  /** text prefilled in a chat input (e.g. when jumping to a colleague's 1:1 chat with context) */
  drafts: Record<string, string>;
  setDraft: (conv: string, text: string) => void;
  /** who is typing per conversation: agent_id -> start ms (auto-expires) */
  typing: Record<string, Record<string, number>>;
  approvals: Record<string, Approval>;
  /** Needs your help: the questions agents asked people, by id (open ones drive the Pendientes tray). */
  questions: Record<string, QuestionItem>;
  loadQuestions: () => Promise<void>;
  reports: Record<string, Report>;
  activity: ActivityItem[];
  errors: ErrorItem[];
  metrics: Metrics | null;
  /** recent messages (agent<->agent, user<->agent) used by the 3D scene to draw lines/bubbles and to trigger consult walks */
  links: Link[];
  /** bumps on events relevant to an agent, used to refresh its detail panel */
  agentTick: Record<string, number>;
  /** bumps when an agent's trust ladder changed (agent.autonomy_changed, trust.proposal): the trust card reloads */
  trustTick: Record<string, number>;
  /** last file each agent touched in the drive (file.activity): path only, never content */
  files: Record<string, FileActivity>;
  /** team debates (B5) by id: advisory, the transcript is untrusted model output */
  debates: Record<string, Debate>;
  /** client clock of the debates seen live (debate.* frames): drives the meeting-room playback */
  debateClocks: Record<string, DebateClock>;
  loadDebates: () => Promise<void>;
  setMode: (m: "office" | "dashboard") => void;
  select: (id: string | null) => void;
  setConnected: (c: boolean) => void;
  loadAll: () => Promise<void>;
  loadMessages: (convId: string) => Promise<void>;
  loadChat: (conv: string) => Promise<void>;
  /** optimistic local echo of the user's own message until the backend echoes it */
  addLocalChat: (m: ChatMessage) => void;
  loadConversations: () => Promise<void>;
  apply: (f: WsFrame) => void;
}

function byId<T extends { id: string }>(arr: T[]): Record<string, T> {
  return Object.fromEntries(arr.map((x) => [x.id, x]));
}
const TERMINAL = ["done", "failed", "blocked"];

function deriveRequest(requestId: string, tasks: Record<string, Task>, reqs: Record<string, Request>) {
  const r = reqs[requestId];
  if (!r || r.status === "done" || r.status === "cancelled") return reqs; // a cancelled request stays cancelled (its tasks are blocked on purpose)
  const ts = Object.values(tasks).filter((t) => t.request_id === requestId);
  if (!ts.length) return reqs;
  let status = r.status;
  if (ts.some((t) => t.status === "awaiting_approval")) status = "awaiting_approval";
  else if (ts.every((t) => TERMINAL.includes(t.status)) && ts.some((t) => t.status === "failed" || t.status === "blocked")) status = "failed";
  else if (status === "planning" || status === "awaiting_approval") status = "running";
  return status === r.status ? reqs : { ...reqs, [requestId]: { ...r, status } };
}

const TYPING_TTL = 20000;
/** Merges chat messages by id, then drops the local optimistic echo once the real one (same text, same sender) arrived. */
function mergeChat(a: ChatMessage[], b: ChatMessage[]): ChatMessage[] {
  const map = new Map<string, ChatMessage>();
  [...a, ...b].forEach((m) => map.set(m.id, m));
  const all = Array.from(map.values()).sort((x, y) => +new Date(x.ts) - +new Date(y.ts));
  return all.filter((m) => !(m.id.startsWith("local:") && all.some((o) => o !== m && !o.id.startsWith("local:") && o.from === m.from && o.text === m.text && o.turn_id)));
}

let convTimer: ReturnType<typeof setTimeout> | null = null;

async function runLoadAll(set: (f: (s: State) => Partial<State>) => void, get: () => State): Promise<void> {
  async function safe<T>(p: Promise<T>, d: T): Promise<T> {
    try { return await p; } catch { return d; }
  }
  // The look of template-based roles (best effort) must be known before their agents render: it loads alongside the
  // lists (not before them) and the state is only set once all of it is in.
  const [agents, tasks, requests, conversations, approvals, reports, activity, metrics] = await Promise.all([
    safe(api.agents(), [] as Agent[]), safe(api.tasks(), [] as Task[]), safe(api.requests(), [] as Request[]),
    safe(api.conversations(), [] as Conversation[]), safe(api.approvals(), [] as Approval[]),
    safe(api.reports(), [] as Report[]), safe(api.activity(), [] as ActivityItem[]), safe(api.metrics(), null as Metrics | null),
    safe(api.roleTemplates(getLocale()).then(registerRoleTemplates), undefined),
  ]).then((r) => r.slice(0, 8) as [Agent[], Task[], Request[], Conversation[], Approval[], Report[], ActivityItem[], Metrics | null]);
  set((s) => ({
    loaded: true,
    agents: agents.length ? byId(agents) : s.agents,
    agentOrder: agents.length ? agents.map((a) => a.id) : s.agentOrder,
    tasks: { ...s.tasks, ...byId(tasks) },
    requests: { ...s.requests, ...byId(requests.map((r) => ({ ...r, text: visibleRequestText(r.text) }))) },
    conversations: { ...s.conversations, ...byId(conversations) },
    approvals: { ...s.approvals, ...byId(approvals) },
    reports: { ...s.reports, ...byId(reports) },
    activity: activity.length ? [...activity].sort((a, b) => +new Date(b.ts) - +new Date(a.ts)) : s.activity,
    metrics: metrics ?? s.metrics,
  }));
  void get().loadQuestions();
}

export const useStore = create<State>((set, get) => ({
  connected: false, loaded: false, mode: "office", selectedAgentId: null,
  agents: {}, agentOrder: [], tasks: {}, requests: {}, plans: {}, conversations: {}, messages: {}, chat: {}, routes: {}, lastTurnId: null, typing: {}, drafts: {},
  setDraft: (conv, text) => set((s) => ({ drafts: { ...s.drafts, [conv]: text } })),
  approvals: {}, questions: {}, reports: {}, activity: [], errors: [], metrics: null, links: [], agentTick: {}, trustTick: {}, files: {}, debates: {}, debateClocks: {},
  loadDebates: async () => {
    // stored debates are authoritative; one still running is only known from its debate.started frame
    try { const ds = await api.debates(); set((s) => ({ debates: { ...s.debates, ...byId(ds) } })); } catch { /* ignore */ }
  },

  setMode: (mode) => set({ mode }),
  select: (selectedAgentId) => set({ selectedAgentId }),
  setConnected: (connected) => set({ connected }),

  // Single-flight: the boot asks twice (right away, and when the socket opens); a load already on the way answers both.
  loadAll: singleFlight(() => runLoadAll(set, get)),
  loadQuestions: async () => {
    try { const qs = await api.questions("open"); set((s) => ({ questions: { ...Object.fromEntries(Object.entries(s.questions).filter(([, q]) => q.status !== "open")), ...byId(qs) } })); } catch { /* the backend may not offer questions */ }
  },
  loadConversations: async () => {
    try { const c = await api.conversations(); set((s) => ({ conversations: { ...s.conversations, ...byId(c) } })); } catch { /* ignore */ }
  },
  loadMessages: async (convId) => {
    try {
      const m = await api.messages(convId);
      set((s) => {
        const merged = byId([...m, ...(s.messages[convId] || [])]);
        return { messages: { ...s.messages, [convId]: Object.values(merged).sort((a, b) => +new Date(a.ts) - +new Date(b.ts)) } };
      });
    } catch { /* ignore */ }
  },

  loadChat: async (conv) => {
    try {
      const m = await api.chatHistory(conv);
      set((s) => ({ chat: { ...s.chat, [conv]: mergeChat(s.chat[conv] || [], m) } }));
    } catch { /* ignore */ }
  },
  addLocalChat: (m) => set((s) => ({ chat: { ...s.chat, [m.conversation]: mergeChat(s.chat[m.conversation] || [], [m]) } })),

  apply: (f) => {
    if (f.type.startsWith("artifact.")) { useArtifacts.getState().applyFrame(f); return; }
    if (isConnectionsFrame(f.type)) { useConnections.getState().applyFrame(f); return; }
    if (isRewardsFrame(f.type)) { useRewards.getState().applyFrame(f); return; }
    if (f.type === "provider.no_balance") useProviderAlert.setState({ noBalance: true });
    if (f.type === "provider.auth_failed") {
      const ks = (f.payload as { key_source?: string } | undefined)?.key_source;
      useProviderAlert.setState({ authFailed: ks === "own" ? "own" : "platform" });
    }
    if (f.type === "provider.no_vision") useProviderAlert.setState({ noVision: true });
    if (isNeedsYouFrame(f.type) || f.type === "hello") refreshNeedsYou(); // "Te necesitan": reload the badge (and the list when open)
    if (isHelpersFrame(f.type) || f.type === "hello") useHelpers.getState().applyFrame(f); // temporary helpers: groups + the helpers_enabled flag
    if (f.type === "hello") { useArtifacts.getState().load(); useConnections.getState().applyFrame(f); void useRewards.getState().load(); }
    if (isCostFrame(f.type)) useCost.getState().applyFrame(f);
    if (f.type === "ritual.held") useRituals.getState().applyFrame(f); // B4: participants walk to the meeting room
    if (isShieldFrame(f.type)) { useShield.getState().applyFrame(f); return; } // B10: shield over the desk + notice
    if (isRehearsalFrame(f.type)) { useRehearsal.getState().applyFrame(f); return; } // B9: rehearsal switches and log
    if (f.type === "hello") void useRehearsal.getState().load();
    if (f.type === LINK_IMPORT_EVENT) { useLinkImportsLive.getState().bump(); return; } // import from a link: new data landed
    const p = f.payload || {};
    const tick = (s: State, ids: (string | null | undefined)[]) => {
      const t = { ...s.agentTick };
      ids.forEach((i) => { if (i) t[i] = (t[i] || 0) + 1; });
      return t;
    };
    switch (f.type) {
      case "hello": {
        const agents: Agent[] = p.agents || [];
        set({ agents: byId(agents), agentOrder: agents.map((a) => a.id) });
        break;
      }
      case "request.received":
        set((s) => ({
          requests: {
            ...s.requests,
            [p.request_id]: s.requests[p.request_id] || { id: p.request_id, text: visibleRequestText(String(p.text ?? "")), status: "planning", created_at: f.ts, report_id: null, cost_usd: 0, ...(p.office_id ? { office_id: String(p.office_id) } : {}) },
          },
        }));
        break;
      case "request.completed":
        set((s) => {
          const r = s.requests[p.request_id];
          return r ? { requests: { ...s.requests, [p.request_id]: { ...r, status: "done" as const, report_id: p.report_id ?? r.report_id } } } : {};
        });
        break;
      case "request.status_changed":
        // cost control: awaiting_confirmation / paused and the way back to running
        set((s) => {
          const r = s.requests[p.request_id];
          return r && p.status ? { requests: { ...s.requests, [p.request_id]: { ...r, status: p.status } } } : {};
        });
        break;
      case "plan.created":
        set((s) => {
          const reqs = s.requests[p.request_id]
            ? { ...s.requests, [p.request_id]: { ...s.requests[p.request_id], status: "running" as const } }
            : s.requests;
          return { plans: { ...s.plans, [p.request_id]: p.tasks || [] }, requests: reqs };
        });
        break;
      case "agent.state_changed": {
        const id: string = p.agent_id || f.agent_id || "";
        set((s) => {
          const a = s.agents[id];
          if (!a) return {};
          return {
            agents: { ...s.agents, [id]: { ...a, state: p.state, activity: p.activity ?? "", current_task_id: p.task_id ?? null, progress: p.progress ?? 0 } },
            agentTick: tick(s, [id]),
          };
        });
        break;
      }
      case "task.created": case "task.started": case "task.completed": case "task.failed": case "task.blocked": case "task.needs_input": case "task.reassigned": {
        const t0: Task = p.task;
        if (!t0) break;
        set((s) => {
          const reason = t0.assigned_reason ?? (f.type === "task.created" ? p.assigned_reason : undefined) ?? s.tasks[t0.id]?.assigned_reason;
          const t: Task = reason ? { ...t0, assigned_reason: reason } : t0;
          const tasks = { ...s.tasks, [t.id]: t };
          return { tasks, requests: deriveRequest(t.request_id, tasks, s.requests), agentTick: tick(s, [t.agent_id]) };
        });
        break;
      }
      case "message.sent": {
        const m: Message = p.message;
        if (!m) break;
        const known = !!get().conversations[m.conversation_id];
        // the user's own request text is already visible in the office chat: no duplicate bubble
        const echoed = m.from === "user" && (get().chat.office || []).some((c) => c.from === "user" && c.text === m.text);
        set((s) => {
          const conv = s.conversations[m.conversation_id] || {
            id: m.conversation_id, title: "Conversación", request_id: null, last_message_at: m.ts,
            participants: [m.from, m.to].filter((x) => x !== "user" && x !== "all" && x !== "system"),
          };
          const list = s.messages[m.conversation_id] || [];
          const now = Date.now();
          const links = echoed ? s.links : [...s.links.filter((l) => now - l.ts < 15000), { id: m.id, from: m.from, to: m.to, kind: m.kind, text: m.text, ts: now }];
          return {
            conversations: { ...s.conversations, [conv.id]: { ...conv, last_message_at: m.ts } },
            messages: list.some((x) => x.id === m.id) ? s.messages : { ...s.messages, [m.conversation_id]: [...list, m] },
            links,
            agentTick: tick(s, [m.from, m.to]),
          };
        });
        if (!known && !convTimer) {
          convTimer = setTimeout(() => { convTimer = null; get().loadConversations(); }, 600);
        }
        break;
      }
      case "chat.message": {
        const m = toChatMessage({ ...p, id: p.id ?? p.message_id ?? f.id, ts: p.ts ?? f.ts }, p.conversation ?? "office");
        const typingOff = (s: State) => {
          const cur = s.typing[m.conversation];
          if (!cur || !(m.from in cur)) return s.typing;
          const { [m.from]: _gone, ...rest } = cur;
          return { ...s.typing, [m.conversation]: rest };
        };
        set((s) => {
          const speaker = !["user", "all", "system"].includes(m.from);
          const now = Date.now();
          const links = speaker
            ? [...s.links.filter((l) => now - l.ts < 15000), { id: m.id, from: m.from, to: m.to, kind: m.kind === "system" ? "chat" : m.kind, text: m.text, ts: now, chat: true }]
            : s.links;
          return {
            chat: { ...s.chat, [m.conversation]: mergeChat(s.chat[m.conversation] || [], [m]) },
            typing: typingOff(s), links, agentTick: tick(s, [m.from, m.to]),
          };
        });
        break;
      }
      case "chat.typing":
        set((s) => {
          const conv: string = p.conversation, id: string = p.agent_id;
          if (!conv || !id) return {};
          const cur = { ...(s.typing[conv] || {}) };
          if (p.on) cur[id] = Date.now(); else delete cur[id];
          return { typing: { ...s.typing, [conv]: cur } };
        });
        break;
      case "route.decided": {
        const r: RouteDecision = { turn_id: p.turn_id, intent: p.intent, topic: p.topic ?? "", responders: p.responders || [], ts: f.ts, source: p.source, consult: p.consult ?? null };
        if (r.turn_id) set((s) => ({ routes: { ...s.routes, [r.turn_id]: r }, lastTurnId: r.turn_id }));
        break;
      }
      case "approval.requested": case "approval.resolved": {
        const a: Approval = p.approval;
        if (!a) break;
        set((s) => {
          const approvals = { ...s.approvals, [a.id]: a };
          const task = s.tasks[a.task_id];
          const requests = task ? deriveRequest(task.request_id, s.tasks, s.requests) : s.requests;
          return { approvals, requests, agentTick: tick(s, [a.agent_id]) };
        });
        break;
      }
      case "question.asked": case "question.resolved": case "question.reminder": {
        const q0 = p.question;
        if (!q0?.id) break;
        set((s) => {
          const prev = s.questions[q0.id];
          // the event carries the stored question; keep what the list added (task title, project name, can_answer)
          const q: QuestionItem = { ...(prev || { waiting_seconds: 0, for_me: false, can_answer: true }), ...q0, options: q0.options || [] };
          return { questions: { ...s.questions, [q.id]: q }, agentTick: tick(s, [q.agent_id]) };
        });
        if (f.type === "question.asked") setTimeout(() => { void get().loadQuestions(); }, 300); // enrich (titles, permissions)
        break;
      }
      case "report.created": {
        const r: Report = p.report;
        if (r) set((s) => ({ reports: { ...s.reports, [r.id]: r } }));
        break;
      }
      case "activity.logged": {
        const it: ActivityItem = p.item;
        if (it) set((s) => (s.activity.some((x) => x.id === it.id) ? {} : { activity: [it, ...s.activity].slice(0, 300), agentTick: tick(s, [it.agent_id]) }));
        break;
      }
      case "error":
        set((s) => ({
          errors: [{ id: f.id, ts: f.ts, agent_id: p.agent_id ?? f.agent_id ?? null, message: p.message || "", code: p.code, ref: p.ref, key_source: p.key_source }, ...s.errors].slice(0, 100),
        }));
        break;
      case "metrics.updated":
        if (p.metrics) set({ metrics: p.metrics });
        break;
      case "agent.autonomy_changed": case "trust.proposal": {
        // trust ladder (B1): the new level shows at once; the trust card reloads its evidence
        const id = String(p.agent_id ?? f.agent_id ?? "");
        if (!id) break;
        set((s) => {
          const a = s.agents[id];
          const lvl = p.to as Agent["autonomy"] | undefined;
          const agents = a && f.type === "agent.autonomy_changed" && lvl ? { ...s.agents, [id]: { ...a, autonomy: lvl } } : s.agents;
          return { agents, trustTick: { ...s.trustTick, [id]: (s.trustTick[id] || 0) + 1 } };
        });
        break;
      }
      case "debate.started": {
        const id = String(p.debate_id ?? "");
        if (!id) break;
        const now = Date.now();
        const d = emptyDebate(id, p);
        set((s) => ({
          debates: { ...s.debates, [id]: s.debates[id] ?? d },
          debateClocks: { ...pruneClocks(s.debateClocks, now), [id]: { id, status: "running", startedAt: now, doneAt: null, participants: d.participants, turns: [] } },
        }));
        break;
      }
      case "debate.completed": {
        const d: Debate | undefined = p.debate;
        if (!d?.id) break;
        const now = Date.now();
        set((s) => {
          const prev = s.debateClocks[d.id];
          const clock: DebateClock = { id: d.id, status: "done", startedAt: prev?.startedAt ?? now, doneAt: now, participants: d.participants || [], turns: d.turns || [] };
          return { debates: { ...s.debates, [d.id]: d }, debateClocks: { ...pruneClocks(s.debateClocks, now), [d.id]: clock } };
        });
        break;
      }
      case "debate.failed": {
        const id = String(p.debate_id ?? "");
        if (!id) break;
        set((s) => {
          const cur = s.debates[id] ?? emptyDebate(id, p);
          const prev = s.debateClocks[id];
          return {
            debates: { ...s.debates, [id]: { ...cur, status: "failed", fail_code: String(p.code ?? "") } },
            debateClocks: prev ? { ...s.debateClocks, [id]: { ...prev, status: "failed" } } : s.debateClocks,
          };
        });
        break;
      }
      case "file.activity": {
        const agent = String(p.agent_id ?? f.agent_id ?? "");
        if (!agent || typeof p.path !== "string") break;
        const fa: FileActivity = { agent_id: agent, task_id: p.task_id || undefined, action: String(p.action ?? ""), path: p.path, ts: Date.now() };
        set((s) => ({ files: { ...s.files, [agent]: fa }, agentTick: tick(s, [agent]) }));
        break;
      }
    }
  },
}));

/** Selector helper: agents currently typing in a conversation (ignores stale entries). */
export function typingIn(typing: Record<string, Record<string, number>>, conv: string): string[] {
  const now = Date.now();
  return Object.entries(typing[conv] || {}).filter(([, ts]) => now - ts < TYPING_TTL).map(([id]) => id);
}


/** The model provider ran out of balance (event provider.no_balance), or no allowed provider can see images
 * (event provider.no_vision, code vision_unavailable): AppShell shows what happened and what to do. */
export const useProviderAlert = create<{ noBalance: boolean; noVision: boolean; authFailed: "" | "own" | "platform"; dismiss: () => void; dismissVision: () => void; dismissAuth: () => void }>((set) => ({
  noBalance: false,
  authFailed: "",
  dismissAuth: () => set({ authFailed: "" }),
  noVision: false,
  dismiss: () => set({ noBalance: false }),
  dismissVision: () => set({ noVision: false }),
}));
