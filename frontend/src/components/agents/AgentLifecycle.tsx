"use client";
import { useEffect, useId, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { MOCK } from "@/lib/config";
import { agentLifecycleApi } from "@/lib/agentLifecycleApi";
import { EMPTY_FORM, retireReady, sortRetired, type MemoryChoice, type RetireForm, type RetirePreview, type RetiredAgent, type TasksChoice } from "@/lib/agentLifecycleLogic";
import { ErrorNote } from "../ui/ErrorNote";
import { btnDanger, btnGhost, inputCls } from "../org/shared";

/** The radio group of one decision of the dialog. */
function Choice<V extends string>({ name, legend, value, onChange, options, children }: {
  name: string; legend: string; value: V; onChange: (v: V) => void; options: { v: V; label: string }[]; children?: React.ReactNode;
}) {
  return (
    <fieldset className="grid gap-1.5 border-t border-line pt-3">
      <legend className="mb-1 text-[13px] font-semibold text-ink">{legend}</legend>
      {options.map((o) => (
        <label key={o.v} className="flex items-start gap-2 text-[13px] text-ink2">
          <input type="radio" name={name} value={o.v} checked={value === o.v} onChange={() => onChange(o.v)} className="mt-1" data-testid={`retire-${name}-${o.v}`} />
          <span>{o.label}</span>
        </label>
      ))}
      {children}
    </fieldset>
  );
}

function WhoTakes({ id, label, candidates, value, onChange }: { id: string; label: string; candidates: RetirePreview["candidates"]; value: string; onChange: (v: string) => void }) {
  const { t } = useT();
  if (candidates.length === 0) return <p className="ml-6 text-[12px] text-amber-700">{t("agretire.nobody")}</p>;
  return (
    <label className="ml-6 grid gap-1 text-[12px] text-mute">
      {label}
      <select id={id} value={value} onChange={(e) => onChange(e.target.value)} className={`${inputCls} w-auto max-w-full`} data-testid={`${id}-select`}>
        <option value="">{t("agretire.pick")}</option>
        {candidates.map((c) => <option key={c.id} value={c.id}>{c.name}{c.title ? ` · ${c.title}` : ""}</option>)}
      </select>
    </label>
  );
}

/** The dialog with the three decisions: its memory, its files (always stay) and its pending work. */
function RetireDialog({ id, name, onClose, onDone }: { id: string; name: string; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const uid = useId();
  const [preview, setPreview] = useState<RetirePreview | null>(null);
  const [form, setForm] = useState<RetireForm>(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [loadErr, setLoadErr] = useState<unknown>(null);

  useEffect(() => {
    let live = true;
    agentLifecycleApi.preview(id).then((p) => live && setPreview(p)).catch((e) => live && setLoadErr(e));
    return () => { live = false; };
  }, [id]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [busy, onClose]);

  const set = <K extends keyof RetireForm>(k: K, v: RetireForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const candidates = preview?.candidates ?? [];
  const go = async () => {
    setBusy(true); setErr(null);
    try { await agentLifecycleApi.retire(id, form); await useStore.getState().loadAll().catch(() => {}); onDone(); } // the office and the 3D scene stop showing it
    catch (e) { setErr(e); setBusy(false); }
  };
  const memoryOptions: { v: MemoryChoice; label: string }[] = [
    { v: "archive", label: t("agretire.mem.archive") },
    { v: "handover", label: t("agretire.mem.handover") },
    { v: "delete", label: t("agretire.mem.delete") },
  ];
  const taskOptions: { v: TasksChoice; label: string }[] = [
    { v: "cancel", label: t("agretire.tasks.cancel") },
    { v: "reassign", label: t("agretire.tasks.reassign") },
  ];
  const open = preview?.open_tasks ?? 0;

  return (
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-black/40 p-0 sm:items-center sm:p-4" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div role="dialog" aria-modal="true" aria-labelledby={`${uid}-h`} data-testid="retire-dialog" className="max-h-[92vh] w-full max-w-lg overflow-y-auto rounded-t-[10px] border border-line bg-white p-4 shadow-xl sm:rounded-[10px]">
        <h2 id={`${uid}-h`} className="text-[15px] font-semibold text-ink">{t("agretire.title", { name })}</h2>
        <p className="mt-1 text-[12.5px] text-ink2">{t("agretire.intro", { name })}</p>
        {loadErr != null && <ErrorNote err={loadErr} className="mt-3" />}
        {!preview && loadErr == null && <p className="mt-3 text-[13px] text-mute">{t("org.loading")}</p>}
        {preview && (
          <div className="mt-3 grid gap-3">
            <Choice name="memory" legend={t("agretire.mem.legend")} value={form.memory} onChange={(v) => set("memory", v)} options={memoryOptions}>
              {form.memory === "handover" && <WhoTakes id={`${uid}-mem`} label={t("agretire.mem.who")} candidates={candidates} value={form.memoryTo} onChange={(v) => set("memoryTo", v)} />}
              {form.memory === "delete" && <p className="ml-6 text-[12px] text-amber-700">{t("agretire.mem.deleteNote")}</p>}
            </Choice>
            <fieldset className="grid gap-1 border-t border-line pt-3" data-testid="retire-files">
              <legend className="mb-1 text-[13px] font-semibold text-ink">{t("agretire.files.legend")}</legend>
              <p className="text-[13px] text-ink2">{t("agretire.files.stay", { office: preview.office_name || t("offices.general") })}</p>
            </fieldset>
            {open > 0 ? (
              <Choice name="tasks" legend={t("agretire.tasks.legend", { n: open })} value={form.tasks} onChange={(v) => set("tasks", v)} options={taskOptions}>
                {form.tasks === "reassign" && <WhoTakes id={`${uid}-task`} label={t("agretire.tasks.who")} candidates={candidates} value={form.tasksTo} onChange={(v) => set("tasksTo", v)} />}
                {form.tasks === "reassign" && <p className="ml-6 text-[12px] text-mute">{t("agretire.tasks.running")}</p>}
              </Choice>
            ) : (
              <fieldset className="grid gap-1 border-t border-line pt-3">
                <legend className="mb-1 text-[13px] font-semibold text-ink">{t("agretire.tasks.title")}</legend>
                <p className="text-[13px] text-ink2">{t("agretire.tasks.none")}</p>
              </fieldset>
            )}
            {preview.position && <p className="border-t border-line pt-3 text-[12.5px] text-ink2">{t("agretire.position", { name: preview.position })}</p>}
            <label className="grid gap-1 border-t border-line pt-3 text-[12px] text-mute">
              {t("agretire.reason")}
              <input value={form.note} maxLength={200} onChange={(e) => set("note", e.target.value)} className={inputCls} data-testid="retire-note" />
            </label>
          </div>
        )}
        <ErrorNote err={err} className="mt-3" />
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <button type="button" onClick={onClose} disabled={busy} className={btnGhost} data-testid="retire-cancel">{t("agretire.cancel")}</button>
          <button type="button" onClick={() => void go()} disabled={busy || !preview || !retireReady(form, candidates)} className={btnDanger} data-testid="retire-confirm">{t("agretire.confirm")}</button>
        </div>
      </div>
    </div>
  );
}

/** The «Dar de baja» action of an agent: a small button that opens the dialog. The server decides who may; the caller
 *  only shows it to whoever manages the agent's office (can_set_responsible says the same). */
export function RetireAgentButton({ id, name, onDone }: { id: string; name: string; onDone: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  if (MOCK) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} data-testid={`agent-dir-retire-${id}`} className="min-h-9 content-center text-ink2 hover:text-red-600 hover:underline sm:min-h-0">{t("agretire.action")}</button>
      {open && <RetireDialog id={id} name={name} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onDone(); }} />}
    </>
  );
}

function memorySummary(a: RetiredAgent, t: (k: string, v?: Record<string, string | number>) => string): string {
  if (a.memory_skipped) return t("agretire.list.memSkipped");
  if (a.memory === "handover") return t("agretire.list.memHandover", { name: a.memory_to_name || t("agretire.list.another") });
  return t(a.memory === "delete" ? "agretire.list.memDelete" : "agretire.list.memArchive");
}

/** «Dados de baja»: the retired agents the person manages, each with «Recontratar». Nothing when there are none. */
export function RetiredAgentsList({ refreshKey, onChanged }: { refreshKey?: number; onChanged: () => void }) {
  const { t, locale } = useT();
  const [items, setItems] = useState<RetiredAgent[]>([]);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState<unknown>(null);
  const [done, setDone] = useState("");

  const load = () => { agentLifecycleApi.retired().then((l) => setItems(sortRetired(l))).catch(() => setItems([])); }; // an extra: never blocks the screen
  useEffect(load, [refreshKey]);

  const rehire = async (a: RetiredAgent) => {
    setBusy(a.id); setErr(null); setDone("");
    try {
      const r = await agentLifecycleApi.rehire(a.id);
      setDone(t(r.memory_kept ? "agretire.list.back.memory" : "agretire.list.back", { name: a.name }));
      await useStore.getState().loadAll().catch(() => {}); // it is in the office again
      load(); onChanged();
    } catch (e) { setErr(e); }
    finally { setBusy(""); }
  };

  if (items.length === 0 && !done) return null;
  return (
    <section data-testid="retired-list" aria-labelledby="retired-h" className="rounded-[10px] border border-line px-3 py-3">
      <h2 id="retired-h" className="text-[14px] font-semibold text-ink">{t("agretire.list.title")} · {items.length}</h2>
      <p className="text-[12px] text-mute">{t("agretire.list.hint")}</p>
      {done && <p role="status" data-testid="retired-done" className="mt-2 text-[12.5px] font-semibold text-accent">{done}</p>}
      <ErrorNote err={err} className="mt-2" />
      <ul className="mt-2">
        {items.map((a) => (
          <li key={a.id} data-testid={`retired-${a.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line py-2">
            <span className="min-w-0 flex-1 basis-56 text-[13px]">
              <span className="font-semibold">{a.name}</span>
              <span className="block text-[12px] text-mute">{[a.title, a.office_name].filter(Boolean).join(" · ")}</span>
              <span className="block text-[12px] text-mute">
                {t("agretire.list.on", { date: new Date(a.retired_at).toLocaleDateString(locale), by: a.retired_by_name || t("agretire.list.someone") })}
                {" · "}{memorySummary(a, t)}
              </span>
              {a.note && <span className="block text-[12px] text-ink2">{a.note}</span>}
            </span>
            {a.can_rehire && <button type="button" disabled={busy === a.id} onClick={() => void rehire(a)} className={btnGhost} data-testid={`retired-rehire-${a.id}`}>{t("agretire.list.rehire")}</button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
