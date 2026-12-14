"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { startRealtime } from "@/lib/ws";
import { useChats, chatsApi, type ConvRow } from "@/lib/chats";
import { convForThread } from "@/lib/chatsLogic";
import { useHome } from "@/lib/home";
import { pickAgent, suggestionKeys } from "@/lib/homeLogic";
import { useSession } from "@/lib/session";
import { usePreferences } from "@/lib/preferences";
import { useFileViewer } from "@/lib/fileView";
import { commandsApi } from "@/lib/commands/client";
import { reasonText, errorText } from "@/lib/errors";
import { entryApi } from "@/lib/entryApi";
import { answeredLabel, loadPin, questionLabels, savePin, togglePin, type EntryAgent } from "@/lib/entryLogic";
import { QuotaLine } from "./QuotaLine";
import { UsageNotice } from "./UsageNotice";
import { ChatPrivacyNotice } from "./ChatPrivacyNotice";
import { Avatar, ChatInput } from "../chat/ChatThread";
import { Messages, TypingNow } from "../chats/ChatsView";
import { PedidoPanel } from "../chats/PedidoPanel";
import { PersonMemory } from "./PersonMemory";
import { FileViewerPanel } from "../files/FileViewerPanel";
import { AccountMenu } from "../admin/AdminMenu";
import { useAgentName } from "../ui";
import { Icon } from "../icons";
import { RequestLibraryButton } from "./RequestLibrary";
import { DictationButton } from "../automation/VoiceDictation";
import { DeskAsk } from "../desk/DeskAsk";
import { AgentChangeButton } from "./AgentChange";
import { HouseRulesEmployee } from "../rules/HouseRulesEmployee";

// ---------------------------------------------------------------------------------------------
// The simple home (docs/superpowers/specs/2026-12-06-vista-simple-y-ensenale-una-vez-design.md): one person, one agent,
// a conversation like ChatGPT or Claude. The pieces are the ones of Chats (messages, work cards, the work panel), so it
// behaves the same; only what is around them is gone (no office, no other agents, no metrics).
// ---------------------------------------------------------------------------------------------

/** The agents this person talks to (more than one: they switch like conversations) and the one on screen. */
function useSimpleAgent(picked: string): { agentId: string; ids: string[] } {
  const home = useHome((s) => s.home);
  const agents = useStore((s) => s.agents);
  const order = useStore((s) => s.agentOrder);
  if (home?.view === "simple" && home.agent_id) {
    const ids = home.agent_ids.length ? home.agent_ids : [home.agent_id];
    return { agentId: pickAgent(ids, picked), ids };
  }
  // an admin previewing the page: their assistant (or the first agent they have)
  const ids = order.length ? order : Object.keys(agents);
  return { agentId: ids.find((id) => agents[id]?.role === "assistant") ?? ids[0] ?? "", ids: [] };
}

/** One row of the agent switcher: avatar, name and position, like a conversation of ChatGPT or Claude. */
function AgentRow({ id, active, pinned, onPick }: { id: string; active: boolean; pinned: boolean; onPick: () => void }) {
  const { t } = useT();
  const agent = useStore((s) => s.agents[id]);
  const name = useAgentName()(id);
  return (
    <li>
      <button type="button" onClick={onPick} data-testid="simple-agent-row" data-agent={id} aria-current={active ? "true" : undefined}
        className={`flex w-full items-center gap-2.5 rounded-[10px] px-2 py-1.5 text-left transition-colors ${active ? "bg-accent-soft" : "hover:bg-panel2"}`}>
        <Avatar id={id} size={30} />
        <span className="min-w-0">
          <span className="block truncate text-[13px] font-medium text-ink">{name}</span>
          {agent?.title && <span className="block truncate text-[11px] text-mute">{agent.title}</span>}
        </span>
        {pinned && <span data-testid="simple-agent-pinned" className="ml-auto shrink-0 rounded-full bg-accent-soft px-2 py-0.5 text-[10.5px] font-semibold text-accent">{t("oneentry.pinned")}</span>}
      </button>
    </li>
  );
}

/** «Hazlo siempre así»: the person turns one finished piece of work into a skill (a draft an admin reviews). */
function TeachOnce({ row, agentId, onClose }: { row: ConvRow; agentId: string; onClose: () => void }) {
  const { t, locale } = useT();
  const name = useAgentName()(agentId).split(" ")[0];
  const [skill, setSkill] = useState(row.title.slice(0, 60));
  const [notes, setNotes] = useState("");
  const [state, setState] = useState<"idle" | "saving" | "done" | "error">("idle");
  const [msg, setMsg] = useState("");
  const save = async () => {
    setState("saving");
    try {
      const r = await commandsApi.run({
        command: "learn", raw: "", lang: locale === "en" ? "en" : "es",
        args: { name: skill, agent: agentId, request: row.request_id ?? "", notes },
        context: { surface: "agent", agent_id: agentId, conversation_id: convForThread(agentId) },
      });
      // the command's message is checked by reasonText: a plain sentence shows, a code becomes one
      if (r.status === "error") {
        const why = r.error ? reasonText({ code: r.error.code, text: r.error.message }) : "";
        setState("error");
        setMsg(why);
        return;
      }
      setState("done");
    } catch {
      setState("error"); // the generic «could not save» line
      setMsg("");
    }
  };
  return (
    <div role="dialog" aria-modal="true" aria-label={t("simple.teach.title")} data-testid="simple-teach" className="fixed inset-0 z-[90] flex items-center justify-center p-4">
      <button type="button" aria-label={t("common.close")} className="absolute inset-0 bg-navy/40" onClick={onClose} />
      <div className="relative w-full max-w-md rounded-[10px] border border-line bg-panel p-5 shadow-float">
        <h2 className="text-[15px] font-semibold text-ink">{t("simple.teach.title")}</h2>
        {state === "done" ? (
          <>
            <p data-testid="simple-teach-done" className="mt-2 text-[13px] leading-relaxed text-ink2">{t("simple.teach.done", { name })}</p>
            <div className="mt-4 flex justify-end">
              <button type="button" onClick={onClose} className="rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover">{t("common.close")}</button>
            </div>
          </>
        ) : (
          <>
            <p className="mt-1 text-[12.5px] leading-relaxed text-mute">{t("simple.teach.hint", { name })}</p>
            <label className="mt-3 block text-[12px] font-medium text-ink2">{t("simple.teach.name")}
              <input value={skill} onChange={(e) => setSkill(e.target.value)} maxLength={60} data-testid="simple-teach-name"
                className="mt-1 w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent" />
            </label>
            <label className="mt-3 block text-[12px] font-medium text-ink2">{t("simple.teach.notes")}
              <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3} maxLength={2000} data-testid="simple-teach-notes"
                placeholder={t("simple.teach.notesPh")}
                className="mt-1 w-full resize-none rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent" />
            </label>
            {state === "error" && <p role="alert" className="mt-2 text-[12px] text-err">{msg || t("simple.teach.error")}</p>}
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={onClose} className="rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2">{t("simple.teach.cancel")}</button>
              <button type="button" disabled={state === "saving" || !skill.trim()} onClick={() => void save()} data-testid="simple-teach-save"
                className="rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60">{t(state === "saving" ? "simple.teach.saving" : "simple.teach.save")}</button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}

function WorkRow({ row, active, onOpen, onTeach }: { row: ConvRow; active: boolean; onOpen: () => void; onTeach: () => void }) {
  const { t } = useT();
  const status = useStore((s) => (row.request_id ? s.requests[row.request_id]?.status : undefined));
  const done = status === "done";
  const waiting = status === "awaiting_approval";
  return (
    <li className={`group rounded-md ${active ? "bg-accent-soft" : "hover:bg-panel2"}`}>
      <button type="button" onClick={onOpen} data-testid="simple-work" data-request={row.request_id ?? ""} className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left">
        <span aria-hidden className={`h-1.5 w-1.5 shrink-0 rounded-full ${waiting ? "bg-warn" : done ? "bg-ok" : "bg-accent"}`} />
        <span className="min-w-0 flex-1 truncate text-[12.5px] text-ink">{row.title}</span>
      </button>
      {waiting && <p className="px-6 pb-1.5 text-[11px] text-warn">{t("simple.work.approval")}</p>}
      {done && (
        <button type="button" onClick={onTeach} data-testid="simple-teach-open" className="mx-6 mb-1.5 inline-flex items-center gap-1 text-[11px] font-medium text-accent hover:underline">
          <Icon name="bot" size={11} />{t("simple.teach.cta")}
        </button>
      )}
    </li>
  );
}

/** «¿Es para Contabilidad o para Compras?» from the labels of the agents offered. */
function askText(options: string[], roster: EntryAgent[], t: (k: string, v?: Record<string, string | number>) => string): string {
  const l = questionLabels(options, roster);
  if (l.length === 2) return t("oneentry.ask2", { a: l[0], b: l[1] });
  if (l.length === 3) return t("oneentry.ask3", { a: l[0], b: l[1], c: l[2] });
  return t("oneentry.askGeneric");
}

export function SimpleHome() {
  const { t } = useT();
  const router = useRouter();
  const [picked, setPicked] = useState("");
  const { agentId, ids } = useSimpleAgent(picked);
  const agent = useStore((s) => s.agents[agentId]);
  const agents = useStore((s) => s.agents);
  const name = useAgentName()(agentId);
  const first = name.split(" ")[0] || name;
  const loadHist = useChats((s) => s.loadHist);
  const hydrate = usePreferences((s) => s.hydrate);
  const viewerOpen = useFileViewer((s) => !!s.ref);
  const home = useHome((s) => s.home);
  const setPreferFull = useHome((s) => s.setPreferFull);
  const role = useSession((s) => s.role);
  const [works, setWorks] = useState<ConvRow[]>([]);
  const [pedido, setPedido] = useState<string | null>(null);
  const [teach, setTeach] = useState<ConvRow | null>(null);
  const [deskOpen, setDeskOpen] = useState(false); // «Preguntar a un departamento»
  const [memOpen, setMemOpen] = useState(false); // «Lo que recuerda tu agente»
  const [menu, setMenu] = useState(false); // phones: the left column as a drawer
  const [fresh, setFresh] = useState(0);
  const msgCount = useStore((s) => (s.chat[convForThread(agentId)] ?? []).length);

  useEffect(() => startRealtime(), []);
  useEffect(() => { hydrate(); }, [hydrate]);
  useEffect(() => { void useHome.getState().load(); }, []);
  useEffect(() => { if (agentId) void loadHist(agentId); }, [agentId, loadHist]);
  // the work of this agent (each pedido is a "chat" of the list), refreshed when the thread moves
  useEffect(() => {
    if (!agentId) return;
    chatsApi.conversations({ kind: "request", agentId, limit: 30 }).then((p) => setWorks(p.items)).catch(() => { /* keep the last list */ });
  }, [agentId, msgCount, fresh]);

  // The single entry (docs: CLAUDE.md «Empleado»): with several agents one box sends each message to the right one;
  // the server decides among the agents this person may use. `pinned` sends everything to one agent.
  const userId = useSession((s) => s.user?.id ?? "");
  const [pinned, setPinned] = useState("");
  const [roster, setRoster] = useState<EntryAgent[]>([]);
  const [asking, setAsking] = useState<string[] | null>(null); // low confidence: the buttons of the question
  const [nobody, setNobody] = useState(false); // none of their agents covers it
  const [entryErr, setEntryErr] = useState("");
  const choice = useRef("");
  const multi = ids.length > 1;
  const idsKey = ids.join(",");
  useEffect(() => {
    if (!multi) return;
    setPinned(loadPin(typeof window === "undefined" ? null : window.localStorage, userId, ids));
    entryApi.agents().then(setRoster).catch(() => { /* the labels fall back to names */ });
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [multi, idsKey, userId]);
  const changePin = (id: string) => {
    setPinned(id);
    savePin(typeof window === "undefined" ? null : window.localStorage, userId, id);
  };
  const clearEntry = () => { setAsking(null); setNobody(false); setEntryErr(""); };
  const pickAgentRow = (id: string) => { setPicked(id); setPedido(null); setTeach(null); setMenu(false); clearEntry(); };
  /** The pin menu: choosing an agent pins it (choosing it again unpins); «Automático» unpins. */
  const pinFromMenu = (id: string) => { changePin(id ? togglePin(pinned, id) : ""); if (id) pickAgentRow(id); else { clearEntry(); setMenu(false); } };
  /** Which conversation takes the message: the server's answer; null = it asked or nobody fits (the text stays). */
  const resolveConv = useCallback(async (text: string): Promise<string | null> => {
    if (!multi) return convForThread(agentId);
    clearEntry();
    const asked = choice.current;
    choice.current = "";
    try {
      const r = await entryApi.route({ text, pinned, current: agentId, choice: asked });
      if (r.agents.length) setRoster(r.agents);
      if (r.action === "send") { setPicked(r.agent); return convForThread(r.agent); }
      if (r.action === "ask") { setAsking(r.options); return null; }
      setNobody(true);
      return null;
    } catch (e) {
      setEntryErr(errorText(e, { fallbackKey: "oneentry.err" }));
      return null;
    }
  }, [multi, agentId, pinned]);
  const answerAsk = (id: string) => { // the person picked on the buttons: the same message goes again, to that agent
    choice.current = id;
    document.querySelector<HTMLButtonElement>('[data-testid="simple-send"]')?.click();
  };
  /** «Respondió: Ana (Contabilidad)» and the pin toggle, under each answer. */
  const answered = (id: string) => {
    const who = answeredLabel(roster.find((a) => a.id === id)) || (agents[id]?.name ?? "").split(" ")[0];
    if (!who) return null;
    const first = (agents[id]?.name ?? who).split(" ")[0];
    return (
      <p data-testid="simple-answered" data-agent={id} className="flex flex-wrap items-center gap-x-2 text-[11px] text-mute">
        <span>{t("oneentry.answered", { who })}</span>
        {multi && (
          <button type="button" data-testid="simple-pin" aria-pressed={pinned === id} onClick={() => changePin(togglePin(pinned, id))}
            className={`font-medium underline-offset-2 hover:underline ${pinned === id ? "text-accent" : "text-ink2"}`}>
            {pinned === id ? t("oneentry.unpin", { name: first }) : t("oneentry.pin", { name: first })}
          </button>
        )}
      </p>
    );
  };

  const newChat = useCallback(async () => {
    setMenu(false);
    try {
      await commandsApi.run({ command: "clear", args: {}, raw: "", lang: "es", context: { surface: "agent", agent_id: agentId, conversation_id: convForThread(agentId) } });
    } catch { /* the notice simply does not appear */ }
    void loadHist(agentId);
    setFresh((x) => x + 1);
  }, [agentId, loadHist]);

  const suggestions = useMemo(() => {
    return suggestionKeys(agent?.role ?? "").map((k) => t(k));
  }, [agent, t]);
  const fill = (text: string) => {
    const box = document.querySelector<HTMLTextAreaElement>('[data-testid="simple-input"]');
    if (!box) return;
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    set?.call(box, text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  };
  const empty = (
    <div data-testid="simple-empty" className="flex flex-1 flex-col items-center justify-center gap-4 px-6 py-16 text-center">
      {agentId && <Avatar id={agentId} size={56} />}
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight text-ink">{t("simple.hello", { name: first })}</h1>
        {agent?.title && <p className="mt-1 text-[13px] text-mute">{agent.title}</p>}
      </div>
      <div className="flex max-w-xl flex-wrap justify-center gap-2">
        {suggestions.map((s) => (
          <button key={s} type="button" onClick={() => fill(s)} data-testid="simple-suggestion"
            className="rounded-full border border-line-strong bg-panel px-3 py-1.5 text-[12.5px] text-ink2 transition-colors hover:border-accent hover:text-ink">{s}</button>
        ))}
      </div>
    </div>
  );

  const isAdmin = role === "owner" || role === "admin";
  const column = (
    <nav aria-label={t("simple.nav")} className="flex h-full w-[260px] max-w-[85vw] flex-col border-r border-line bg-panel">
      {ids.length > 1 ? (
        <div className="px-2 pb-2 pt-3">
          <h2 className="px-1.5 pb-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-mute">{t("oneentry.menu")}</h2>
          <ul data-testid="simple-agents" className="max-h-[34vh] space-y-0.5 overflow-y-auto">
            <li>
              <button type="button" data-testid="simple-auto" onClick={() => pinFromMenu("")} aria-current={pinned === "" ? "true" : undefined}
                className={`flex w-full items-center gap-2.5 rounded-[10px] px-2 py-1.5 text-left transition-colors ${pinned === "" ? "bg-accent-soft" : "hover:bg-panel2"}`}>
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium text-ink">{t("oneentry.auto")}</span>
                  <span className="block truncate text-[11px] text-mute">{t("oneentry.autoHint")}</span>
                </span>
              </button>
            </li>
            {ids.map((id) => <AgentRow key={id} id={id} active={id === agentId} pinned={id === pinned} onPick={() => pinFromMenu(id)} />)}
          </ul>
        </div>
      ) : (
        <div className="flex items-center gap-2.5 px-3 pb-2 pt-4">
          {agentId && <Avatar id={agentId} size={34} />}
          <div className="min-w-0">
            <div data-testid="simple-agent" className="truncate text-[14px] font-semibold text-ink">{name}</div>
            {agent?.title && <div className="truncate text-[11.5px] text-mute">{agent.title}</div>}
          </div>
        </div>
      )}
      <div className="px-3 pb-3">
        <button type="button" onClick={() => void newChat()} data-testid="simple-new"
          className="flex w-full items-center justify-center gap-1.5 rounded-[10px] border border-line-strong bg-panel px-3 py-2 text-[13px] font-medium text-ink transition-colors hover:border-accent">
          <Icon name="plus" size={14} />{t("simple.new")}
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2">
        <h2 className="px-1.5 pb-1 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-mute">{t("simple.works")}</h2>
        {works.length === 0
          ? <p className="px-1.5 text-[12px] text-mute">{t("simple.works.none", { name: first })}</p>
          : <ul className="space-y-0.5">{works.map((w) => (
            <WorkRow key={w.id} row={w} active={pedido === w.request_id}
              onOpen={() => { if (w.request_id) setPedido(w.request_id); setMenu(false); }} onTeach={() => setTeach(w)} />
          ))}</ul>}
      </div>
      <div className="space-y-1 border-t border-line px-3 py-3">
        <Link href="/files" data-testid="simple-files" className="flex items-center gap-2 rounded-md px-1.5 py-1.5 text-[13px] text-ink2 hover:bg-panel2"><Icon name="folder" size={14} />{t("simple.files")}</Link>
        <button type="button" data-testid="simple-memory" onClick={() => { setMenu(false); setMemOpen(true); }}
          className="flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2"><Icon name="user" size={14} />{t("pmem.menu")}</button>
        <Link href="/capacitacion" data-testid="simple-learn" className="flex items-center gap-2 rounded-md px-1.5 py-1.5 text-[13px] text-ink2 hover:bg-panel2"><Icon name="doc" size={14} />{t("learn.menu")}</Link>
        <button type="button" data-testid="simple-desk" onClick={() => { setMenu(false); setDeskOpen(true); }}
          className="flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2"><Icon name="office" size={14} />{t("desk.entry")}</button>
        <HouseRulesEmployee />
        <button type="button" data-testid="simple-full"
          onClick={() => { setPreferFull(true); router.push("/"); }}
          className="flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2">
          <Icon name="office" size={14} />{t(isAdmin || home?.view !== "simple" ? "simple.backOffice" : "simple.fullApp")}
        </button>
        <div className="pt-1"><AccountMenu /></div>
      </div>
    </nav>
  );

  return (
    <div data-testid="simple-home" className="relative flex min-w-0 flex-1">
      <aside className="hidden md:block">{column}</aside>
      {menu && (
        <div className="fixed inset-0 z-[80] md:hidden">
          <button type="button" aria-label={t("nav.close")} className="absolute inset-0 bg-navy/50" onClick={() => setMenu(false)} />
          <div className="absolute inset-y-0 left-0">{column}</div>
        </div>
      )}
      <main className="flex min-w-0 flex-1 flex-col bg-bg">
        <header className="flex items-center gap-2 px-3 py-2 md:hidden">
          <button type="button" onClick={() => setMenu(true)} aria-label={t("nav.open")} className="inline-flex h-10 w-10 items-center justify-center rounded-md text-ink2 hover:bg-panel2"><Icon name="menu" size={20} /></button>
          <span className="truncate text-[14px] font-semibold text-ink">{name}</span>
        </header>
        {agentId ? (
          <>
            <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col">
              <Messages sel={{ kind: "thread", key: agentId }} onOpenPedido={setPedido} empty={empty} simple={agentId} answered={answered} />
              <TypingNow thread={agentId} />
            </div>
            <div className="mx-auto w-full max-w-3xl px-3 pb-4">
              <UsageNotice />
              <ChatPrivacyNotice />
              <QuotaLine />
              {asking && (
                <div data-testid="simple-ask" role="group" className="mb-2 rounded-[10px] border border-line bg-panel p-3">
                  <p className="text-[13px] font-medium text-ink">{askText(asking, roster, t)}</p>
                  <p className="mt-0.5 text-[11.5px] text-mute">{t("oneentry.askHint")}</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {asking.map((id) => {
                      const a = roster.find((x) => x.id === id);
                      return (
                        <button key={id} type="button" data-testid="simple-ask-option" data-agent={id} onClick={() => answerAsk(id)}
                          className="rounded-full border border-line-strong bg-panel px-3 py-1.5 text-[12.5px] font-medium text-ink2 transition-colors hover:border-accent hover:text-ink">
                          {answeredLabel(a) || (agents[id]?.name ?? id)}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
              {nobody && (
                <div data-testid="simple-nobody" role="status" className="mb-2 rounded-[10px] border border-line bg-panel p-3">
                  <p className="text-[13px] font-medium text-ink">{t("oneentry.none.title")}</p>
                  <p className="mt-0.5 text-[11.5px] text-mute">{t("oneentry.none.hint")}</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <Link href="/pedidos" data-testid="simple-nobody-xreq" className="rounded-md bg-accent px-3 py-1.5 text-[12.5px] font-semibold text-white hover:bg-accent-hover">{t("oneentry.none.xreq")}</Link>
                    <button type="button" data-testid="simple-nobody-desk" onClick={() => setDeskOpen(true)}
                      className="rounded-md border border-line-strong px-3 py-1.5 text-[12.5px] font-medium text-ink2 hover:bg-panel2">{t("oneentry.none.desk")}</button>
                  </div>
                </div>
              )}
              {entryErr && <p role="alert" data-testid="simple-entry-err" className="mb-2 text-[12px] text-err">{entryErr}</p>}
              <div className="mb-1.5 flex flex-wrap gap-2">
                <RequestLibraryButton agentId={agentId} agentIds={ids} onPickAgent={pickAgentRow} />
                <AgentChangeButton agentId={agentId} agentName={name} />
                <DictationButton />
              </div>
              <ChatInput key={agentId} conv={convForThread(agentId)} testId="simple-input" submitTestId="simple-send" resolveConv={multi ? resolveConv : undefined}
                placeholder={multi && !pinned ? t("oneentry.placeholder") : t("chat.placeholder.agent", { name: first })} />
              <p className="mt-1.5 text-center text-[11px] text-mute">{t("simple.footer", { name: first })}</p>
            </div>
          </>
        ) : (
          <div className="flex flex-1 items-center justify-center text-[13px] text-mute">{t("simple.loading")}</div>
        )}
      </main>
      {pedido && <PedidoPanel requestId={pedido} onClose={() => setPedido(null)} />}
      {viewerOpen && (
        <div className="pointer-events-none absolute bottom-0 right-0 top-0 z-30 max-w-full"><FileViewerPanel /></div>
      )}
      {deskOpen && <DeskAsk onClose={() => setDeskOpen(false)} />}
      {memOpen && <PersonMemory agentId={agentId} onClose={() => setMemOpen(false)} />}
      {teach && <TeachOnce row={teach} agentId={agentId} onClose={() => setTeach(null)} />}
    </div>
  );
}
