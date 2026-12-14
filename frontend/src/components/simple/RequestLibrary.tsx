"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { officesApi } from "@/lib/officesApi";
import { requestLibraryApi } from "@/lib/requestLibraryApi";
import {
  fieldLabel, fillText, groupForPicker, missingFields, validate, MAX_TEXT, MAX_TITLE, GENERAL,
  type LibGroup, type LibItem,
} from "@/lib/requestLibraryLogic";
import { useAgentName } from "../ui";
import { Icon } from "../icons";
import { GuidedForm } from "../automation/GuidedForm";
import type { FormField } from "@/lib/automationLogic";

// «Biblioteca» next to the message box of /asistente (docs: backend/internal/requestlib): the ready-to-use requests of
// the person's department, the company and their own, with a search; choosing one asks for its blanks in a small form
// and puts the finished text in the message box (the person still reads it and sends it).

const input = "w-full rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-accent";
const primary = "rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-white hover:bg-accent-hover disabled:opacity-60";
const ghost = "rounded-md border border-line-strong px-3 py-1.5 text-[13px] font-medium text-ink2 hover:bg-panel2";

/** Puts text in the message box of the simple home, the way typing would. */
function writeInBox(text: string) {
  const box = document.querySelector<HTMLTextAreaElement>('[data-testid="simple-input"]');
  if (!box) return;
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value")?.set?.call(box, text);
  box.dispatchEvent(new Event("input", { bubbles: true }));
  box.focus();
}

type View = { kind: "list" } | { kind: "fill"; item: LibItem } | { kind: "new"; text: string };

export function RequestLibraryButton({ agentId, agentIds, onPickAgent, menu = false, onOpen }: { agentId: string; agentIds: string[]; onPickAgent: (id: string) => void; menu?: boolean; onOpen?: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => { setOpen(true); onOpen?.(); }} data-testid="library-open"
        className={menu ? "flex w-full items-center gap-2 rounded-md px-1.5 py-1.5 text-left text-[13px] text-ink2 hover:bg-panel2" : "inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-panel px-2.5 py-1.5 text-[12.5px] font-medium text-ink2 transition-colors hover:border-accent hover:text-ink"}>
        <Icon name="clipboard" size={14} />{t("biblio.open")}
      </button>
      {open && <LibraryDialog agentId={agentId} agentIds={agentIds} onPickAgent={onPickAgent} onClose={() => setOpen(false)} />}
    </>
  );
}

function LibraryDialog({ agentId, agentIds, onPickAgent, onClose }: { agentId: string; agentIds: string[]; onPickAgent: (id: string) => void; onClose: () => void }) {
  const { t } = useT();
  const [items, setItems] = useState<LibItem[] | null>(null);
  const [offices, setOffices] = useState<{ id: string; name: string; member: boolean }[]>([]);
  const [q, setQ] = useState("");
  const [view, setView] = useState<View>({ kind: "list" });
  const [err, setErr] = useState("");
  const [sent, setSent] = useState<Record<string, string>>({}); // id -> office name it was proposed to

  const load = () => {
    setErr("");
    requestLibraryApi.list().then(setItems).catch((e) => { setItems([]); setErr(errorText(e, { fallbackKey: "biblio.err.load" })); });
  };
  useEffect(() => {
    load();
    officesApi.list().then((r) => setOffices(r.offices.map((o) => ({ id: o.id, name: o.name, member: o.is_member })))).catch(() => { /* names fall back to nothing */ });
  }, []);

  const mine = useMemo(() => offices.filter((o) => o.member).map((o) => o.id), [offices]);
  const officeName = (id: string) => offices.find((o) => o.id === id)?.name ?? "";
  const groups = useMemo(() => groupForPicker(items ?? [], q, mine), [items, q, mine]);

  const choose = (item: LibItem) => {
    if (item.fields.length) setView({ kind: "fill", item });
    else finish(item, item.text);
  };
  const finish = (item: LibItem, text: string, counted = false) => {
    const switching = item.agent_id && item.agent_id !== agentId && agentIds.includes(item.agent_id);
    if (switching) onPickAgent(item.agent_id);
    onClose();
    // the box is rebuilt when the conversation changes: write once it exists
    window.setTimeout(() => writeInBox(text), switching ? 150 : 0);
    if (!counted) void requestLibraryApi.use(item.id).catch(() => { /* the count is a nicety; the text is already in the box */ });
  };

  const heading = (g: LibGroup) => g.key === "office" ? t("biblio.group.office", { name: officeName(g.office_id) }) : t(g.key === "company" ? "biblio.group.company" : "biblio.group.mine");

  return (
    <div role="dialog" aria-modal="true" aria-label={t("biblio.title")} data-testid="library" className="fixed inset-0 z-[90] flex items-end justify-center sm:items-center sm:p-4">
      <button type="button" aria-label={t("biblio.close")} className="absolute inset-0 bg-navy/40" onClick={onClose} />
      <div className="relative flex max-h-[85vh] w-full max-w-lg flex-col rounded-t-[10px] border border-line bg-panel shadow-float sm:rounded-[10px]">
        <div className="flex items-center justify-between gap-2 px-4 pb-2 pt-4">
          <h2 className="text-[15px] font-semibold text-ink">{view.kind === "fill" ? t("biblio.fill.title") : view.kind === "new" ? t("biblio.mine.new") : t("biblio.title")}</h2>
          <button type="button" onClick={onClose} aria-label={t("biblio.close")} className="inline-flex h-8 w-8 items-center justify-center rounded-md text-ink2 hover:bg-panel2"><Icon name="x" size={16} /></button>
        </div>
        {view.kind === "list" && (
          <>
            <div className="px-4 pb-2">
              <div className="relative">
                <Icon name="search" size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-mute" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("biblio.search")} aria-label={t("biblio.search")} data-testid="library-search" autoFocus
                  className={`${input} pl-8`} />
              </div>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-2">
              {err && <p role="alert" className="px-2 py-2 text-[12.5px] text-err">{err}</p>}
              {items === null && <p className="px-2 py-3 text-[12.5px] text-mute">{t("biblio.loading")}</p>}
              {items !== null && !err && groups.length === 0 && <p data-testid="library-empty" className="px-2 py-3 text-[12.5px] text-mute">{t(q.trim() ? "biblio.empty" : "biblio.empty.all")}</p>}
              {groups.map((g) => (
                <section key={`${g.key}:${g.office_id}`} className="pb-2">
                  <h3 className="px-2 pb-1 pt-2 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-mute">{heading(g)}</h3>
                  <ul className="space-y-0.5">
                    {g.items.map((it) => (
                      <Row key={it.id} item={it} sentTo={sent[it.id]} offices={offices.filter((o) => o.member && o.id !== GENERAL)}
                        onChoose={() => choose(it)}
                        onPropose={async (office) => {
                          try {
                            await requestLibraryApi.propose(it.id, office);
                            setSent((s) => ({ ...s, [it.id]: officeName(office) }));
                            load();
                          } catch (e) { setErr(errorText(e, { fallbackKey: "biblio.err.save" })); }
                        }} />
                    ))}
                  </ul>
                </section>
              ))}
            </div>
            <div className="border-t border-line px-4 py-3">
              <button type="button" data-testid="library-new" onClick={() => setView({ kind: "new", text: (document.querySelector<HTMLTextAreaElement>('[data-testid="simple-input"]')?.value ?? "").trim() })}
                className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-accent hover:underline"><Icon name="plus" size={13} />{t("biblio.mine.new")}</button>
            </div>
          </>
        )}
        {view.kind === "fill" && view.item.guided && (
          <div className="overflow-y-auto px-4 pb-4">
            <GuidedForm itemId={view.item.id} title={view.item.title} form={view.item.form as FormField[]} onCancel={() => setView({ kind: "list" })}
              onReady={(text, agent) => finish({ ...view.item, agent_id: agent || view.item.agent_id }, text, true)} />
          </div>
        )}
        {view.kind === "fill" && !view.item.guided && <FillForm item={view.item} agentId={agentId} agentIds={agentIds} onBack={() => setView({ kind: "list" })} onDone={(text) => finish(view.item, text)} />}
        {view.kind === "new" && <NewMine text={view.text} onBack={() => setView({ kind: "list" })} onSaved={() => { setView({ kind: "list" }); load(); }} />}
      </div>
    </div>
  );
}

function Row({ item, sentTo, offices, onChoose, onPropose }: {
  item: LibItem; sentTo?: string; offices: { id: string; name: string }[]; onChoose: () => void; onPropose: (office: string) => Promise<void>;
}) {
  const { t } = useT();
  const agentName = useAgentName();
  const [pick, setPick] = useState(false);
  const canPropose = item.mine && item.status === "private" && offices.length > 0;
  return (
    <li className="rounded-[10px] hover:bg-panel2">
      <button type="button" onClick={onChoose} data-testid="library-item" data-id={item.id} className="block w-full px-2 py-2 text-left">
        <span className="flex items-center gap-2">
          <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-ink">{item.title}</span>
          {item.status === "proposed" && <span className="shrink-0 rounded-full bg-warn/15 px-2 py-0.5 text-[10.5px] font-medium text-warn">{t("biblio.tag.proposed")}</span>}
          {item.status === "private" && <span className="shrink-0 rounded-full bg-panel2 px-2 py-0.5 text-[10.5px] font-medium text-mute">{t("biblio.tag.private")}</span>}
        </span>
        <span className="mt-0.5 line-clamp-2 block text-[12px] leading-snug text-mute">{item.text}</span>
        {item.agent_id && <span className="mt-1 block text-[11px] text-mute">{t("biblio.agentHint", { name: agentName(item.agent_id) })}</span>}
      </button>
      {(canPropose || sentTo) && (
        <div className="px-2 pb-2">
          {sentTo ? <p className="text-[11.5px] text-ok">{t("biblio.propose.sent", { name: sentTo })}</p>
            : offices.length === 1 ? <button type="button" onClick={() => void onPropose(offices[0].id)} data-testid="library-propose" className="text-[11.5px] font-medium text-accent hover:underline">{t("biblio.propose.to", { name: offices[0].name })}</button>
            : !pick ? <button type="button" onClick={() => setPick(true)} data-testid="library-propose" className="text-[11.5px] font-medium text-accent hover:underline">{t("biblio.propose")}</button>
            : <span className="flex flex-wrap gap-2">{offices.map((o) => <button key={o.id} type="button" onClick={() => void onPropose(o.id)} className="rounded-full border border-line-strong px-2.5 py-0.5 text-[11.5px] text-ink2 hover:border-accent">{t("biblio.propose.to", { name: o.name })}</button>)}</span>}
        </div>
      )}
    </li>
  );
}

function FillForm({ item, agentId, agentIds, onBack, onDone }: { item: LibItem; agentId: string; agentIds: string[]; onBack: () => void; onDone: (text: string) => void }) {
  const { t } = useT();
  const agentName = useAgentName();
  const [values, setValues] = useState<Record<string, string>>({});
  const missing = missingFields(item.fields, values);
  const switching = !!item.agent_id && item.agent_id !== agentId && agentIds.includes(item.agent_id);
  return (
    <form className="flex min-h-0 flex-1 flex-col" data-testid="library-fill" onSubmit={(e) => { e.preventDefault(); if (!missing.length) onDone(fillText(item.text, values)); }}>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-3">
        <p className="text-[12.5px] font-medium text-ink">{item.title}</p>
        <p className="text-[12px] leading-relaxed text-mute">{t("biblio.fill.hint")}</p>
        {item.fields.map((f, i) => (
          <label key={f} className="block text-[12px] font-medium text-ink2">{fieldLabel(f)}
            <input value={values[f] ?? ""} onChange={(e) => setValues((v) => ({ ...v, [f]: e.target.value }))} autoFocus={i === 0} data-testid="library-field" className={`${input} mt-1`} maxLength={200} />
          </label>
        ))}
        {switching && <p className="text-[12px] text-mute">{t("biblio.fill.agent", { name: agentName(item.agent_id) })}</p>}
      </div>
      <div className="flex justify-end gap-2 border-t border-line px-4 py-3">
        <button type="button" onClick={onBack} className={ghost}>{t("biblio.fill.cancel")}</button>
        <button type="submit" disabled={missing.length > 0} data-testid="library-use" className={primary}>{t("biblio.fill.use")}</button>
      </div>
    </form>
  );
}

function NewMine({ text: initial, onBack, onSaved }: { text: string; onBack: () => void; onSaved: () => void }) {
  const { t } = useT();
  const [title, setTitle] = useState("");
  const [text, setText] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const problem = validate({ title, text });
  const save = async () => {
    if (problem || busy) { if (problem) setErr(t(`biblio.problem.${problem}`)); return; }
    setBusy(true); setErr("");
    try { await requestLibraryApi.create({ title, text, agent_id: "" }); onSaved(); }
    catch (e) { setErr(errorText(e, { fallbackKey: "biblio.err.save" })); setBusy(false); }
  };
  return (
    <form className="flex min-h-0 flex-1 flex-col" data-testid="library-newform" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-4 pb-3">
        <p className="text-[12px] leading-relaxed text-mute">{t("biblio.mine.hint")}</p>
        <label className="block text-[12px] font-medium text-ink2">{t("biblio.f.title")}
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={MAX_TITLE} placeholder={t("biblio.f.titlePh")} data-testid="library-title" autoFocus className={`${input} mt-1`} />
        </label>
        <label className="block text-[12px] font-medium text-ink2">{t("biblio.f.text")}
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5} maxLength={MAX_TEXT} data-testid="library-text" className={`${input} mt-1 resize-none`} />
        </label>
        <p className="text-[11.5px] text-mute">{t("biblio.f.textHint", { ex: "{{cliente}}" })}</p>
        {err && <p role="alert" className="text-[12px] text-err">{err}</p>}
      </div>
      <div className="flex justify-end gap-2 border-t border-line px-4 py-3">
        <button type="button" onClick={onBack} className={ghost}>{t("biblio.fill.cancel")}</button>
        <button type="submit" disabled={busy} data-testid="library-save" className={primary}>{t(busy ? "biblio.saving" : "biblio.save")}</button>
      </div>
    </form>
  );
}
