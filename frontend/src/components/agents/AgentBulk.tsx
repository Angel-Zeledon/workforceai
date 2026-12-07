"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { toast } from "@/lib/toast";
import { errorText } from "@/lib/errors";
import { skillsApi, type Skill } from "@/lib/skills";
import { connApi } from "@/lib/connections/api";
import type { Connection } from "@/lib/connections/types";
import { positionsApi, type PositionsView } from "@/lib/positions";
import { agentBulkApi } from "@/lib/agentBulkApi";
import { officeFilterChoices } from "@/lib/agentOfficesLogic";
import type { DirectoryEntry, OfficeView } from "@/lib/officesLogic";
import {
  LEVELS, TONES, cloneTargets, emptyForm, fieldKey, formIssue, nothingToDo, pickAgents, previewParts, reasonKey, request, toggleId,
  type BulkAnswer, type BulkForm, type BulkItem, type PlainLevel,
} from "@/lib/agentBulkLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** The bar of "Cambiar varios": how many are marked, a way to mark a whole department or one position, and the button that
 *  opens the panel. The marks themselves live in the list. */
export function BulkBar({ entries, selected, general, onSelect, onClear, onOpen }: {
  entries: DirectoryEntry[]; selected: string[]; general: string;
  onSelect: (ids: string[]) => void; onClear: () => void; onOpen: () => void;
}) {
  const { t } = useT();
  const choices = useMemo(() => officeFilterChoices(entries.filter((e) => e.rights.edit), general), [entries, general]);
  const [office, setOffice] = useState("");
  const [position, setPosition] = useState("");
  const [view, setView] = useState<PositionsView | null>(null);
  useEffect(() => {
    setPosition("");
    setView(null);
    if (!office || office === "general") return;
    let live = true;
    positionsApi.list(office).then((v) => { if (live) setView(v); }).catch(() => { if (live) setView(null); });
    return () => { live = false; };
  }, [office]);
  const positionOf = useMemo(() => Object.fromEntries((view?.agents ?? []).map((a) => [a.id, a.position_id])), [view]);
  const mark = () => {
    const editable = entries.filter((e) => e.rights.edit);
    const ids = pickAgents(editable, office, positionOf, position);
    onSelect([...new Set([...selected, ...ids])]);
  };
  return (
    <div data-testid="bulk-bar" className="sticky top-0 z-10 grid gap-2 rounded-[10px] border border-accent/40 bg-panel px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[12.5px]">
        <span data-testid="bulk-count" className="font-semibold text-ink">{t("agbulk.marked", { count: selected.length })}</span>
        <span className="text-mute">{t("agbulk.pick.title")}</span>
        <select aria-label={t("agbulk.pick.office")} data-testid="bulk-pick-office" value={office} onChange={(e) => setOffice(e.target.value)} className={`${inputCls} w-auto min-w-[10rem]`}>
          <option value="">{t("agbulk.pick.office")}</option>
          {choices.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
        </select>
        {view && view.positions.length > 0 && (
          <select aria-label={t("agbulk.pick.position")} data-testid="bulk-pick-position" value={position} onChange={(e) => setPosition(e.target.value)} className={`${inputCls} w-auto min-w-[10rem]`}>
            <option value="">{t("agbulk.pick.anyPosition")}</option>
            {view.positions.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        )}
        <button type="button" data-testid="bulk-pick-mark" disabled={!office} onClick={mark} className={btnGhost}>{t("agbulk.pick.mark")}</button>
        <span className="ml-auto flex items-center gap-2">
          {selected.length > 0 && <button type="button" data-testid="bulk-clear" onClick={onClear} className={btnGhost}>{t("agbulk.clear")}</button>}
          <button type="button" data-testid="bulk-open" disabled={selected.length === 0} onClick={onOpen} className={btnPrimary}>{t("agbulk.change")}</button>
        </span>
      </div>
    </div>
  );
}

type Phase = "form" | "preview" | "done";

function Choice({ label, on, onChange, testid }: { label: string; on: boolean; onChange: () => void; testid?: string }) {
  return (
    <label className="flex min-h-9 items-center gap-2 text-[13px] text-ink sm:min-h-0">
      <input type="checkbox" data-testid={testid} checked={on} onChange={onChange} className="h-4 w-4 accent-[#0A66C2]" />
      <span className="min-w-0 break-words">{label}</span>
    </label>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <fieldset className="grid gap-2 rounded-[10px] border border-line p-3">
      <legend className="px-1 text-[12.5px] font-semibold text-ink">{title}</legend>
      {hint && <p className="text-[12px] text-mute">{hint}</p>}
      {children}
    </fieldset>
  );
}

/** The panel: what to change, a preview of what would happen to each agent, then apply. Nothing is applied before the
 *  person has seen the preview of exactly what they ticked. */
export function BulkPanel({ ids, onClose, onDone }: { ids: string[]; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [form, setForm] = useState<BulkForm>(emptyForm);
  const [phase, setPhase] = useState<Phase>("form");
  const [answer, setAnswer] = useState<BulkAnswer | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showAgents, setShowAgents] = useState(false);
  const [skills, setSkills] = useState<Skill[]>([]);
  const [conns, setConns] = useState<Connection[]>([]);
  useEffect(() => {
    skillsApi.list().then((l) => setSkills(l.filter((s) => s.status === "active"))).catch(() => setSkills([]));
    connApi.list().then((l) => setConns(l.filter((c) => c.status === "active"))).catch(() => setConns([]));
  }, []);
  const skillName = useMemo(() => Object.fromEntries(skills.map((s) => [s.id, s.name])), [skills]);
  const connName = useMemo(() => Object.fromEntries(conns.map((c) => [c.id, c.label])), [conns]);

  const edit = (f: (x: BulkForm) => BulkForm) => { setForm(f); setPhase("form"); setAnswer(null); setError(""); }; // a changed form needs a new preview
  const issue = formIssue(form);

  const run = async (dry: boolean) => {
    setBusy(true);
    setError("");
    try {
      const a = await agentBulkApi.run(request(ids, form, dry));
      setAnswer(a);
      setPhase(dry ? "preview" : "done");
      if (!dry) {
        await useStore.getState().loadAll();
        toast(t("agbulk.done", { count: a.summary.change + a.summary.partial }));
        onDone();
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const itemText = (it: BulkItem): string => {
    const what = t(fieldKey(it.field)) + (it.item ? ` · ${skillName[it.item] ?? connName[it.item] ?? t("agbulk.unknownItem")}` : "");
    const state = it.status === "change" ? t(phase === "done" ? "agbulk.state.done" : "agbulk.state.change") : it.status === "same" ? t("agbulk.state.same") : t(reasonKey(it.field, it.reason));
    return it.field === "all" ? state : `${what}: ${state}`;
  };

  const parts = answer ? previewParts(answer) : null;
  return (
    <section data-testid="bulk-panel" aria-labelledby="bulk-title" className="grid gap-3 rounded-[10px] border border-line p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id="bulk-title" className="text-[14px] font-semibold text-ink">{t("agbulk.panel.title", { count: ids.length })}</h3>
        <button type="button" onClick={onClose} className="text-[12px] font-semibold text-ink2 hover:underline">{t("agbulk.panel.close")}</button>
      </div>
      <p className="text-[12.5px] text-mute">{t("agbulk.panel.hint")}</p>

      {phase === "form" && (
        <div className="grid gap-3">
          <Section title={t("agbulk.f.tone")}>
            <Choice label={t("agbulk.f.change")} on={form.tone.on} testid="bulk-tone-on" onChange={() => edit((f) => ({ ...f, tone: { ...f.tone, on: !f.tone.on } }))} />
            {form.tone.on && (
              <select aria-label={t("agbulk.f.tone")} data-testid="bulk-tone" value={form.tone.value} onChange={(e) => edit((f) => ({ ...f, tone: { ...f.tone, value: e.target.value } }))} className={inputCls}>
                {TONES.map((x) => <option key={x} value={x}>{t(`tone.${x}`)}</option>)}
              </select>
            )}
          </Section>
          <Section title={t("agbulk.f.level")} hint={t("agbulk.f.level.hint")}>
            <Choice label={t("agbulk.f.change")} on={form.level.on} testid="bulk-level-on" onChange={() => edit((f) => ({ ...f, level: { ...f.level, on: !f.level.on } }))} />
            {form.level.on && (
              <select aria-label={t("agbulk.f.level")} data-testid="bulk-level" value={form.level.value} onChange={(e) => edit((f) => ({ ...f, level: { ...f.level, value: e.target.value as PlainLevel } }))} className={inputCls}>
                {LEVELS.map((x) => <option key={x} value={x}>{t(`perm.level.${x}`)}</option>)}
              </select>
            )}
          </Section>
          <Section title={t("agbulk.f.budget")} hint={t("agbulk.f.budget.hint")}>
            <Choice label={t("agbulk.f.change")} on={form.budget.on} testid="bulk-budget-on" onChange={() => edit((f) => ({ ...f, budget: { ...f.budget, on: !f.budget.on } }))} />
            {form.budget.on && (
              <input inputMode="decimal" aria-label={t("agbulk.f.budget")} data-testid="bulk-budget" value={form.budget.value} placeholder="50" onChange={(e) => edit((f) => ({ ...f, budget: { ...f.budget, value: e.target.value } }))} className={`${inputCls} max-w-[10rem]`} />
            )}
          </Section>
          <Section title={t("agbulk.f.skills")}>
            {skills.length === 0 ? <p className="text-[12px] text-mute">{t("agbulk.f.empty")}</p> : (
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="grid gap-1" data-testid="bulk-skills-add"><div className="text-[12px] font-semibold text-ink2">{t("agbulk.f.add")}</div>
                  {skills.map((s) => <Choice key={s.id} label={s.name} on={form.skillsAdd.includes(s.id)} onChange={() => edit((f) => ({ ...f, skillsAdd: toggleId(f.skillsAdd, s.id) }))} />)}
                </div>
                <div className="grid gap-1" data-testid="bulk-skills-remove"><div className="text-[12px] font-semibold text-ink2">{t("agbulk.f.remove")}</div>
                  {skills.map((s) => <Choice key={s.id} label={s.name} on={form.skillsRemove.includes(s.id)} onChange={() => edit((f) => ({ ...f, skillsRemove: toggleId(f.skillsRemove, s.id) }))} />)}
                </div>
              </div>
            )}
          </Section>
          <Section title={t("agbulk.f.connections")} hint={t("agbulk.f.connections.hint")}>
            {conns.length === 0 ? <p className="text-[12px] text-mute">{t("agbulk.f.empty")}</p> : (
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="grid gap-1" data-testid="bulk-conn-add"><div className="text-[12px] font-semibold text-ink2">{t("agbulk.f.add")}</div>
                  {conns.map((c) => <Choice key={c.id} label={c.label} on={form.connAdd.includes(c.id)} onChange={() => edit((f) => ({ ...f, connAdd: toggleId(f.connAdd, c.id) }))} />)}
                </div>
                <div className="grid gap-1" data-testid="bulk-conn-remove"><div className="text-[12px] font-semibold text-ink2">{t("agbulk.f.remove")}</div>
                  {conns.map((c) => <Choice key={c.id} label={c.label} on={form.connRemove.includes(c.id)} onChange={() => edit((f) => ({ ...f, connRemove: toggleId(f.connRemove, c.id) }))} />)}
                </div>
              </div>
            )}
          </Section>
          {issue && <p data-testid="bulk-issue" className="text-[12.5px] text-mute">{t(`agbulk.issue.${issue}`)}</p>}
          <div><button type="button" data-testid="bulk-preview" disabled={busy || issue !== null} onClick={() => run(true)} className={btnPrimary}>{t(busy ? "agbulk.previewing" : "agbulk.preview")}</button></div>
        </div>
      )}

      {answer && parts && phase !== "form" && (
        <div data-testid={phase === "done" ? "bulk-result" : "bulk-answer"} className="grid gap-2 text-[13px]">
          <p className="font-semibold text-ink" data-testid="bulk-sum-change">
            {nothingToDo(answer) ? t("agbulk.sum.nothing") : t(phase === "done" ? "agbulk.sum.changed" : "agbulk.sum.change", { count: parts.change })}
          </p>
          {parts.same > 0 && <p className="text-ink2">{t("agbulk.sum.same", { count: parts.same })}</p>}
          {parts.refusals.map((r) => <p key={`${r.field}|${r.key}`} data-testid="bulk-sum-refusal" className="text-ink2">{t("agbulk.sum.refused", { count: r.count, reason: t(r.key) })}</p>)}
          <button type="button" onClick={() => setShowAgents(!showAgents)} aria-expanded={showAgents} className="w-fit text-[12px] font-semibold text-accent hover:underline">{t(showAgents ? "agbulk.agents.hide" : "agbulk.agents.show")}</button>
          {showAgents && (
            <ul data-testid="bulk-agents" className="grid gap-1.5">
              {answer.agents.map((a) => (
                <li key={a.id} className="rounded-lg border border-line/70 px-3 py-2">
                  <div className="text-[13px] font-semibold text-ink">{a.name || t("agbulk.unknownAgent")}{a.office_name && <span className="ml-2 text-[12px] font-normal text-mute">{a.office_name}</span>}</div>
                  <ul className="mt-0.5 text-[12px] text-ink2">{a.changes.map((it, i) => <li key={i}>{itemText(it)}</li>)}</ul>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center gap-2 pt-1">
            {phase === "preview" && (
              <>
                {!nothingToDo(answer) && <button type="button" data-testid="bulk-apply" disabled={busy} onClick={() => run(false)} className={btnPrimary}>{t(busy ? "agbulk.applying" : "agbulk.apply", { count: parts.change })}</button>}
                <button type="button" onClick={() => { setPhase("form"); setAnswer(null); }} className={btnGhost}>{t("agbulk.back")}</button>
              </>
            )}
            {phase === "done" && <button type="button" data-testid="bulk-finish" onClick={onClose} className={btnPrimary}>{t("agbulk.finish")}</button>}
          </div>
        </div>
      )}
      {error && <p role="alert" data-testid="bulk-error" className="text-[12.5px] font-semibold text-red-600">{error}</p>}
    </section>
  );
}

/** "Clonar" under an agent's row: a name (optional) and the department; the copy never takes memory, conversations or files. */
export function CloneBox({ entry, offices, admin, onClose, onDone }: { entry: DirectoryEntry; offices: OfficeView[]; admin: boolean; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const targets = useMemo(() => cloneTargets(offices, admin), [offices, admin]);
  const [name, setName] = useState("");
  const [office, setOffice] = useState(entry.office_id || "general");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = async () => {
    setBusy(true);
    setError("");
    try {
      const r = await agentBulkApi.clone(entry.id, { name: name.trim() || undefined, office_id: office });
      await useStore.getState().loadAll();
      toast(t("agbulk.clone.done", { name: r.agent.name }));
      if (r.skipped.length > 0) toast(t("agbulk.clone.skipped", { count: r.skipped.length }));
      onDone();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div data-testid={`clone-box-${entry.id}`} className="grid w-full gap-2 rounded-[10px] border border-line bg-panel p-3">
      <div className="text-[13px] font-semibold text-ink">{t("agbulk.clone.title", { name: entry.name })}</div>
      <p className="text-[12px] text-mute">{t("agbulk.clone.hint")}</p>
      <div className="flex flex-col gap-2 sm:flex-row">
        <input data-testid="clone-name" aria-label={t("agbulk.clone.name")} placeholder={t("agbulk.clone.name")} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} className={`${inputCls} sm:flex-1`} />
        {targets.length > 1 && (
          <select data-testid="clone-office" aria-label={t("agbulk.clone.office")} value={office} onChange={(e) => setOffice(e.target.value)} className={`${inputCls} sm:w-auto sm:min-w-[12rem]`}>
            {targets.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        )}
      </div>
      {error && <p role="alert" data-testid="clone-error" className="text-[12.5px] font-semibold text-red-600">{error}</p>}
      <div className="flex gap-2">
        <button type="button" data-testid="clone-go" disabled={busy} onClick={go} className={btnPrimary}>{t(busy ? "agbulk.clone.busy" : "agbulk.clone.go")}</button>
        <button type="button" onClick={onClose} className={btnGhost}>{t("agbulk.clone.cancel")}</button>
      </div>
    </div>
  );
}
