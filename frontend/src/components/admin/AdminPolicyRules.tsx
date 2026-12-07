"use client";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { useCan } from "@/lib/session";
import { policyRules } from "@/lib/policyRulesApi";
import { isDirty, nextTier, preview, toDraft, validate, type RulesDraft, type RulesView } from "@/lib/policyRulesLogic";
import { Btn } from "../ui";
import { inputCls, Notice, Panel, useErrText, useLoad } from "./AdminParts";

function Rule({ title, what, example, children }: { title: string; what: string; example: string; children: ReactNode }) {
  return (
    <div className="rounded-[10px] border border-line p-4">
      <h3 className="text-[13px] font-semibold text-ink">{title}</h3>
      <p className="mt-1 text-[12.5px] leading-relaxed text-ink2">{what}</p>
      {example && <p className="mt-1 text-[12px] leading-relaxed text-mute">{example}</p>}
      <div className="mt-3 space-y-3">{children}</div>
    </div>
  );
}

function Check({ checked, onChange, disabled, label, id }: { checked: boolean; onChange: (v: boolean) => void; disabled: boolean; label: string; id: string }) {
  return (
    <label className="flex min-h-10 items-center gap-2 text-[12.5px] text-ink sm:min-h-0">
      <input data-testid={id} type="checkbox" className="h-4 w-4 accent-accent" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      {label}
    </label>
  );
}

/** The company's approval rules: the owner edits them (the server decides who can), everyone else reads. */
export function AdminPolicyRules() {
  const { t, locale } = useT();
  const errText = useErrText();
  const canEdit = useCan("policy:manage");
  const { data, err, reload } = useLoad(() => policyRules.get());
  const [base, setBase] = useState<RulesView | null>(null);
  const [draft, setDraft] = useState<RulesDraft | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  useEffect(() => { if (data) { setBase(data); setDraft(toDraft(data)); } }, [data]);

  const issues = useMemo(() => (draft && base ? validate(draft, base) : []), [draft, base]);
  const lines = useMemo(() => (draft ? preview(draft, base ?? undefined, locale) : []), [draft, base, locale]);
  const dirty = !!(draft && base && isDirty(draft, toDraft(base)));
  if (!draft || !base) return err ? <Notice kind="err">{err}</Notice> : <p className="text-[12.5px] text-mute">{t("adm.rules.loading")}</p>;

  const set = (p: Partial<RulesDraft>) => { setDraft({ ...draft, ...p }); setMsg(null); setConfirming(false); };
  const bad = (f: string) => issues.some((i) => i.field === f);
  const off = !canEdit || busy;
  const setTier = (i: number, p: Partial<RulesDraft["tiers"][number]>) => set({ tiers: draft.tiers.map((x, j) => (j === i ? { ...x, ...p } : x)) });
  const extras = base.governance;
  const kept = (extras.dual_approval?.actions?.length ?? 0) > 0;
  const extraN = (extras.deny_actions?.length ?? 0) + (extras.limits?.length ?? 0) + (extras.action_roles?.length ?? 0) + (extras.approval_categories?.length ?? 0)
    + (extras.amount_tiers ?? []).filter((x) => x.action).length + base.always_approve.length;

  const save = async () => {
    setBusy(true); setMsg(null);
    try {
      const v = await policyRules.save(draft, base);
      setBase(v); setDraft(toDraft(v)); setConfirming(false);
      setMsg({ kind: "ok", text: t("adm.rules.saved") });
    } catch (e) {
      setConfirming(false); setMsg({ kind: "err", text: errText(e) }); reload();
    } finally { setBusy(false); }
  };

  return (
    <Panel title={t("adm.rules.title")} body={t("adm.rules.body")} testid="adm-rules">
      {!canEdit && <Notice kind="warn">{t("adm.rules.ownerOnly")}</Notice>}
      {err && <Notice kind="err">{err}</Notice>}

      <Rule title={t("adm.rules.th.title")} what={t("adm.rules.th.what")} example={t("adm.rules.th.example")}>
        <div className="flex items-center gap-2">
          <input data-testid="rules-threshold" aria-label={t("adm.rules.th.title")} inputMode="decimal" className={`${inputCls} w-36 ${bad("threshold") ? "border-err" : ""}`} placeholder={t("adm.rules.th.ph")}
            value={draft.threshold} disabled={off} onChange={(e) => set({ threshold: e.target.value })} />
          <span className="text-[12.5px] text-mute">{t("adm.rules.th.unit")}</span>
        </div>
      </Rule>

      <Rule title={t("adm.rules.tiers.title")} what={t("adm.rules.tiers.what")} example={t("adm.rules.tiers.example")}>
        {draft.tiers.length === 0 && <p className="text-[12.5px] text-mute">{t("adm.rules.tiers.none")}</p>}
        {draft.tiers.map((tier, i) => (
          <div key={i} className="flex flex-wrap items-end gap-2" data-testid={`rules-tier-${i}`}>
            <label className="min-w-0 text-[11.5px] font-medium text-mute">
              <span className="mb-1 block">{t("adm.rules.tier.amount")}</span>
              <input data-testid={`rules-tier-amount-${i}`} inputMode="decimal" className={`${inputCls} w-32 ${bad(`tier${i}`) ? "border-err" : ""}`} value={tier.amount} disabled={off} onChange={(e) => setTier(i, { amount: e.target.value })} />
            </label>
            <label className="min-w-0 text-[11.5px] font-medium text-mute">
              <span className="mb-1 block">{t("adm.rules.tier.role")}</span>
              <select data-testid={`rules-tier-role-${i}`} className={`${inputCls} w-44`} value={tier.role} disabled={off} onChange={(e) => setTier(i, { role: e.target.value })}>
                <option value="admin">{t("adm.rules.tier.admin")}</option>
                <option value="owner">{t("adm.rules.tier.owner")}</option>
              </select>
            </label>
            <Btn disabled={off} onClick={() => set({ tiers: draft.tiers.filter((_, j) => j !== i) })}>{t("adm.rules.tier.remove", { n: i + 1 })}</Btn>
          </div>
        ))}
        <div><Btn data-testid="rules-tier-add" disabled={off} onClick={() => set({ tiers: [...draft.tiers, nextTier(draft)] })}>{t("adm.rules.tier.add")}</Btn></div>
      </Rule>

      <Rule title={t("adm.rules.dual.title")} what={t("adm.rules.dual.what")} example={t("adm.rules.dual.example")}>
        <Check id="rules-dual" checked={draft.dualOn} disabled={off} onChange={(v) => set({ dualOn: v })} label={t("adm.rules.dual.on")} />
        {draft.dualOn && (
          <div className="space-y-3 pl-6">
            <label className="block text-[11.5px] font-medium text-mute">
              <span className="mb-1 block">{t("adm.rules.dual.amount")}</span>
              <input data-testid="rules-dual-amount" inputMode="decimal" className={`${inputCls} w-36 ${bad("dual") ? "border-err" : ""}`} value={draft.dualAmount} disabled={off} onChange={(e) => set({ dualAmount: e.target.value })} />
            </label>
            <Check id="rules-dual-risk" checked={draft.dualHighRisk} disabled={off} onChange={(v) => set({ dualHighRisk: v })} label={t("adm.rules.dual.risk")} />
            {kept && <p className="text-[12px] text-mute">{t("adm.rules.dual.keep")}</p>}
          </div>
        )}
      </Rule>

      <Rule title={t("adm.rules.recip.title")} what={t("adm.rules.recip.what")} example={t("adm.rules.recip.example")}>
        <Check id="rules-recip" checked={draft.newRecipient} disabled={off} onChange={(v) => set({ newRecipient: v })} label={t("adm.rules.recip.on")} />
      </Rule>

      <Rule title={t("adm.rules.self.title")} what={t("adm.rules.self.what")} example="">
        <Check id="rules-self" checked={draft.noSelfApproval} disabled={off} onChange={(v) => set({ noSelfApproval: v })} label={t("adm.rules.self.on")} />
      </Rule>

      {extraN > 0 && <p className="text-[12px] text-mute">{t("adm.rules.extras", { n: extraN })}</p>}

      <div className="rounded-[10px] border border-accent/30 bg-accent/5 p-4" data-testid="rules-preview">
        <h3 className="text-[13px] font-semibold text-ink">{t("adm.rules.pv.title")}</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-ink2">
          {lines.map((l, i) => <li key={i}>{t(l.key, l.vars)}</li>)}
        </ul>
      </div>

      {issues.length > 0 && (
        <div role="alert" className="rounded-md border border-err/30 bg-err/5 px-3 py-2 text-xs text-err" data-testid="rules-issues">
          <p className="font-medium">{t("adm.rules.fixFirst")}</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">{issues.map((i, k) => <li key={k}>{t(i.key, i.vars)}</li>)}</ul>
        </div>
      )}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}

      {canEdit && !confirming && (
        <div className="flex flex-wrap gap-2">
          <Btn data-testid="rules-save" kind="primary" disabled={!dirty || issues.length > 0 || busy} onClick={() => setConfirming(true)}>{t("adm.rules.save")}</Btn>
          <Btn disabled={!dirty || busy} onClick={() => { setDraft(toDraft(base)); setMsg(null); }}>{t("adm.rules.reset")}</Btn>
        </div>
      )}
      {canEdit && confirming && (
        <div role="alertdialog" aria-label={t("adm.rules.confirm.title")} className="rounded-[10px] border border-accent bg-panel p-4" data-testid="rules-confirm">
          <p className="text-[13px] font-semibold text-ink">{t("adm.rules.confirm.title")}</p>
          <p className="mt-1 text-[12.5px] text-mute">{t("adm.rules.confirm.body")}</p>
          <div className="mt-3 flex flex-wrap gap-2">
            <Btn data-testid="rules-confirm-yes" kind="primary" disabled={busy} onClick={save}>{t("adm.rules.confirm.yes")}</Btn>
            <Btn disabled={busy} onClick={() => setConfirming(false)}>{t("adm.rules.confirm.no")}</Btn>
          </div>
        </div>
      )}
    </Panel>
  );
}
