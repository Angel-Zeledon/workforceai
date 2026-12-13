"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import { policyExplain, type ExplainResult } from "@/lib/policyRulesApi";
import { CAP_CLASSES, FUNCTIONS, PERSON_KINDS, ROLES, describeAccess, newAccessDraft, type AccessDraft, type CapClass } from "@/lib/policyRulesLogic";
import { Btn } from "../ui";
import { inputCls, Notice, useErrText, useLoad } from "./AdminParts";

function Pills({ all, value, onChange, label, off, tid }: { all: readonly string[]; value: string[]; onChange: (v: string[]) => void; label: (k: string) => string; off: boolean; tid: string }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {all.map((k) => {
        const on = value.includes(k);
        return (
          <button key={k} type="button" data-testid={`${tid}-${k}`} aria-pressed={on} disabled={off}
            onClick={() => onChange(on ? value.filter((x) => x !== k) : [...value, k])}
            className={`min-h-10 rounded-md border px-2.5 py-1 text-[12px] sm:min-h-0 ${on ? "border-accent bg-accent/10 text-accent" : "border-line text-ink2 hover:bg-panel2"} disabled:opacity-50`}>
            {label(k)}
          </button>
        );
      })}
    </div>
  );
}

/** Access rules (RBAC + ABAC) of Reglas de aprobación: who asks, from which department (and its subdepartments), about which
 * system, kind of action, data or amount, and what happens (deny or ask for approval). Deny always wins; the order does not matter. */
export function AdminAccessRules({ rules, onChange, off, bad }: { rules: AccessDraft[]; onChange: (r: AccessDraft[]) => void; off: boolean; bad: (f: string) => boolean }) {
  const { t } = useT();
  const offices = useLoad(() => officesApi.list()).data?.offices ?? [];
  const deptName = (id: string) => offices.find((o) => o.id === id)?.path ?? offices.find((o) => o.id === id)?.name ?? id;
  const setRule = (i: number, p: Partial<AccessDraft>) => onChange(rules.map((r, j) => (j === i ? { ...r, ...p } : r)));
  return (
    <div className="space-y-3" data-testid="access-rules">
      {rules.length === 0 && <p className="text-[12.5px] text-mute">{t("acc.none")}</p>}
      {rules.map((r, i) => {
        const s = describeAccess(r, { dept: deptName });
        return (
          <div key={i} className={`space-y-3 rounded-md border p-3 ${bad(`access${i}`) ? "border-err" : "border-line"}`} data-testid={`access-rule-${i}`}>
            <p className="text-[12.5px] font-medium text-ink">{t(s.key, s.vars)}</p>
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.name")}</span>
                <input data-testid={`access-id-${i}`} className={`${inputCls} w-44`} value={r.id} disabled={off} onChange={(e) => setRule(i, { id: e.target.value.trim() })} />
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.effect")}</span>
                <select data-testid={`access-effect-${i}`} className={`${inputCls} w-64`} value={r.effect} disabled={off} onChange={(e) => setRule(i, { effect: e.target.value as AccessDraft["effect"] })}>
                  <option value="require_approval">{t("acc.effect.ask")}</option>
                  <option value="deny">{t("acc.effect.deny")}</option>
                </select>
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.tool")}</span>
                <input data-testid={`access-tool-${i}`} className={`${inputCls} w-36`} placeholder="*" value={r.tool} disabled={off} onChange={(e) => setRule(i, { tool: e.target.value })} />
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.action")}</span>
                <input data-testid={`access-action-${i}`} className={`${inputCls} w-36`} placeholder="*" value={r.action} disabled={off} onChange={(e) => setRule(i, { action: e.target.value })} />
              </label>
            </div>
            <div>
              <p className="mb-1 text-[11.5px] font-medium text-mute">{t("acc.f.kinds")}</p>
              <Pills all={PERSON_KINDS} value={r.kinds} onChange={(kinds) => setRule(i, { kinds })} label={(k) => t(`acc.kind.${k}`)} off={off} tid={`access-kind-${i}`} />
            </div>
            <div>
              <p className="mb-1 text-[11.5px] font-medium text-mute">{t("acc.f.roles")}</p>
              <Pills all={ROLES} value={r.roles} onChange={(roles) => setRule(i, { roles })} label={(k) => t(`acc.role.${k}`)} off={off} tid={`access-role-${i}`} />
            </div>
            <div>
              <p className="mb-1 text-[11.5px] font-medium text-mute">{t("acc.f.functions")}</p>
              <Pills all={FUNCTIONS} value={r.functions} onChange={(functions) => setRule(i, { functions })} label={(k) => t(`acc.fn.${k}`)} off={off} tid={`access-fn-${i}`} />
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.dept")}</span>
                <select data-testid={`access-dept-${i}`} className={`${inputCls} w-64 max-w-full`} value={r.dept} disabled={off} onChange={(e) => setRule(i, { dept: e.target.value })}>
                  <option value="">{t("acc.dept.any")}</option>
                  {offices.map((o) => <option key={o.id} value={o.id}>{o.path ?? o.name}</option>)}
                </select>
              </label>
              <label className="flex min-h-10 items-center gap-2 text-[12.5px] text-ink sm:min-h-0">
                <input data-testid={`access-branch-${i}`} type="checkbox" className="h-4 w-4 accent-accent" checked={r.branch} disabled={off || !r.dept} onChange={(e) => setRule(i, { branch: e.target.checked })} />
                {t("acc.f.branch")}
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.deptOf")}</span>
                <select data-testid={`access-deptof-${i}`} className={`${inputCls} w-48`} value={r.deptOf} disabled={off || !r.dept} onChange={(e) => setRule(i, { deptOf: e.target.value as AccessDraft["deptOf"] })}>
                  <option value="requester">{t("acc.deptOf.requester")}</option>
                  <option value="agent">{t("acc.deptOf.agent")}</option>
                </select>
              </label>
            </div>
            <div>
              <p className="mb-1 text-[11.5px] font-medium text-mute">{t("acc.f.classes")}</p>
              <Pills all={CAP_CLASSES} value={r.classes} onChange={(c) => setRule(i, { classes: c as CapClass[] })} label={(k) => t(`acc.class.${k}`)} off={off} tid={`access-class-${i}`} />
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.labels")}</span>
                <input data-testid={`access-labels-${i}`} className={`${inputCls} w-56`} placeholder={t("acc.f.labels.ph")} value={r.labels} disabled={off} onChange={(e) => setRule(i, { labels: e.target.value })} />
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.amount")}</span>
                <input data-testid={`access-amount-${i}`} inputMode="decimal" className={`${inputCls} w-32`} value={r.amountAbove} disabled={off} onChange={(e) => setRule(i, { amountAbove: e.target.value })} />
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("acc.f.external")}</span>
                <input data-testid={`access-external-${i}`} className={`${inputCls} w-56`} placeholder="acme.com" value={r.externalOf} disabled={off} onChange={(e) => setRule(i, { externalOf: e.target.value })} />
              </label>
            </div>
            <div className="flex items-center justify-between gap-2">
              <label className="flex min-h-10 items-center gap-2 text-[12.5px] text-ink sm:min-h-0">
                <input data-testid={`access-disabled-${i}`} type="checkbox" className="h-4 w-4 accent-accent" checked={r.disabled} disabled={off} onChange={(e) => setRule(i, { disabled: e.target.checked })} />
                {t("acc.f.disabled")}
              </label>
              <Btn kind="danger" disabled={off} onClick={() => onChange(rules.filter((_, j) => j !== i))} data-testid={`access-remove-${i}`}>{t("acc.remove")}</Btn>
            </div>
          </div>
        );
      })}
      <Btn disabled={off} onClick={() => onChange([...rules, newAccessDraft(rules)])} data-testid="access-add">{t("acc.add")}</Btn>
    </div>
  );
}

/** «¿Por qué se permitió o se negó?»: runs the real decision for a person, an agent and an action, rule by rule. */
export function AdminPolicyExplain() {
  const { t } = useT();
  const errText = useErrText();
  const [f, setF] = useState({ user: "", agent: "", tool: "", action: "", read: false });
  const [res, setRes] = useState<ExplainResult | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const ok = f.agent.trim() && f.tool.trim() && f.action.trim();
  const run = async () => {
    setBusy(true); setErr(null);
    try { setRes(await policyExplain.run({ user_id: f.user.trim(), agent_id: f.agent.trim(), tool: f.tool.trim(), action: f.action.trim(), read: f.read })); }
    catch (e) { setRes(null); setErr(errText(e)); } finally { setBusy(false); }
  };
  const eff = res ? (res.verdict.Effect ?? res.verdict.effect ?? "allow") : "";
  return (
    <div className="space-y-3" data-testid="policy-explain">
      <div className="flex flex-wrap items-end gap-2">
        {([["user", "acc.x.user"], ["agent", "acc.x.agent"], ["tool", "acc.f.tool"], ["action", "acc.f.action"]] as const).map(([k, lab]) => (
          <label key={k} className="min-w-0 text-[11.5px] font-medium text-mute">
            <span className="mb-1 block">{t(lab)}</span>
            <input data-testid={`explain-${k}`} className={`${inputCls} w-40`} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} />
          </label>
        ))}
        <label className="flex min-h-10 items-center gap-2 text-[12.5px] text-ink sm:min-h-0">
          <input data-testid="explain-read" type="checkbox" className="h-4 w-4 accent-accent" checked={f.read} onChange={(e) => setF({ ...f, read: e.target.checked })} />
          {t("acc.x.read")}
        </label>
        <Btn kind="primary" disabled={!ok || busy} onClick={run} data-testid="explain-run">{t("acc.x.run")}</Btn>
      </div>
      {err && <Notice kind="err">{err}</Notice>}
      {res && (
        <div className="space-y-2 rounded-md border border-line p-3" data-testid="explain-result">
          <p className="text-[13px] font-semibold text-ink">{t(`acc.x.verdict.${eff}`)}</p>
          {(res.access.evals ?? []).length === 0
            ? <p className="text-[12px] text-mute">{t("acc.x.noRules")}</p>
            : (res.access.evals ?? []).map((e) => (
              <p key={e.id} className="text-[12px] text-ink2" data-testid={`explain-eval-${e.id}`}>
                <span className={e.matched ? "font-semibold text-ink" : "text-mute"}>{e.id}</span>{" · "}
                {e.matched ? t("acc.x.matched") : t("acc.x.notMatched")}{e.description ? ` — ${e.description}` : ""}
              </p>
            ))}
        </div>
      )}
    </div>
  );
}
