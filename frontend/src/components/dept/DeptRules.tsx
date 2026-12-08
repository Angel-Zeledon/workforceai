"use client";
import { useEffect, useState } from "react";
import { fmtUsd, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { deptDefaultsApi, type DeptRulesView } from "@/lib/deptDefaultsApi";
import {
  allowedLevels, hasAgentImpact, impactSentence, loosens, parseRuleCap, ruleErrorKey, sameRules, type AgentImpact, type Rules,
} from "@/lib/overridesLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** «Reglas del departamento»: what its positions and agents inherit (starting level, monthly cap per agent and the switch
 *  «Nada sale sin aprobación»). The direction sets anything; the leader only tightens. Saving shows the impact first. */
export function DeptRules({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [view, setView] = useState<DeptRulesView | null>(null);
  const [hidden, setHidden] = useState(false);
  const [level, setLevel] = useState("");
  const [capRaw, setCapRaw] = useState("");
  const [leaves, setLeaves] = useState(false);
  const [impact, setImpact] = useState<AgentImpact | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = async () => {
    try {
      const v = await deptDefaultsApi.get(officeId);
      setView(v); setLevel(v.defaults.default_level); setCapRaw(v.defaults.spend_cap_usd > 0 ? String(v.defaults.spend_cap_usd) : ""); setLeaves(v.defaults.nothing_leaves);
    } catch { setHidden(true); } // an employee or somebody else's department does not get this section
  };
  useEffect(() => { void load(); }, [officeId]); // eslint-disable-line react-hooks/exhaustive-deps

  if (hidden || !view) return null;
  const cap = parseRuleCap(capRaw);
  const draft: Rules = { default_level: level, spend_cap_usd: Number.isNaN(cap) ? 0 : cap, nothing_leaves: leaves };
  const cur: Rules = view.defaults;
  const lowerOnly = view.lower_only;
  const companyAuto = view.company_level;
  const levels = allowedLevels(lowerOnly, cur.default_level, companyAuto ? ({ ask_all: "approve_each", important: "rules", alone: "autonomous", suggest: "suggest" } as Record<string, string>)[companyAuto] ?? "" : "");
  const invalid = Number.isNaN(cap);
  const blocked = lowerOnly && loosens(cur, draft, "");
  const dirty = !sameRules(cur, draft);

  const fail = (e: unknown) => {
    const key = ruleErrorKey((e as { code?: string } | null)?.code);
    setError(key ? t(key) : errorText(e));
  };
  const review = async () => {
    setBusy(true); setError(""); setMsg("");
    try {
      const r = await deptDefaultsApi.put(officeId, draft, true);
      if (hasAgentImpact(r.impact)) setImpact(r.impact); else await save();
    } catch (e) { fail(e); }
    setBusy(false);
  };
  const save = async () => {
    setBusy(true); setError("");
    try { await deptDefaultsApi.put(officeId, draft, false); setImpact(null); setMsg(t("deptdef.saved")); await load(); }
    catch (e) { fail(e); }
    setBusy(false);
  };

  return (
    <section className="rounded-xl border border-line bg-panel p-3 sm:p-4" data-testid="dept-rules" aria-label={t("deptdef.title")}>
      <h3 className="text-[14px] font-semibold">{t("deptdef.title")}</h3>
      <p className="mt-0.5 text-[12px] text-mute">{t(lowerOnly ? "deptdef.help.leader" : "deptdef.help")}</p>

      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <label className="flex flex-col gap-1 text-[12px] font-semibold">{t("deptdef.level.label")}
          <select data-testid="dept-rules-level" value={level} onChange={(e) => { setLevel(e.target.value); setImpact(null); }} className={inputCls}>
            {!lowerOnly || !cur.default_level ? <option value="">{t("deptdef.level.none")}</option> : null}
            {levels.map((l) => <option key={l} value={l}>{t(`deptdef.level.${l}`)}</option>)}
          </select>
          <span className="text-[12px] font-normal text-mute">{t("deptdef.level.help")}</span>
        </label>
        <label className="flex flex-col gap-1 text-[12px] font-semibold">{t("deptdef.cap.label")}
          <input data-testid="dept-rules-cap" inputMode="decimal" value={capRaw} onChange={(e) => { setCapRaw(e.target.value); setImpact(null); }} placeholder={t("deptdef.cap.placeholder")} className={inputCls} />
          <span className="text-[12px] font-normal text-mute">{cur.spend_cap_usd > 0 ? t("deptdef.cap.now", { cap: fmtUsd(cur.spend_cap_usd) }) : t("deptdef.cap.help")}</span>
        </label>
      </div>

      <label className="mt-3 flex items-start gap-2 text-[13px]">
        <input data-testid="dept-rules-strict" type="checkbox" checked={leaves} disabled={lowerOnly && cur.nothing_leaves} onChange={(e) => { setLeaves(e.target.checked); setImpact(null); }} className="mt-1 h-4 w-4" />
        <span><span className="font-semibold">{t("deptdef.strict.label")}</span><br /><span className="text-[12px] text-mute">{t("deptdef.strict.help")}</span></span>
      </label>

      {invalid && <p role="alert" className="mt-2 text-[12px] font-semibold text-red-600">{t("deptdef.cap.invalid")}</p>}
      {blocked && <p role="alert" data-testid="dept-rules-blocked" className="mt-2 text-[12px] font-semibold text-red-600">{t("override.err.limits_only_down")}</p>}
      {error && <p role="alert" data-testid="dept-rules-error" className="mt-2 text-[12px] font-semibold text-red-600">{error}</p>}

      {impact && (
        <div role="alert" data-testid="dept-rules-impact" className="mt-3 rounded-[10px] border border-warn/40 bg-warn/10 px-3 py-2.5 text-[12px] text-ink">
          <p className="font-medium">{t("deptdef.impact.title")}</p>
          <p className="mt-1" data-testid="dept-rules-impact-sentence">{impactSentence(impact, t)}</p>
          <ul className="mt-1.5 list-disc pl-4 text-ink2">
            {impact.changing.slice(0, 8).map((c, i) => <li key={`c${i}${c.agent_id}`}>{t("override.impact.line.changing", { name: c.name, setting: t(`override.setting.${c.setting === "autonomy_level" ? "level" : c.setting === "spend_cap" ? "spend" : c.setting === "nothing_leaves" ? "leaves" : "other"}`) })}</li>)}
            {impact.kept.slice(0, 8).map((k, i) => <li key={`k${i}${k.agent_id}`}>{t(k.reason === "position" ? "override.impact.line.position" : "override.impact.line.own", { name: k.name })}</li>)}
          </ul>
          <div className="mt-2.5 flex flex-wrap gap-2">
            <button type="button" data-testid="dept-rules-confirm" disabled={busy} onClick={() => void save()} className={btnPrimary}>{t("deptdef.impact.confirm")}</button>
            <button type="button" onClick={() => setImpact(null)} className={btnGhost}>{t("deptdef.impact.back")}</button>
          </div>
        </div>
      )}

      {!impact && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button type="button" data-testid="dept-rules-save" disabled={busy || !dirty || invalid || blocked} onClick={() => void review()} className={btnPrimary}>{t("deptdef.save")}</button>
          {msg && <p role="status" className="text-[12px] text-mute">{msg}</p>}
        </div>
      )}
    </section>
  );
}
