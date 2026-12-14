"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { rolloutApi } from "@/lib/rolloutApi";
import { officesApi } from "@/lib/officesApi";
import {
  EMPTY_WAVE_FORM, MANUAL_ITEMS, activeCriteria, canDecide, canMoveDepartment, checklistRows, criteriaProgress, criterionUnit, formOfWave, observeDaysLeft,
  readyCount, reasonProblem, rolloutErrorKey, round2, unassigned, waveFormProblem,
  type CriterionResult, type RoAction, type RoDept, type RoView, type RoWave, type RoWaveForm, type TreeOffice,
} from "@/lib/rolloutLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const inputCls = "min-h-9 w-full rounded-[10px] border border-line bg-panel px-2 text-[13px] text-ink";

/**
 * Despliegue por oleadas: Dirección de negocio plans the waves, puts the departments (tree) in them, follows each department's
 * checklist and the entry criteria, starts a wave and takes the go / no-go with a written reason. The server decides who may
 * do each thing (whoever started a wave cannot decide it) and its refusal is shown here in plain words.
 */
export function RolloutPanel() {
  const { t } = useT();
  const [view, setView] = useState<RoView | null>(null);
  const [offices, setOffices] = useState<TreeOffice[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [creating, setCreating] = useState(false);
  const seq = useRef(0);
  const now = Date.now();

  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      const [v, o] = await Promise.all([rolloutApi.overview(), officesApi.list().catch(() => null)]);
      if (n !== seq.current) return;
      setView(v); if (o) setOffices(o.offices); setErr(null);
    } catch (e) { if (n === seq.current) setErr(e); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  /** Runs a change; a known refusal reads as its own sentence, anything else goes through the generic error note. */
  const act = async (action: RoAction, fn: () => Promise<unknown>, ok = "") => {
    setBusy(true); setMsg(""); setErr(null);
    try { await fn(); if (ok) setMsg(ok); await load(); }
    catch (e) {
      const k = e instanceof ApiError ? rolloutErrorKey(e.status, e.code, action) : undefined;
      if (k) { setMsg(t(k)); await load(); } else setErr(e);
    } finally { setBusy(false); }
  };

  const ov = view?.rollout;
  const waves = ov?.waves ?? [];
  const free = useMemo(() => unassigned(offices, waves), [offices, waves]);
  const canPlan = !!view?.can_plan;

  return (
    <div data-testid="rollout-panel" className="mx-auto max-w-5xl space-y-4 px-4 py-4 sm:px-6">
      <div>
        <h2 className="text-[15px] font-semibold text-ink">{t("ro.title")} <ConceptHelp id="wave" className="ml-1.5" /></h2>
        <p className="mt-1 max-w-3xl text-[12.5px] text-mute">{canPlan ? t("ro.body") : t("ro.body.lead")}</p>
      </div>
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "ro.err.load" }} />}
      {msg && <p role="status" data-testid="rollout-msg" className="rounded-[10px] border border-line bg-panel px-3 py-2 text-[12.5px] text-ink2">{msg}</p>}
      {!view && err == null && <Loading rows={4} />}
      {ov && ov.enabled && <p className="rounded-[10px] border border-accent/25 bg-accent/5 px-3 py-2 text-[12.5px] text-ink2">{t("ro.enabled")}</p>}
      {ov && waves.length === 0 && <p data-testid="rollout-empty" className="text-[13px] text-mute">{canPlan ? t("ro.empty") : t("ro.empty.lead")}</p>}

      {waves.map((w) => (
        <WaveCard key={w.id} wave={w} now={now} canPlan={canPlan} canConnectors={!!view?.can_confirm_connectors} busy={busy}
          decisions={(ov?.decisions ?? []).filter((d) => d.wave_id === w.id)} act={act} />
      ))}

      {canPlan && ov && (
        <section className="rounded-xl border border-line bg-panel p-4">
          <h3 className="text-[13.5px] font-semibold text-ink">{t("ro.free.title")}</h3>
          {offices.length === 0 ? <p className="mt-1 text-[12.5px] text-mute">{t("ro.free.noOffices")}</p>
            : free.length === 0 ? <p data-testid="rollout-free-none" className="mt-1 text-[12.5px] text-mute">{t("ro.free.none")}</p>
            : (
              <>
                <p className="mt-1 text-[12.5px] text-mute">{t("ro.free.body")}</p>
                <ul className="mt-2 divide-y divide-line" data-testid="rollout-free">
                  {free.map((o) => <FreeRow key={o.id} o={o} waves={waves.filter((w) => canMoveDepartment(w))} busy={busy} onAssign={(wave) => void act("assign", () => rolloutApi.assign(wave, o.id), t("ro.assigned", { name: o.name }))} />)}
                </ul>
              </>
            )}
        </section>
      )}

      {canPlan && ov && (creating
        ? <WaveForm initial={EMPTY_WAVE_FORM} busy={busy} submitKey="ro.create" onCancel={() => setCreating(false)}
            onSubmit={async (f) => { await act("plan", () => rolloutApi.create(f), t("ro.created")); setCreating(false); }} />
        : <div><Btn kind="primary" onClick={() => setCreating(true)} data-testid="rollout-new">{t("ro.new")}</Btn></div>)}
    </div>
  );
}

function FreeRow({ o, waves, busy, onAssign }: { o: TreeOffice & { level: number }; waves: RoWave[]; busy: boolean; onAssign: (wave: string) => void }) {
  const { t } = useT();
  const [wave, setWave] = useState("");
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 py-2" data-testid={`rollout-free-${o.id}`}>
      <span className="text-[13px] text-ink" style={{ paddingLeft: o.level * 16 }}>{o.level > 0 && <span aria-hidden className="mr-1 text-mute">›</span>}{o.name}</span>
      <span className="flex items-center gap-2">
        <select aria-label={t("ro.free.pick")} value={wave} onChange={(e) => setWave(e.target.value)} className="min-h-9 rounded-[10px] border border-line bg-panel px-2 text-[12.5px] text-ink">
          <option value="">{t("ro.free.pick")}</option>
          {waves.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
        </select>
        <Btn disabled={busy || !wave} onClick={() => onAssign(wave)}>{t("ro.free.assign")}</Btn>
      </span>
    </li>
  );
}

function WaveForm({ initial, busy, submitKey, onSubmit, onCancel }: { initial: RoWaveForm; busy: boolean; submitKey: string; onSubmit: (f: RoWaveForm) => Promise<void>; onCancel: () => void }) {
  const { t } = useT();
  const [f, setF] = useState(initial);
  const problem = waveFormProblem(f);
  const [shown, setShown] = useState(false);
  const set = (k: keyof RoWaveForm) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const fld = (k: keyof RoWaveForm, label: string, extra?: { type?: string; hint?: string }) => (
    <label className="block text-[11.5px] font-medium text-mute">
      <span className="mb-1 block">{label}</span>
      <input data-testid={`rollout-f-${k}`} type={extra?.type ?? "text"} value={f[k]} onChange={set(k)} className={inputCls} />
      {extra?.hint && <span className="mt-1 block text-[11px] font-normal">{extra.hint}</span>}
    </label>
  );
  return (
    <form data-testid="rollout-form" className="space-y-3 rounded-xl border border-line bg-panel p-4"
      onSubmit={(e) => { e.preventDefault(); if (problem) { setShown(true); return; } void onSubmit(f); }}>
      <h3 className="text-[13.5px] font-semibold text-ink">{t(submitKey === "ro.create" ? "ro.form.titleNew" : "ro.form.titleEdit")}</h3>
      <div className="grid gap-3 sm:grid-cols-2">
        {fld("name", t("ro.f.name"))}
        {fld("planned_start", t("ro.f.start"), { type: "date" })}
      </div>
      <p className="text-[12px] text-mute">{t("ro.f.criteria")}</p>
      <div className="grid gap-3 sm:grid-cols-3">
        {fld("observe_days", t("ro.f.days"), { hint: t("ro.f.days.hint") })}
        {fld("min_adoption_pct", t("ro.f.adoption"), { hint: t("ro.f.off") })}
        {fld("max_rejection_pct", t("ro.f.rejection"), { hint: t("ro.f.off") })}
        {fld("max_incidents", t("ro.f.incidents"), { hint: t("ro.f.incidents.hint") })}
        {fld("max_cost_per_person", t("ro.f.cost"), { hint: t("ro.f.off") })}
      </div>
      {shown && problem && <p role="alert" data-testid="rollout-form-err" className="text-[12.5px] text-err">{t(problem)}</p>}
      <div className="flex gap-2">
        <Btn kind="primary" type="submit" disabled={busy} data-testid="rollout-form-save">{t(submitKey)}</Btn>
        <Btn onClick={onCancel}>{t("ro.cancel")}</Btn>
      </div>
    </form>
  );
}

function WaveCard({ wave: w, now, canPlan, canConnectors, busy, decisions, act }: {
  wave: RoWave; now: number; canPlan: boolean; canConnectors: boolean; busy: boolean;
  decisions: RoView["rollout"]["decisions"]; act: (a: RoAction, fn: () => Promise<unknown>, ok?: string) => Promise<void>;
}) {
  const { t, locale } = useT();
  const [editing, setEditing] = useState(false);
  const rc = readyCount(w);
  const left = observeDaysLeft(w, now);
  const names = activeCriteria(w.criteria);
  const day = (iso?: string) => (iso ? new Date(iso).toLocaleDateString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR") : "");
  if (editing) {
    return <WaveForm initial={formOfWave(w)} busy={busy} submitKey="ro.save" onCancel={() => setEditing(false)}
      onSubmit={async (f) => { await act("plan", () => rolloutApi.update(w.id, f), t("ro.updated")); setEditing(false); }} />;
  }
  return (
    <section data-testid={`rollout-wave-${w.id}`} className="rounded-xl border border-line bg-panel p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-[14px] font-semibold text-ink">{t("ro.wave.n", { n: w.seq })} · {w.name}</h3>
          <p className="mt-0.5 text-[12px] text-mute">
            <span data-testid={`rollout-status-${w.id}`} className={`font-medium ${w.status === "completed" ? "text-ok" : w.status === "active" ? "text-accent" : "text-ink2"}`}>{t(`ro.status.${w.status}`)}</span>
            {w.planned_start && w.status === "planned" ? ` · ${t("ro.wave.planned", { day: day(w.planned_start) })}` : ""}
            {w.started_at ? ` · ${t("ro.wave.started", { day: day(w.started_at) })}` : ""}
            {w.completed_at ? ` · ${t("ro.wave.completed", { day: day(w.completed_at) })}` : ""}
          </p>
        </div>
        {canPlan && w.status === "planned" && (
          <div className="flex gap-2">
            <Btn onClick={() => setEditing(true)}>{t("ro.edit")}</Btn>
            <Btn kind="primary" disabled={busy || !w.can_start} data-testid={`rollout-start-${w.id}`}
              onClick={() => { if (window.confirm(t("ro.start.confirm", { name: w.name }))) void act("start", () => rolloutApi.start(w.id), t("ro.started")); }}>{t("ro.start")}</Btn>
          </div>
        )}
      </div>

      {w.status === "planned" && canPlan && (
        <p className="mt-2 text-[12px] text-mute" data-testid={`rollout-startnote-${w.id}`}>
          {w.departments.length === 0 ? t("ro.start.noDepts") : w.can_start ? t("ro.start.ok") : t("ro.start.blocked", { ready: rc.ready, total: rc.total })}
        </p>
      )}

      <div className="mt-3 rounded-[10px] bg-panel2/50 p-3 text-[12.5px] text-ink2">
        <div className="font-medium text-ink">{t("ro.criteria.title")} <ConceptHelp id="successCriteria" className="ml-1.5" /></div>
        <p className="mt-0.5">{t("ro.criteria.observe", { n: w.criteria.observe_days || 14 })}{names.length === 0 ? ` · ${t("ro.criteria.none")}` : ""}</p>
        {names.length > 0 && w.status === "planned" && (
          <ul className="mt-1 list-disc pl-5">{names.map((k) => <li key={k}>{t(`ro.crit.${k}.target`, { n: round2(targetOf(w, k)) })}</li>)}</ul>
        )}
        {w.status !== "planned" && <Results wave={w} left={left} />}
      </div>

      <ul className="mt-3 space-y-2" data-testid={`rollout-depts-${w.id}`}>
        {w.departments.map((d) => (
          <DeptRow key={d.dept_id} d={d} movable={canMoveDepartment(w)} canPlan={canPlan} canConnectors={canConnectors} busy={busy} act={act} />
        ))}
        {w.departments.length === 0 && <li className="text-[12.5px] text-mute">{t("ro.wave.noDepts")}</li>}
      </ul>

      {w.status === "active" && canPlan && <DecisionBox wave={w} now={now} busy={busy} act={act} />}
      {decisions.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-line pt-2 text-[12px] text-ink2" data-testid={`rollout-log-${w.id}`}>
          {decisions.map((d) => (
            <li key={d.id}>{t(`ro.dec.${d.kind}`, { who: d.actor, day: day(d.at) })}{d.override ? ` · ${t("ro.dec.override")}` : ""}{d.reason ? ` — ${d.reason}` : ""}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

function targetOf(w: RoWave, k: string): number {
  const c = w.criteria;
  return k === "adoption" ? c.min_adoption_pct : k === "quality" ? c.max_rejection_pct : k === "incidents" ? (c.max_incidents ?? 0) : c.max_cost_per_person;
}

/** The measured criteria of a running wave: how many are met, and each one against its target. */
function Results({ wave: w, left }: { wave: RoWave; left: number | null }) {
  const { t } = useT();
  const p = criteriaProgress(w.results);
  return (
    <div className="mt-2" data-testid={`rollout-results-${w.id}`}>
      {left !== null && <p className="text-[12px]">{left > 0 ? t("ro.observe.left", { n: left }) : t("ro.observe.done")}</p>}
      {p.total > 0 && (
        <>
          <div className="mt-1 flex items-center gap-2">
            <div role="progressbar" aria-valuenow={p.pct} aria-valuemin={0} aria-valuemax={100} aria-label={t("ro.crit.progress", { met: p.met, total: p.total })} className="h-2 w-40 overflow-hidden rounded-full bg-line">
              <div className="h-full bg-accent" style={{ width: `${p.pct}%` }} />
            </div>
            <span className="text-[12px] font-medium text-ink">{t("ro.crit.progress", { met: p.met, total: p.total })}</span>
          </div>
          <ul className="mt-1 space-y-0.5">{(w.results ?? []).map((r) => <ResultLine key={r.key} r={r} />)}</ul>
        </>
      )}
    </div>
  );
}

function ResultLine({ r }: { r: CriterionResult }) {
  const { t } = useT();
  const unit = criterionUnit(r.key);
  return (
    <li className="flex items-center gap-2 text-[12.5px]">
      <span aria-hidden className={r.met ? "text-ok" : "text-err"}>{r.met ? "●" : "○"}</span>
      <span className="text-ink">{t(`ro.crit.${r.key}`)}</span>
      <span className="text-mute">{t(`ro.crit.${r.key}.line`, { actual: t(unit, { n: round2(r.actual) }), target: t(unit, { n: round2(r.target) }) })}</span>
      <span className="sr-only">{r.met ? t("ro.crit.met") : t("ro.crit.notMet")}</span>
    </li>
  );
}

function DeptRow({ d, movable, canPlan, canConnectors, busy, act }: {
  d: RoDept; movable: boolean; canPlan: boolean; canConnectors: boolean; busy: boolean; act: (a: RoAction, fn: () => Promise<unknown>, ok?: string) => Promise<void>;
}) {
  const { t } = useT();
  const rows = checklistRows(d);
  return (
    <li data-testid={`rollout-dept-${d.dept_id}`} className="rounded-[10px] border border-line p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[13px] font-medium text-ink">{d.name}</span>
        <span className="flex items-center gap-2">
          <span className={`text-[12px] font-medium ${d.ready ? "text-ok" : "text-warn"}`}>{d.ready ? t("ro.dept.ready") : t("ro.dept.notReady")}</span>
          {canPlan && movable && <Btn disabled={busy} onClick={() => void act("assign", () => rolloutApi.unassign(d.dept_id), t("ro.unassigned", { name: d.name }))}>{t("ro.dept.remove")}</Btn>}
        </span>
      </div>
      <ul className="mt-2 grid gap-1 sm:grid-cols-2">
        {rows.map((r) => {
          const manual = (MANUAL_ITEMS as readonly string[]).includes(r.item);
          const locked = !manual || (r.item === "connectors_approved" && !canConnectors) || !movable;
          return (
            <li key={r.item} className="flex items-start gap-2 text-[12.5px] text-ink2">
              <input type="checkbox" className="mt-0.5" checked={r.done} disabled={busy || locked}
                aria-label={t(`ro.item.${r.item}`)} data-testid={`rollout-item-${d.dept_id}-${r.item}`}
                onChange={(e) => void act("readiness", () => rolloutApi.readiness(d.dept_id, r.item, e.target.checked, ""))} />
              <span>
                {t(`ro.item.${r.item}`)}
                <span className="block text-[11px] text-mute">{r.item === "leader_named" ? t("ro.item.leader_named.note") : r.item === "connectors_approved" && !canConnectors && !r.done ? t("ro.item.connectors.who") : r.by ? t("ro.item.by", { who: r.by }) : ""}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </li>
  );
}

/** Go / no-go with a written reason; going on although a criterion is not met needs the explicit tick and the reason. */
function DecisionBox({ wave: w, now, busy, act }: { wave: RoWave; now: number; busy: boolean; act: (a: RoAction, fn: () => Promise<unknown>, ok?: string) => Promise<void> }) {
  const { t } = useT();
  const [reason, setReason] = useState("");
  const [override, setOverride] = useState(false);
  const [shown, setShown] = useState(false);
  const open = canDecide(w, now);
  const unmet = (w.results ?? []).some((r) => !r.met);
  const problem = reasonProblem(reason);
  const decide = (kind: "go" | "no_go") => {
    if (problem) { setShown(true); return; }
    if (!window.confirm(t(kind === "go" ? "ro.decide.confirm.go" : "ro.decide.confirm.no_go", { name: w.name }))) return;
    void act("decide", () => rolloutApi.decide(w.id, kind, reason.trim(), override), t(kind === "go" ? "ro.decided.go" : "ro.decided.no_go"));
  };
  return (
    <div data-testid={`rollout-decision-${w.id}`} className="mt-3 space-y-2 border-t border-line pt-3">
      <h4 className="text-[13px] font-semibold text-ink">{t("ro.decide.title")}</h4>
      <p className="text-[12px] text-mute">{open ? t("ro.decide.body") : t("ro.decide.wait")}</p>
      <label className="block text-[11.5px] font-medium text-mute">
        <span className="mb-1 block">{t("ro.decide.reason")}</span>
        <textarea data-testid="rollout-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} className="w-full rounded-[10px] border border-line bg-panel p-2 text-[13px] text-ink" />
      </label>
      {unmet && open && (
        <label className="flex items-start gap-2 text-[12.5px] text-ink2">
          <input type="checkbox" className="mt-0.5" checked={override} onChange={(e) => setOverride(e.target.checked)} data-testid="rollout-override" />
          <span>{t("ro.decide.override")}</span>
        </label>
      )}
      {shown && problem && <p role="alert" className="text-[12.5px] text-err">{t(problem)}</p>}
      <p className="text-[11.5px] text-mute">{t("ro.decide.separation")}</p>
      <div className="flex gap-2">
        <Btn kind="ok" disabled={busy || !open} data-testid="rollout-go" onClick={() => decide("go")}>{t("ro.decide.go")}</Btn>
        <Btn kind="danger" disabled={busy || !open} data-testid="rollout-nogo" onClick={() => decide("no_go")}>{t("ro.decide.no_go")}</Btn>
      </div>
    </div>
  );
}

