"use client";
import { useState } from "react";
import { fmtUsd, useT } from "@/lib/i18n";
import { skillTitle } from "@/lib/skillTitles";
import { agentConfigApi, type AgentConfig, type ConfigItem, type ConfigSetting, type OverrideSetting } from "@/lib/agentConfigApi";
import { resetLabelKey } from "@/lib/overridesLogic";
import { originOf, parseCapInput, spendCapAllowed, GROUP_SETTINGS, type SheetTab } from "@/lib/agentSheetLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";
import { CapModeSelect, useCaps } from "../admin/BudgetCapsParts";

/** «Heredado de la especialidad Abogado · Cambiar solo para este agente» / «Propio de este agente»: the origin of one setting.
 *  The change button takes the person to the section of the group that edits it (those sections are reused, not rewritten). */
export function OriginLine({ s, testid, onChange, onReset }: { s: { source: string; source_name?: string; inherited: boolean; editable_by_you: boolean; lower_only?: boolean; can_reset?: boolean; reset_to?: string }; testid: string; onChange?: () => void; onReset?: () => void }) {
  const { t } = useT();
  const o = originOf(s);
  const from = t(o.sourceKey, o.sourceParams);
  return (
    <p className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-[12px] text-mute" data-testid={`${testid}-origin`} data-origin={s.source} data-inherited={o.kind === "inherited" ? "1" : "0"}>
      <span>{o.kind === "own" ? t("agentcfg.origin.own") : t("agentcfg.origin.inherited", { from })}</span>
      {o.canChange && o.kind === "inherited" && <>
        <span aria-hidden>·</span>
        <button type="button" onClick={onChange} data-testid={`${testid}-change`} className="min-h-9 font-semibold text-accent hover:underline sm:min-h-0">{t("agentcfg.origin.change")}</button>
      </>}
      {s.can_reset && s.editable_by_you && onReset && <>
        <span aria-hidden>·</span>
        <button type="button" onClick={onReset} data-testid={`${testid}-reset`} className="min-h-9 font-semibold text-accent hover:underline sm:min-h-0">{t(resetLabelKey(s.reset_to))}</button>
      </>}
      {!o.canChange && <><span aria-hidden>·</span><span>{t("agentcfg.origin.readonly")}</span></>}
      {o.lowerOnly && <><span aria-hidden>·</span><span>{t("agentcfg.origin.lowerOnly")}</span></>}
    </p>
  );
}

function itemList(items: ConfigItem[], t: (k: string, p?: Record<string, string | number>) => string, locale: string, kind: "skills" | "folders" | "connections") {
  if (items.length === 0) return <p className="mt-1 text-[13px] text-mute">{t(`agentcfg.val.${kind}.none`)}</p>;
  return (
    <ul className="mt-1">
      {items.map((it) => {
        const o = originOf(it);
        const label = kind === "skills" ? skillTitle(it.name, locale) : it.name;
        const level = kind === "folders" && it.access ? t(`agentcfg.level.${it.access}`) : "";
        return (
          <li key={`${it.id ?? ""}${it.name}`} data-testid={`cfg-item-${kind}`} data-origin={it.source} className="flex flex-wrap items-baseline gap-x-2 border-b border-line/70 py-1.5">
            <span className="min-w-0 break-words text-[13px] font-semibold">{label}</span>
            {level && <span className="text-[12px] text-mute">{level}</span>}
            <span className="text-[12px] text-mute">{o.kind === "own" ? t("agentcfg.origin.own") : t("agentcfg.origin.inherited", { from: t(o.sourceKey, o.sourceParams) })}</span>
          </li>
        );
      })}
    </ul>
  );
}

/** The settings of one group with their value and where each one comes from. Reads GET /agents/{id}/config (already loaded). */
export function ConfigRows({ group, config, onChange, onReset }: { group: SheetTab; config: AgentConfig; onChange: (setting: string) => void; onReset?: (setting: OverrideSetting) => void }) {
  const { t, locale } = useT();
  const st = config.settings as unknown as Record<string, ConfigSetting | undefined>;
  const keys = GROUP_SETTINGS[group].filter((k) => st[k]);
  if (keys.length === 0) return null;

  const valueOf = (k: string, s: ConfigSetting) => {
    switch (k) {
      case "instructions": return (s.value as string).trim() ? <p className="mt-1 whitespace-pre-wrap break-words text-[13px]">{(s.value as string).slice(0, 240)}</p> : <p className="mt-1 text-[13px] text-mute">{t("agentcfg.val.instructions.none")}</p>;
      case "tone": return <p className="mt-1 text-[13px]">{t(`tone.${String(s.value || "neutral")}`)}</p>;
      case "creativity": return <p className="mt-1 text-[13px]">{t(`profile.creativity.${String(s.value || "medium")}`)}</p>;
      case "autonomy_level": { const l = s.value as { level: string }; return <p className="mt-1 text-[13px]">{l.level ? t(`perm.level.${l.level}`) : t("agentcfg.val.level.none")}</p>; }
      case "autonomy_ceiling": return <p className="mt-1 text-[13px]">{t(`agentcfg.ceiling.${String(s.value)}`)}</p>;
      case "permission_exceptions": { const n = (s.value as unknown[]).length; return <p className="mt-1 text-[13px]">{n === 0 ? t("agentcfg.val.exceptions.none") : t("agentcfg.val.exceptions", { n })}</p>; }
      case "spend_cap": {
        const c = s.value as { monthly_usd: number; spent_usd: number; department_limit_usd: number };
        return <p className="mt-1 text-[13px]">{c.monthly_usd > 0 ? t("agentcfg.val.spend", { cap: fmtUsd(c.monthly_usd), spent: fmtUsd(c.spent_usd) }) : t("agentcfg.val.spend.none")}{c.department_limit_usd > 0 && <span className="text-mute"> · {t("agentcfg.val.spend.dept", { limit: fmtUsd(c.department_limit_usd) })}</span>}</p>;
      }
      case "house_rules": { const r = s.value as { approval_amount_usd: number }; return <><p className="mt-1 text-[13px]">{r.approval_amount_usd > 0 ? t("agentcfg.val.rules.amount", { amount: fmtUsd(r.approval_amount_usd) }) : t("agentcfg.val.rules.plain")}</p><p className="mt-1 text-[12px] text-slate-500">{t("agentcfg.val.rules.pii")}</p></>; }
      case "skills": case "folders": case "connections": return itemList(s.value as ConfigItem[], t, locale, k);
      case "position": { const p = s.value as { name: string } | null; return <p className="mt-1 text-[13px]">{p ? p.name : t("agentcfg.val.position.none")}</p>; }
      case "offices": { const o = s.value as { base_office: { name: string }; offices: unknown[] }; return <p className="mt-1 text-[13px]">{o.base_office.name || t("offices.general")}{o.offices.length > 0 && ` + ${t("agentcfg.val.offices.more", { n: o.offices.length })}`}</p>; }
      case "responsible": { const r = s.value as { name: string }; return <p className="mt-1 text-[13px]">{r.name || t("agentcfg.val.responsible.none")}</p>; }
      default: return null;
    }
  };

  return (
    <section className="rounded-xl border border-line bg-panel" data-testid={`cfg-rows-${group}`} aria-label={t("agentcfg.rows.aria")}>
      <dl className="divide-y divide-line">
        {keys.map((k) => {
          const s = st[k] as ConfigSetting;
          return (
            <div key={k} className="px-3 py-2.5 sm:px-4" data-testid={`cfg-${k}`}>
              <dt className="text-[12px] font-semibold uppercase tracking-wide text-mute">{t(`agentcfg.field.${k}`)}</dt>
              <dd>
                {valueOf(k, s)}
                <OriginLine s={s} testid={`cfg-${k}`} onChange={() => onChange(k)} onReset={k === "tone" || k === "autonomy_level" ? () => onReset?.(k) : undefined} />
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

/** The ONE place of the sheet that edits the monthly spend cap of the agent. A department leader can only lower it. */
export function SpendCapEditor({ id, config, onSaved }: { id: string; config: AgentConfig; onSaved: () => void }) {
  const { t } = useT();
  const s = config.settings.spend_cap;
  const [raw, setRaw] = useState(() => (s && s.value.monthly_usd > 0 && !s.inherited ? String(s.value.monthly_usd) : ""));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const { caps, reload: reloadCaps } = useCaps();
  if (!s || !s.editable_by_you) return null;
  const next = parseCapInput(raw);
  const check = spendCapAllowed(s.value.monthly_usd, next, !!s.lower_only);
  const save = async () => {
    if (!check.ok) return;
    setBusy(true); setMsg("");
    try { await agentConfigApi.setSpendCap(id, next); onSaved(); setMsg(t("agentcfg.spend.saved")); }
    catch { setMsg(t("agentcfg.spend.error")); }
    finally { setBusy(false); }
  };
  return (
    <section id="agentcfg-edit-spend" className="rounded-xl border border-line bg-panel p-3 sm:p-4" data-testid="spend-cap-editor">
      <h3 className="text-[13px] font-semibold">{t("agentcfg.spend.title")}</h3>
      <p className="mt-0.5 text-[12px] text-mute">{t(s.lower_only ? "agentcfg.spend.help.lower" : "agentcfg.spend.help")}</p>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <label className="flex flex-col gap-1 text-[12px] font-semibold">{t("agentcfg.spend.label")}
          <input data-testid="spend-cap-input" inputMode="decimal" value={raw} onChange={(e) => setRaw(e.target.value)} placeholder={t("agentcfg.spend.placeholder")} className={`${inputCls} w-40`} />
        </label>
        <button type="button" data-testid="spend-cap-save" disabled={busy || !check.ok} onClick={() => void save()} className={btnPrimary}>{t("agentcfg.spend.save")}</button>
        {s.value.monthly_usd > 0 && !s.lower_only && <button type="button" disabled={busy} data-testid="spend-cap-clear" onClick={() => { setRaw(""); }} className={btnGhost}>{t("agentcfg.spend.clear")}</button>}
      </div>
      {!check.ok && raw.trim() !== "" && <p role="alert" className="mt-2 text-[12px] font-semibold text-red-600">{t(check.reason === "raise" ? "agentcfg.spend.err.raise" : "agentcfg.spend.err.invalid")}</p>}
      {!check.ok && raw.trim() === "" && check.reason === "raise" && <p role="alert" className="mt-2 text-[12px] font-semibold text-red-600">{t("agentcfg.spend.err.raise")}</p>}
      {msg && <p role="status" className="mt-2 text-[12px] text-mute">{msg}</p>}
      <div className="mt-3 max-w-xs"><p className="mb-1 text-[12px] font-semibold">{t("capmode.atCap")}</p>
        <CapModeSelect caps={caps} scope="agent" id={id} officeId="" onChanged={reloadCaps} /></div>
    </section>
  );
}
