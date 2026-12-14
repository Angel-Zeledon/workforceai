"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { startRealtime } from "@/lib/ws";
import { useChats, chatsApi, type ConvRow } from "@/lib/chats";
import { convForThread } from "@/lib/chatsLogic";
import type { ChatMessage } from "@/lib/types";
import { useHome } from "@/lib/home";
import { pickAgent, chatSuggestionKeys } from "@/lib/homeLogic";
import { NEW_CHAT_EVENT } from "@/lib/navBridge";
import { firstName, greetingPart } from "@/lib/navLogic";
import { useSession } from "@/lib/session";
import { usePreferences } from "@/lib/preferences";
import { useFileViewer } from "@/lib/fileView";
import { commandsApi } from "@/lib/commands/client";
import type { Lang } from "@/lib/commands/registry";
import { reasonText, errorText } from "@/lib/errors";
import { entryApi } from "@/lib/entryApi";
import { cyclesApi, type CycleSuggestion } from "@/lib/cyclesApi";
import { mergeSuggestions } from "@/lib/cyclesLogic";
import { answeredLabel, loadPin, questionLabels, savePin, togglePin, type EntryAgent } from "@/lib/entryLogic";
import { FirstWeekCard } from "./FirstWeekCard";
import { QuotaLine } from "./QuotaLine";
import { UsageNotice } from "./UsageNotice";
import { ChatPrivacyNotice } from "./ChatPrivacyNotice";
import { Avatar, ChatInput } from "../chat/ChatThread";
import { Messages, TypingNow } from "../chats/ChatsView";
import { PedidoPanel } from "../chats/PedidoPanel";
import { PersonMemory } from "./PersonMemory";
import { DeptOffice } from "./DeptOffice";
import { AnswerFoot } from "./AnswerFoot";
import { FileViewerPanel } from "../files/FileViewerPanel";
import { useAgentName } from "../ui";
import { Icon } from "../icons";
import { RequestLibraryButton } from "./RequestLibrary";
import { DictationButton } from "../automation/VoiceDictation";
import { VoiceModeButton } from "../voice/VoiceHost";
import { ScheduleFromText } from "../automation/ScheduleCard";
import { looksRecurring } from "@/lib/automationLogic";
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

/** «¿Es para Contabilidad o para Compras?» from the labels of the agents offered. */
function askText(options: string[], roster: EntryAgent[], t: (k: string, v?: Record<string, string | number>) => string): string {
  const l = questionLabels(options, roster);
  if (l.length === 2) return t("oneentry.ask2", { a: l[0], b: l[1] });
  if (l.length === 3) return t("oneentry.ask3", { a: l[0], b: l[1], c: l[2] });
  return t("oneentry.askGeneric");
}

export function SimpleHome() {
  const { t, locale } = useT();
  const params = useSearchParams();
  const [picked, setPicked] = useState(params.get("a") ?? "");
  const { agentId, ids } = useSimpleAgent(picked);
  const agent = useStore((s) => s.agents[agentId]);
  const agents = useStore((s) => s.agents);
  const name = useAgentName()(agentId);
  const first = name.split(" ")[0] || name;
  const loadHist = useChats((s) => s.loadHist);
  const hydrate = usePreferences((s) => s.hydrate);
  const viewerOpen = useFileViewer((s) => !!s.ref);
  const home = useHome((s) => s.home);
  const userName = useSession((s) => s.user?.name ?? "");
  const [pedido, setPedido] = useState<string | null>(params.get("p"));
  const [teach, setTeach] = useState<ConvRow | null>(null);
  const [deskOpen, setDeskOpen] = useState(false); // «Preguntar a un departamento»
  const [memOpen, setMemOpen] = useState(false); // «Lo que recuerda tu agente»
  const [pinMenu, setPinMenu] = useState(false); // «Automático / fijar un agente»
  const [moreMenu, setMoreMenu] = useState(false); // memory, training, ask a department, house rules

  useEffect(() => startRealtime(), []);
  useEffect(() => { hydrate(); }, [hydrate]);
  useEffect(() => { void useHome.getState().load(); }, []);
  useEffect(() => { if (agentId) void loadHist(agentId); }, [agentId, loadHist]);
  // The single entry (docs: CLAUDE.md «Empleado»): with several agents one box sends each message to the right one;
  // the server decides among the agents this person may use. `pinned` sends everything to one agent.
  const userId = useSession((s) => s.user?.id ?? "");
  const [pinned, setPinned] = useState("");
  const [roster, setRoster] = useState<EntryAgent[]>([]);
  const [asking, setAsking] = useState<string[] | null>(null); // low confidence: the buttons of the question
  const [nobody, setNobody] = useState(false); // none of their agents covers it
  const [entryErr, setEntryErr] = useState("");
  const choice = useRef("");
  const [recurring, setRecurring] = useState<{ text: string; n: number } | null>(null); // a sentence that repeats -> schedule card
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
  const pickAgentRow = (id: string) => { setPicked(id); setPedido(null); setTeach(null); setPinMenu(false); clearEntry(); };
  // the sidebar opens a piece of work (?p=) or a conversation with an agent (?a=) on this same page
  const pParam = params.get("p");
  const aParam = params.get("a");
  useEffect(() => { if (pParam) setPedido(pParam); }, [pParam]);
  useEffect(() => { if (aParam) { setPicked(aParam); setPedido(null); } }, [aParam]);
  /** The pin menu: choosing an agent pins it (choosing it again unpins); «Automático» unpins. */
  const pinFromMenu = (id: string) => { changePin(id ? togglePin(pinned, id) : ""); if (id) pickAgentRow(id); else { clearEntry(); setPinMenu(false); } };
  /** Which conversation takes the message: the server's answer; null = it asked or nobody fits (the text stays). */
  const resolveConv = useCallback(async (text: string): Promise<string | null> => {
    if (looksRecurring(text)) setRecurring((r) => ({ text, n: (r?.n ?? 0) + 1 })); else setRecurring(null);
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
  /** «Respondió Ana · Contabilidad», its sources and «Ver traza», under each answer (and the pin toggle). */
  const answered = (id: string, m: ChatMessage) => {
    const first = ((agents[id]?.name ?? "") || id).split(" ")[0];
    const done = m.request_id ? useStore.getState().requests[m.request_id]?.status === "done" : false;
    return (
      <AnswerFoot agentId={id} m={m} roster={roster}
        pin={multi ? { pinned: pinned === id, first, onToggle: () => changePin(togglePin(pinned, id)) } : undefined}
        onTeach={done && m.request_id ? () => setTeach({ title: (useStore.getState().requests[m.request_id!]?.text ?? "").slice(0, 60), request_id: m.request_id } as ConvRow) : undefined} />
    );
  };

  const newChat = useCallback(async () => {
    setPedido(null);
    try {
      await commandsApi.run({ command: "clear", args: {}, raw: "", lang: locale as Lang, context: { surface: "agent", agent_id: agentId, conversation_id: convForThread(agentId) } });
    } catch { /* the notice simply does not appear */ }
    void loadHist(agentId);
  }, [agentId, loadHist, locale]);
  // «Nueva conversación» of the sidebar (from this page by event, from another one with ?new=1)
  const newChatRef = useRef(newChat);
  newChatRef.current = newChat;
  const wantsNew = params.get("new") === "1";
  useEffect(() => {
    const on = () => void newChatRef.current();
    window.addEventListener(NEW_CHAT_EVENT, on);
    return () => window.removeEventListener(NEW_CHAT_EVENT, on);
  }, []);
  useEffect(() => { if (wantsNew && agentId) void newChatRef.current(); }, [wantsNew, agentId]);

  // what the department's cycle asks for now (business day 2 of the close: «Concilia bancos de noviembre») comes first; the usual
  // ones of the role stay as the fallback when the cycle has nothing or cannot be read
  const [cycleSug, setCycleSug] = useState<CycleSuggestion[]>([]);
  useEffect(() => { let live = true; void cyclesApi.suggestions(locale).then((l) => { if (live) setCycleSug(l); }); return () => { live = false; }; }, [locale]);
  const suggestions = useMemo(() => {
    return mergeSuggestions(cycleSug, chatSuggestionKeys(agent?.role ?? "").map((k) => t(k)), 4).map((s) => s.text);
  }, [agent, t, cycleSug]);
  const fill = (text: string) => {
    const box = document.querySelector<HTMLTextAreaElement>('[data-testid="simple-input"]');
    if (!box) return;
    const set = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set;
    set?.call(box, text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.focus();
  };
  const part = greetingPart(new Date());
  const who = firstName(userName);
  const greeting = who ? t(`chat.greet.${part}`, { name: who }) : t(`chat.greet.${part}.anon`);
  const empty = (
    <div data-testid="simple-empty" className="flex flex-1 flex-col items-center justify-center gap-5 px-4 py-8 text-center">
      <DeptOffice />
      <h1 data-testid="simple-greeting" className="text-[22px] font-semibold tracking-tight text-ink">{greeting}</h1>
      <div className="grid w-full max-w-xl grid-cols-1 gap-2 sm:grid-cols-2">
        {suggestions.map((s) => (
          <button key={s} type="button" onClick={() => fill(s)} data-testid="simple-suggestion"
            className="rounded-[10px] border border-line-strong bg-panel px-3 py-2.5 text-left text-[12.5px] text-ink2 transition-colors hover:border-accent hover:text-ink">{s}</button>
        ))}
      </div>
    </div>
  );

  const pinnedAgent = pinned && ids.includes(pinned) ? (agents[pinned]?.name ?? "").split(" ")[0] : "";
  const pinBar = multi && (
    <div className="relative">
      <button type="button" data-testid="simple-pin-toggle" aria-haspopup="menu" aria-expanded={pinMenu} onClick={() => setPinMenu((o) => !o)}
        className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-medium text-ink2 transition-colors hover:bg-panel2 hover:text-ink">
        <Icon name="bot" size={14} />{pinnedAgent ? `${t("oneentry.pinned")}: ${pinnedAgent}` : `${t("oneentry.auto")}: ${t("oneentry.autoHint")}`}
        <Icon name="down" size={12} className={pinMenu ? "rotate-180" : ""} />
      </button>
      {pinMenu && (
        <div role="menu" className="absolute bottom-full left-0 z-20 mb-1 w-[280px] max-w-[85vw] rounded-[10px] border border-line bg-panel p-1.5 shadow-float">
          <ul data-testid="simple-agents" className="max-h-[40vh] space-y-0.5 overflow-y-auto">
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
      )}
    </div>
  );
  const moreBar = (
    <div className="relative">
      <button type="button" data-testid="simple-more" aria-haspopup="menu" aria-expanded={moreMenu} onClick={() => setMoreMenu((o) => !o)}
        className="inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[12px] font-medium text-ink2 transition-colors hover:bg-panel2 hover:text-ink">
        <Icon name="plus" size={14} />{t("nav.group.more")}
      </button>
      {moreMenu && (
        <div role="menu" className="absolute bottom-full left-0 z-20 mb-1 w-[260px] max-w-[85vw] space-y-0.5 rounded-[10px] border border-line bg-panel p-1.5 shadow-float">
          <button type="button" data-testid="simple-memory" onClick={() => { setMoreMenu(false); setMemOpen(true); }}
            className="flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2"><Icon name="user" size={14} />{t("pmem.menu")}</button>
          <Link href="/capacitacion" data-testid="simple-learn" className="flex items-center gap-2 rounded-md px-1.5 py-1.5 text-[13px] text-ink2 hover:bg-panel2"><Icon name="doc" size={14} />{t("learn.menu")}</Link>
          <button type="button" data-testid="simple-desk" onClick={() => { setMoreMenu(false); setDeskOpen(true); }}
            className="flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2"><Icon name="office" size={14} />{t("desk.entry")}</button>
          <RequestLibraryButton agentId={agentId} agentIds={ids} onPickAgent={pickAgentRow} menu />
          <AgentChangeButton agentId={agentId} agentName={name} menu />
          <HouseRulesEmployee />
        </div>
      )}
    </div>
  );

  return (
    <div data-testid="simple-home" className="relative flex min-w-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col bg-bg">
        {agentId ? (
          <>
            <div className="mx-auto flex min-h-0 w-full max-w-3xl flex-1 flex-col">
              <Messages sel={{ kind: "thread", key: agentId }} onOpenPedido={setPedido} empty={empty} simple={agentId} answered={answered} />
              <TypingNow thread={agentId} />
            </div>
            <div className="mx-auto w-full max-w-3xl px-3 pb-[max(1rem,env(safe-area-inset-bottom))]">
              <FirstWeekCard />
              <UsageNotice />
              <p data-testid="ai-notice" className="mb-1 text-[11.5px] text-mute">{t("ai.notice.chat")}</p>
              <ChatPrivacyNotice />
              <QuotaLine />
              {recurring && <ScheduleFromText key={recurring.n} text={recurring.text} onSaved={() => setRecurring(null)} onDismiss={() => setRecurring(null)} />}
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
              <div className="mb-1 flex flex-wrap items-center gap-1.5">
                {pinBar}
                {moreBar}
              </div>
              <ChatInput key={agentId} trail={<><VoiceModeButton /><DictationButton /></>} conv={convForThread(agentId)} testId="simple-input" submitTestId="simple-send" resolveConv={resolveConv}
                placeholder={multi && !pinned ? t("oneentry.placeholder") : t("chat.placeholder.agent", { name: first })} />
              <p className="mt-1.5 text-center text-[11px] text-mute">{t("simple.footer", { name: first })}</p>
            </div>
          </>
        ) : (
          <div className="flex flex-1 items-center justify-center text-[13px] text-mute">{t("simple.loading")}</div>
        )}
      </div>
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
