"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { budgetCapsApi } from "@/lib/budgetCapsApi";
import { alertsOf, alertsText, canEditAlerts, DEFAULT_ALERTS, MAX_ALERTS, parseAlerts, allowedModes, CAP_MODES, DEFAULT_CAPS, MONTH_KEYS, modeHintKey, modeLabelKey, modeOf, parseExtra, periodSentence, validPeriod, type CapMode, type CapScope, type CapsInfo, type PeriodKind } from "@/lib/budgetCapsLogic";
import { Btn } from "../ui";
import { inputCls, Notice, useErrText } from "./AdminParts";

/** Loads the mode and period of the caps (a screen that cannot read them just keeps the defaults). */
export function useCaps(): { caps: CapsInfo; reload: () => void } {
  const [caps, setCaps] = useState<CapsInfo>(DEFAULT_CAPS);
  const reload = useCallback(() => { budgetCapsApi.get().then(setCaps).catch(() => setCaps(DEFAULT_CAPS)); }, []);
  useEffect(() => { reload(); }, [reload]);
  return { caps, reload };
}

/** The sentence that names the period the budgets count over ("Presupuestos por mes" / "por año fiscal desde abril"). */
export function PeriodNote({ caps }: { caps: CapsInfo }) {
  const { t } = useT();
  const s = periodSentence(caps.period);
  return <span data-testid="capmode-period-note">{t(s.key, s.month ? { month: t(`capmode.month.${s.month}`) } : undefined)}</span>;
}

/** The percentages of a cap at which its budget owners are told (50, 80, 100...), once each per period. Empty = the default notice. */
export function CapAlerts({ caps, scope, id, officeId, onChanged, onError }: {
  caps: CapsInfo; scope: CapScope; id: string; officeId: string; onChanged?: () => void; onError?: (e: unknown) => void;
}) {
  const { t } = useT();
  const cur = alertsOf(caps, scope, id);
  const [raw, setRaw] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const editable = canEditAlerts(caps, officeId);
  const text = alertsText(cur.length ? cur : null);
  if (!editable) {
    const shown = cur.length ? cur : (caps.default_alerts ?? DEFAULT_ALERTS);
    return <span data-testid="capalerts-read" className="mt-1 block text-[11px] text-mute">{t("capalerts.read", { list: shown.map((p) => `${p} %`).join(", ") })}</span>;
  }
  const value = raw ?? text;
  const parsed = parseAlerts(value);
  const save = async () => {
    if (parsed === null) return;
    setBusy(true);
    try { await budgetCapsApi.setAlerts(scope, id, parsed); setRaw(null); onChanged?.(); } catch (e) { onError?.(e); }
    setBusy(false);
  };
  return (
    <div className="mt-2 text-[12px] text-ink2" data-testid="capalerts">
      <label className="block">
        <span className="block text-[11px] font-medium text-mute">{t("capalerts.label")}</span>
        <input data-testid="capalerts-input" aria-invalid={parsed === null} disabled={busy} className={`${inputCls} mt-1 w-40 ${parsed === null ? "border-err" : ""}`}
          placeholder={(caps.default_alerts ?? DEFAULT_ALERTS).join(", ")} value={value} onChange={(e) => setRaw(e.target.value)} />
      </label>
      <span className="mt-1 block text-[11px] text-mute">{parsed === null ? t("capalerts.err", { max: MAX_ALERTS }) : t("capalerts.hint")}</span>
      {raw !== null && raw !== text && <Btn data-testid="capalerts-save" kind="primary" disabled={busy || parsed === null} onClick={() => void save()} className="mt-1">{t("capalerts.save")}</Btn>}
    </div>
  );
}

/** What a cap does when it is reached. Read only for whoever may not change it; a leader sees only the same or stricter modes. */
export function CapModeSelect({ caps, scope, id, officeId, onChanged, onError }: {
  caps: CapsInfo; scope: CapScope; id: string; officeId: string; onChanged?: () => void; onError?: (e: unknown) => void;
}) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const mode = modeOf(caps, scope, id);
  const options = allowedModes(caps, scope, id, officeId);
  const alerts = <CapAlerts caps={caps} scope={scope} id={id} officeId={officeId} onChanged={onChanged} onError={onError} />;
  if (options.length === 0) return <div><span data-testid="capmode-read" className="text-[12px] text-ink2" title={t(modeHintKey(mode))}>{t(modeLabelKey(mode))}</span>{alerts}</div>;
  const change = async (m: CapMode) => {
    setBusy(true);
    try { await budgetCapsApi.setMode(scope, id, m); onChanged?.(); } catch (e) { onError?.(e); }
    setBusy(false);
  };
  return (
    <div>
    <label className="block text-[12px] text-ink2">
      <span className="sr-only">{t("capmode.fieldLabel")}</span>
      <select data-testid="capmode-select" disabled={busy} className={inputCls} value={mode} onChange={(e) => void change(e.target.value as CapMode)}>
        {CAP_MODES.filter((m) => options.includes(m)).map((m) => <option key={m} value={m}>{t(modeLabelKey(m))}</option>)}
      </select>
      <span className="mt-1 block text-[11px] text-mute">{t(modeHintKey(mode))}</span>
      </label>
      {alerts}
    </div>
  );
}

/** Direction: the budget period of the company (month, or fiscal year with the month it starts). */
export function PeriodSettings({ caps, onSaved }: { caps: CapsInfo; onSaved: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const [kind, setKind] = useState<PeriodKind>(caps.period.kind);
  const [month, setMonth] = useState<number>(caps.period.start_month || 1);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  useEffect(() => { setKind(caps.period.kind); setMonth(caps.period.start_month || 1); }, [caps.period.kind, caps.period.start_month]);
  if (!caps.can_edit_period) return null;
  const dirty = kind !== caps.period.kind || (kind === "fiscal_year" && month !== caps.period.start_month);
  const save = async () => {
    if (!validPeriod(kind, month)) return;
    try { await budgetCapsApi.setPeriod(kind, kind === "fiscal_year" ? month : 1); setMsg({ kind: "ok", text: t("adm.saved") }); onSaved(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  return (
    <div data-testid="capmode-period" className="mb-3 rounded-lg border border-line bg-panel2/40 p-3">
      <h3 className="text-[13px] font-semibold text-ink">{t("capmode.period.title")}</h3>
      <p className="mt-0.5 text-[12px] text-mute">{t("capmode.period.body")}</p>
      <div className="mt-2 flex flex-wrap items-end gap-3">
        <label className="text-[12px] text-ink2">{t("capmode.period.kind")}
          <select aria-label={t("capmode.period.kind")} className={`${inputCls} mt-1 block`} value={kind} onChange={(e) => setKind(e.target.value as PeriodKind)}>
            <option value="monthly">{t("capmode.period.opt.monthly")}</option>
            <option value="fiscal_year">{t("capmode.period.opt.fiscal")}</option>
          </select></label>
        {kind === "fiscal_year" && (
          <label className="text-[12px] text-ink2">{t("capmode.period.startsIn")}
            <select aria-label={t("capmode.period.startsIn")} className={`${inputCls} mt-1 block`} value={month} onChange={(e) => setMonth(Number(e.target.value))}>
              {MONTH_KEYS.map((m, i) => <option key={m} value={i + 1}>{t(`capmode.month.${m}`)}</option>)}
            </select></label>
        )}
        <Btn kind="primary" disabled={!dirty} onClick={() => void save()}>{t("adm.spend.save")}</Btn>
      </div>
      {msg && <div className="mt-2"><Notice kind={msg.kind}>{msg.text}</Notice></div>}
    </div>
  );
}

/** In "Te necesitan": the budget owner approves an extra amount for the period, or says no. */
export function OverageDecision({ id, suggested, currency, onAnswered, onError }: { id: string; suggested: number; currency?: string; onAnswered: () => void; onError: (e: unknown) => void }) {
  const { t } = useT();
  const [extra, setExtra] = useState(String(suggested > 0 ? suggested : 5));
  const [busy, setBusy] = useState(false);
  const v = parseExtra(extra);
  const run = async (f: () => Promise<void>) => { setBusy(true); try { await f(); onAnswered(); } catch (e) { onError(e); } setBusy(false); };
  return (
    <div data-testid={`overage-decision-${id}`} className="flex flex-wrap items-end gap-2">
      <label className="text-[12px] text-ink2">{currency ? t("corpplan.extra.label", { currency }) : t("capmode.extra.label")}
        <input className={`${inputCls} mt-1 block w-24`} type="number" min={1} step="1" value={extra} onChange={(e) => setExtra(e.target.value)} /></label>
      <Btn kind="primary" disabled={busy || v === null} data-testid={`overage-approve-${id}`} onClick={() => void run(() => budgetCapsApi.approve(id, v ?? 0))}>{t("capmode.extra.approve")}</Btn>
      <Btn kind="ghost" disabled={busy} data-testid={`overage-deny-${id}`} onClick={() => void run(() => budgetCapsApi.deny(id))}>{t("capmode.extra.deny")}</Btn>
      <span className="basis-full text-[11px] text-mute">{t("capmode.extra.note")}</span>
    </div>
  );
}
