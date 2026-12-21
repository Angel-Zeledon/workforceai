"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { modelRoutingApi } from "@/lib/modelRoutingApi";
import { capChoices, capState, type AccessMode, type DeptCap, type RoutingView, type Tier } from "@/lib/modelRoutingLogic";
import { accessSummary, deptRows, isRuleDirty, pickedModels, selectableModels, type DeptRow } from "@/lib/deptModelsLogic";
import type { QuotaPeople } from "@/lib/personQuotaLogic";
import { Btn } from "../ui";
import { DeptLimitInput, DeptLimitNow } from "./AdminQuota";
import { inputCls } from "./AdminParts";

const capCls = "mb-1 text-[11.5px] font-medium text-mute";

/** Which models the accounts of one department may use: everything the company has, only the local ones, or some of them. */
function ModelsCell({ r, view, edit, run }: { r: DeptRow; view: RoutingView; edit: boolean; run: (f: () => Promise<RoutingView>) => void }) {
  const { t } = useT();
  const saved = { mode: (r.own?.mode ?? "all") as AccessMode, models: pickedModels(r.own, view.models) };
  const [mode, setMode] = useState<AccessMode>(saved.mode);
  const [picked, setPicked] = useState<string[]>(saved.models);
  const name = r.general ? t("dmodel.general") : r.name;
  const label = (id: string) => { const m = view.models.find((x) => x.id === id); return m ? `${m.label} · ${m.provider_label}` : id; };
  const s = accessSummary(r);
  const now = t("dmodel.canUse", { list: r.available.length > 3 ? t("dmodel.andMore", { list: r.available.slice(0, 3).map(label).join(", "), n: r.available.length - 3 }) : r.available.map(label).join(", ") });
  const hint = view.models.length === 0 ? null
    : r.available.length === 0 ? <p className="mt-1 text-[11.5px] font-medium text-err">{t("dmodel.noneLeft")}</p>
      : <p className="mt-1 text-[11.5px] text-mute">{now}</p>;
  if (!edit) return <>{t(s.key, s.vars)}{hint}</>;
  const offered = Array.from(new Set([...selectableModels(view, r.id), ...picked]));
  const save = (m: AccessMode, models: string[]) => run(() => modelRoutingApi.setDeptAccess(r.id, m === "list" ? { mode: m, models } : { mode: m }));
  const change = (m: AccessMode) => { setMode(m); if (m !== "list") save(m, []); };
  return (
    <>
      <select data-testid={`dmodel-mode-${r.id}`} aria-label={t("dmodel.for", { name })} className={`${inputCls} w-full`} value={mode} onChange={(e) => change(e.target.value as AccessMode)}>
        <option value="all">{r.inheritedFrom ? t("dmodel.inherited", { name: r.inheritedFrom }) : t("dmodel.all")}</option>
        <option value="local">{t("dmodel.local")}</option>
        <option value="list">{t("dmodel.choose")}</option>
      </select>
      {mode === "list" && (
        <fieldset data-testid={`dmodel-list-${r.id}`} className="mt-2 space-y-1">
          <legend className="sr-only">{t("dmodel.for", { name })}</legend>
          {offered.length === 0 && <p className="text-[11.5px] text-mute">{t("dmodel.noModels")}</p>}
          {offered.map((id) => (
            <label key={id} className="flex items-start gap-2 text-[12.5px] text-ink">
              <input type="checkbox" className="mt-0.5" checked={picked.includes(id)} onChange={(e) => setPicked(e.target.checked ? [...picked, id] : picked.filter((x) => x !== id))} />
              <span className="min-w-0 break-words">{label(id)}{view.models.find((m) => m.id === id)?.local && <span className="text-mute"> · {t("dmodel.localTag")}</span>}</span>
            </label>
          ))}
          <Btn kind="primary" data-testid={`dmodel-save-${r.id}`} disabled={picked.length === 0 || !isRuleDirty({ mode, models: picked }, saved)} onClick={() => save("list", picked)}>{t("adm.spend.save")}</Btn>
        </fieldset>
      )}
      {mode === saved.mode && hint}
    </>
  );
}

function SizeCell({ d, view, edit, run }: { d: DeptCap; view: RoutingView; edit: boolean; run: (f: () => Promise<RoutingView>) => void }) {
  const { t } = useT();
  const from = view.departments.find((x) => x.office_id === d.from)?.name ?? "";
  return (
    <>
      {edit ? (
        <select data-testid={`mrt-cap-select-${d.office_id}`} aria-label={t("mrt.cap.for", { dept: d.name })} className={`${inputCls} w-full`} value={d.own}
          onChange={(e) => { const v = e.target.value as "" | Tier; run(() => modelRoutingApi.setDeptCap(d.office_id, v)); }}>
          {capChoices().map((c) => <option key={c || "none"} value={c}>{c ? t("mrt.cap.upTo", { tier: t(`mrt.tier.${c}`) }) : t("mrt.cap.noOwn")}</option>)}
        </select>
      ) : d.own ? t("mrt.cap.upTo", { tier: t(`mrt.tier.${d.own}`) }) : t("mrt.cap.noOwn")}
      {capState(d) === "inherited" && <p className="mt-1 text-[11.5px] text-mute">{t("mrt.cap.inherited", { tier: t(`mrt.tier.${d.effective}`), dept: from })}</p>}
    </>
  );
}

/** One card per department: the models its accounts may use, the largest size, and what each account may spend per month. */
export function DeptModelsList({ view, quota, busy, run, onQuota, onError }: {
  view: RoutingView; quota: QuotaPeople | null; busy: boolean; run: (f: () => Promise<RoutingView>) => void; onQuota: () => void; onError: (e: unknown) => void;
}) {
  const { t } = useT();
  const edit = view.can_edit && !busy;
  return (
    <ul data-testid="dept-models" className="space-y-2">
      {deptRows(view).map((r) => {
        const q = quota?.departments.find((d) => d.office_id === r.id);
        const cap = view.departments.find((d) => d.office_id === r.id);
        return (
          <li key={r.id} data-testid={`dmodel-row-${r.id}`} className="rounded-[10px] border border-line p-3" style={{ marginLeft: Math.min(r.depth, 4) * 16 }}>
            <h3 className="text-[13px] font-semibold text-ink">{r.general ? t("dmodel.general") : r.name}</h3>
            <div className="mt-2 grid items-start gap-3 sm:grid-cols-2">
              <div className="min-w-0 text-[12.5px]"><p className={capCls}>{t("dmodel.col.models")}</p>
                <ModelsCell key={JSON.stringify([r.own, r.available])} r={r} view={view} edit={edit} run={run} /></div>
              {q && quota && <div className="min-w-0 text-[12.5px]"><p className={capCls}>{t("dmodel.col.limit")}</p>
                {quota.can_edit_config && <DeptLimitInput key={`${q.own_usd}`} d={q} onDone={onQuota} onError={onError} />}
                <div className={quota.can_edit_config ? "mt-1" : ""}><DeptLimitNow d={q} all={quota.departments} /></div></div>}
              {cap && <div className="min-w-0 text-[12.5px]"><p className={capCls}>{t("dmodel.col.size")}</p><SizeCell d={cap} view={view} edit={edit} run={run} /></div>}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
