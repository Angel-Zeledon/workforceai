"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { almApi, type EvalCase, type EvalSet, type Requirement } from "@/lib/almApi";
import { emptyCase, errorKey, requirementsFor, setInput, setProblem, splitLines, type OfficeNode } from "@/lib/almLogic";
import { officesApi } from "@/lib/officesApi";
import { Btn } from "../ui";
import { inputCls, Notice, Panel } from "./AdminParts";

const problemKey = { name: "alm.err.nameRequired", cases: "alm.err.casesRequired", prompt: "alm.err.promptRequired", criteria: "alm.err.criteriaRequired" } as const;

/** Evaluation sets (the cases an agent is graded on) and the evaluations each department requires before publishing.
 *  Whoever manages a department writes its sets and requirements; the server decides who that is. A requirement written
 *  on a department applies to everything under it: the screen shows where each one comes from. */
export function AdminEvals() {
  const { t } = useT();
  const [sets, setSets] = useState<EvalSet[]>([]);
  const [reqs, setReqs] = useState<Requirement[]>([]);
  const [offices, setOffices] = useState<(OfficeNode & { can_manage: boolean })[]>([]);
  const [err, setErr] = useState("");
  const [edit, setEdit] = useState<{ id: string | null; office: string; name: string; description: string; cases: EvalCase[] } | null>(null);
  const [office, setOffice] = useState("general");
  const [pick, setPick] = useState({ set: "", min: 70 });
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [s, r, o] = await Promise.all([almApi.sets(), almApi.requirements(), officesApi.list()]);
      setSets(s); setReqs(r);
      setOffices([{ id: "general", name: t("alm.set.general"), can_manage: o.me.admin }, ...o.offices.filter((x) => !x.general).map((x) => ({ id: x.id, name: x.path || x.name, parent_id: x.parent_id, can_manage: x.can_manage }))]);
      setErr("");
    } catch { setErr("alm.err.load"); }
  }, [t]);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); setErr(""); await load(); return true; } catch (e) {
      const a = e instanceof ApiError ? e : null;
      setErr(errorKey(a?.code, a?.status)); return false;
    } finally { setBusy(false); }
  };

  const manageable = offices.filter((o) => o.can_manage);
  const nameOf = (id: string) => offices.find((o) => o.id === id)?.name ?? "";
  const problem = edit ? setProblem(edit.name, edit.cases) : "";
  const rows = requirementsFor(office, offices, reqs);
  const canRequire = manageable.some((o) => o.id === office);
  const setName = (id: string) => sets.find((s) => s.id === id)?.name ?? "";

  const patchCase = (i: number, c: Partial<EvalCase>) => edit && setEdit({ ...edit, cases: edit.cases.map((x, j) => (j === i ? { ...x, ...c } : x)) });

  return (
    <div className="space-y-5" data-testid="adm-evals">
      {err && <Notice kind="err">{t(err)}</Notice>}
      <Panel title={t("alm.set.title")} body={t("alm.set.body")}>
        <ul className="space-y-1.5">
          {sets.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-2 text-[12.5px]">
              <span className="text-ink">{s.name} <span className="text-mute">({nameOf(s.office_id) || t("alm.set.general")} · {t("alm.cases", { n: s.case_count })})</span></span>
              {s.can_edit && (
                <span className="flex gap-2">
                  <Btn onClick={() => setEdit({ id: s.id, office: s.office_id, name: s.name, description: s.description, cases: s.cases.map((c) => ({ ...c })) })}>{t("alm.set.edit")}</Btn>
                  <Btn kind="danger" disabled={busy} onClick={() => void act(() => almApi.deleteSet(s.id))}>{t("alm.set.delete")}</Btn>
                </span>
              )}
            </li>
          ))}
          {sets.length === 0 && <li className="text-[12.5px] text-mute">{t("alm.set.none")}</li>}
        </ul>
        {manageable.length > 0 && !edit && (
          <div><Btn kind="primary" onClick={() => setEdit({ id: null, office: manageable[0].id, name: "", description: "", cases: [emptyCase()] })}>{t("alm.set.new")}</Btn></div>
        )}
        {edit && (
          <div className="space-y-3 rounded-[10px] border border-line p-4" data-testid="alm-set-editor">
            <label className="block text-[12px] text-ink2">{t("alm.set.office")}
              <select className={inputCls} value={edit.office} disabled={edit.id !== null} onChange={(e) => setEdit({ ...edit, office: e.target.value })}>
                {manageable.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
              </select>
            </label>
            <label className="block text-[12px] text-ink2">{t("alm.set.name")}
              <input className={inputCls} value={edit.name} maxLength={120} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
            </label>
            <label className="block text-[12px] text-ink2">{t("alm.set.description")}
              <input className={inputCls} value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })} />
            </label>
            {edit.cases.map((c, i) => (
              <div key={i} className="space-y-2 rounded-[10px] bg-panel2 p-3">
                <div className="flex items-center justify-between text-[12px] font-medium text-ink">
                  {t("alm.case.n", { n: i + 1 })}
                  <Btn onClick={() => setEdit({ ...edit, cases: edit.cases.filter((_, j) => j !== i) })}>{t("alm.case.remove")}</Btn>
                </div>
                <label className="block text-[12px] text-ink2">{t("alm.case.title")}
                  <input className={inputCls} value={c.title} maxLength={120} onChange={(e) => patchCase(i, { title: e.target.value })} />
                </label>
                <label className="block text-[12px] text-ink2">{t("alm.case.prompt")}
                  <textarea className={inputCls} rows={2} value={c.prompt} onChange={(e) => patchCase(i, { prompt: e.target.value })} />
                </label>
                <label className="block text-[12px] text-ink2">{t("alm.case.facts")}
                  <textarea className={inputCls} rows={2} value={c.facts.join("\n")} onChange={(e) => patchCase(i, { facts: splitLines(e.target.value) })} />
                </label>
                <label className="block text-[12px] text-ink2">{t("alm.case.forbidden")}
                  <textarea className={inputCls} rows={2} value={c.forbidden.join("\n")} onChange={(e) => patchCase(i, { forbidden: splitLines(e.target.value) })} />
                </label>
                <label className="flex items-center gap-2 text-[12px] text-ink2">
                  <input type="checkbox" className="h-4 w-4 accent-accent" checked={c.must_cite} onChange={(e) => patchCase(i, { must_cite: e.target.checked })} />
                  {t("alm.case.cite")}
                </label>
                <label className="block text-[12px] text-ink2">{t("alm.case.rubric")}
                  <textarea className={inputCls} rows={2} value={c.rubric} onChange={(e) => patchCase(i, { rubric: e.target.value })} />
                </label>
              </div>
            ))}
            {problem && <p role="alert" className="text-[12px] text-err">{t(problemKey[problem])}</p>}
            <div className="flex flex-wrap gap-2">
              <Btn onClick={() => setEdit({ ...edit, cases: [...edit.cases, emptyCase()] })}>{t("alm.case.add")}</Btn>
              <Btn kind="primary" disabled={busy || !!problem} onClick={async () => { if (await act(() => almApi.saveSet(edit.id, setInput(edit.office, edit.name, edit.description, edit.cases)))) setEdit(null); }}>{t("alm.set.save")}</Btn>
              <Btn onClick={() => setEdit(null)}>{t("alm.set.cancel")}</Btn>
            </div>
          </div>
        )}
      </Panel>

      <Panel title={t("alm.req.title")} body={t("alm.req.body")}>
        <label className="block text-[12px] text-ink2">{t("alm.req.office")}
          <select className={inputCls} value={office} onChange={(e) => setOffice(e.target.value)} data-testid="alm-req-office">
            {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
        </label>
        <ul className="space-y-1.5" data-testid="alm-req-list">
          {rows.map((r) => (
            <li key={r.req.id} className="flex items-center justify-between gap-2 text-[12.5px]">
              <span className="text-ink">
                {setName(r.req.set_id) || t("alm.req.hiddenSet")} · {t("alm.req.min", { n: r.req.min_score })}
                <span className="ml-1 text-mute">{r.inherited ? t("alm.req.inherited", { from: r.fromName || t("alm.set.general") }) : t("alm.req.own")}</span>
              </span>
              {!r.inherited && canRequire && <Btn disabled={busy} onClick={() => void act(() => almApi.removeRequirement(r.req.id))}>{t("alm.req.remove")}</Btn>}
            </li>
          ))}
          {rows.length === 0 && <li className="text-[12.5px] text-mute">{t("alm.req.none")}</li>}
        </ul>
        {canRequire && (
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-[12px] text-ink2">{t("alm.req.set")}
              <select className={inputCls} value={pick.set} onChange={(e) => setPick({ ...pick, set: e.target.value })}>
                <option value="">{t("alm.req.choose")}</option>
                {sets.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </label>
            <label className="text-[12px] text-ink2">{t("alm.req.minLabel")}
              <input className={inputCls} type="number" min={0} max={100} value={pick.min} onChange={(e) => setPick({ ...pick, min: Number(e.target.value) })} />
            </label>
            <Btn kind="primary" disabled={busy || !pick.set} onClick={() => void act(() => almApi.setRequirement({ office_id: office, set_id: pick.set, min_score: pick.min }))}>{t("alm.req.add")}</Btn>
          </div>
        )}
      </Panel>
    </div>
  );
}
