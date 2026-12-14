"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { ApiError } from "@/lib/api";
import { approvalSlaApi } from "@/lib/approvalSlaApi";
import { officesApi } from "@/lib/officesApi";
import { ORG, effectiveSla, hoursToDays, slaErrorKey, slaProblem, type SlaConfig, type SlaView } from "@/lib/approvalSlaLogic";
import { treeOrder, type TreeOffice } from "@/lib/rolloutLogic";
import { Btn, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

const inputCls = "min-h-9 w-24 rounded-[10px] border border-line bg-panel px-2 text-right font-mono text-[13px] text-ink";

/**
 * Plazos de aprobación: how long each level of the chain (leader, leader above, direction) waits before an approval goes up, and
 * how often the level in course is reminded. Set for the whole company and per department; what is set above is inherited and the
 * strictest plazo wins. After the last plazo the approval expires as a rejection that does not count against the agent.
 */
export function ApprovalSlaPanel() {
  const { t } = useT();
  const [view, setView] = useState<SlaView | null>(null);
  const [offices, setOffices] = useState<TreeOffice[]>([]);
  const [err, setErr] = useState<unknown>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<string | null>(null); // dept id, "" = the company, null = none
  const seq = useRef(0);

  const load = useCallback(async () => {
    const n = ++seq.current;
    try {
      const [v, o] = await Promise.all([approvalSlaApi.list(), officesApi.list().catch(() => null)]);
      if (n !== seq.current) return;
      setView(v); if (o) setOffices(o.offices.map((x) => ({ id: x.id, name: x.name, parent_id: x.parent_id, general: false }))); setErr(null);
    } catch (e) { if (n === seq.current) setErr(e); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setMsg(""); setErr(null);
    try { await fn(); setMsg(ok); setEditing(null); await load(); }
    catch (e) { const k = e instanceof ApiError ? slaErrorKey(e.status) : undefined; if (k) setMsg(t(k)); else setErr(e); }
    finally { setBusy(false); }
  };

  const plazos = view?.plazos ?? [];
  const canEdit = !!view?.can_edit;
  const own = useMemo(() => new Map(plazos.map((p) => [p.dept_id, p])), [plazos]);
  const tree = useMemo(() => treeOrder(offices), [offices]);
  const nameOf = (id: string) => (id === ORG ? t("sla.org") : offices.find((o) => o.id === id)?.name ?? id);

  const rowFor = (id: string, label: string, level: number) => {
    const mine = own.get(id);
    const eff = effectiveSla(id, plazos, offices);
    return (
      <tr key={id || "org"} className="border-t border-line align-top" data-testid={`sla-row-${id || "org"}`}>
        <td className="py-2" style={{ paddingLeft: level * 16 }}>{level > 0 && <span aria-hidden className="mr-1 text-mute">›</span>}<span className="font-medium text-ink">{label}</span></td>
        <td className="py-2 text-ink2">{mine ? <Hours level={mine.level_hours} remind={mine.remind_hours} /> : <span className="text-mute">{t("sla.none")}</span>}</td>
        <td className="py-2 text-ink2" data-testid={`sla-eff-${id || "org"}`}>
          {eff.level_hours === 0 ? <span className="text-mute">{t("sla.notSet")}</span> : (
            <>
              <Hours level={eff.level_hours} remind={eff.remind_hours} />
              <span className="block text-[11.5px] text-mute">
                {eff.level_from === id ? t("sla.src.own")
                  : eff.level_from === ORG ? t("sla.src.org")
                  : t("sla.src.dept", { name: nameOf(eff.level_from) })}
                {mine && eff.level_from !== id && eff.level_hours < mine.level_hours ? ` · ${t("sla.stricter")}` : ""}
              </span>
            </>
          )}
        </td>
        <td className="py-2 text-right">
          {canEdit && editing !== id && (
            <span className="flex justify-end gap-1">
              <Btn onClick={() => { setEditing(id); setMsg(""); }} data-testid={`sla-edit-${id || "org"}`}>{mine ? t("sla.edit") : t("sla.set")}</Btn>
              {mine && <Btn disabled={busy} onClick={() => { if (window.confirm(t("sla.clear.confirm", { name: label }))) void act(() => approvalSlaApi.clear(id), t("sla.cleared")); }}>{t("sla.clear")}</Btn>}
            </span>
          )}
        </td>
      </tr>
    );
  };

  const editRow = (id: string) => (
    <tr key={`${id || "org"}-edit`} className="bg-panel2/40"><td colSpan={4} className="px-2 py-2">
      <EditForm dept={id} name={nameOf(id)} initial={own.get(id)} busy={busy} onCancel={() => setEditing(null)}
        onSave={(c) => void act(() => approvalSlaApi.set(c), t("sla.saved"))} />
    </td></tr>
  );

  return (
    <div data-testid="sla-panel" className="mx-auto max-w-5xl space-y-4 px-4 py-4 sm:px-6">
      <div>
        <h2 className="text-[15px] font-semibold text-ink">{t("sla.title")} <ConceptHelp id="approval" className="ml-1.5" /></h2>
        <p className="mt-1 max-w-3xl text-[12.5px] text-mute">{canEdit ? t("sla.body") : t("sla.body.lead")}</p>
      </div>
      <p className="max-w-3xl rounded-[10px] border border-accent/25 bg-accent/5 px-3 py-2 text-[12.5px] text-ink2" data-testid="sla-rule">{t("sla.rule")}</p>
      {err != null && <ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "sla.err.load" }} />}
      {msg && <p role="status" data-testid="sla-msg" className="rounded-[10px] border border-line bg-panel px-3 py-2 text-[12.5px] text-ink2">{msg}</p>}
      {!view && err == null && <Loading rows={3} />}
      {view && (
        <section className="overflow-x-auto rounded-xl border border-line bg-panel p-4">
          <table className="w-full text-left text-[12.5px]">
            <thead className="text-mute"><tr><th className="py-1 font-medium">{t("sla.col.dept")}</th><th className="font-medium">{t("sla.col.own")}</th><th className="font-medium">{t("sla.col.eff")}</th><th className="w-44" /></tr></thead>
            <tbody>
              {rowFor(ORG, t("sla.org"), 0)}
              {editing === ORG && editRow(ORG)}
              {tree.map((o) => [rowFor(o.id, o.name, o.level + 1), editing === o.id ? editRow(o.id) : null])}
            </tbody>
          </table>
          {plazos.length === 0 && <p className="mt-2 text-[12.5px] text-mute" data-testid="sla-empty">{t("sla.empty")}</p>}
          <p className="mt-3 text-[11.5px] text-mute">{t("sla.expire")}</p>
        </section>
      )}
    </div>
  );
}

function Hours({ level, remind }: { level: number; remind: number }) {
  const { t } = useT();
  return (
    <span>
      {t("sla.level", { h: level, d: hoursToDays(level) })}
      <span className="block text-[11.5px] text-mute">{remind > 0 ? t("sla.remind", { h: remind }) : t("sla.noRemind")}</span>
    </span>
  );
}

function EditForm({ dept, name, initial, busy, onSave, onCancel }: { dept: string; name: string; initial?: SlaConfig; busy: boolean; onSave: (c: SlaConfig) => void; onCancel: () => void }) {
  const { t } = useT();
  const [level, setLevel] = useState(initial ? String(initial.level_hours) : "");
  const [remind, setRemind] = useState(initial && initial.remind_hours > 0 ? String(initial.remind_hours) : "");
  const [shown, setShown] = useState(false);
  const problem = slaProblem(level, remind);
  return (
    <form data-testid="sla-form" className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (problem) { setShown(true); return; } onSave({ dept_id: dept, level_hours: Number(level), remind_hours: remind.trim() === "" ? 0 : Number(remind) }); }}>
      <span className="basis-full text-[12.5px] font-medium text-ink">{t("sla.form.for", { name })}</span>
      <label className="text-[11.5px] font-medium text-mute"><span className="mb-1 block">{t("sla.f.level")}</span><input data-testid="sla-f-level" inputMode="numeric" value={level} onChange={(e) => setLevel(e.target.value)} className={inputCls} /></label>
      <label className="text-[11.5px] font-medium text-mute"><span className="mb-1 block">{t("sla.f.remind")}</span><input data-testid="sla-f-remind" inputMode="numeric" value={remind} onChange={(e) => setRemind(e.target.value)} className={inputCls} /></label>
      <Btn kind="primary" type="submit" disabled={busy} data-testid="sla-save">{t("sla.save")}</Btn>
      <Btn onClick={onCancel}>{t("ro.cancel")}</Btn>
      <span className="basis-full text-[11.5px] text-mute">{t("sla.f.hint")}</span>
      {shown && problem && <span role="alert" className="basis-full text-[12.5px] text-err">{t(problem)}</span>}
    </form>
  );
}
