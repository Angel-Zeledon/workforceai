"use client";
import type { ConceptId } from "@/lib/conceptRegistry";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { useCan } from "@/lib/session";
import { budgetOwnersApi, loadApproverChoices, policyRules, type BudgetOwnerRow } from "@/lib/policyRulesApi";
import { APPROVER_KINDS, COMMITMENTS, DEFAULT_DEADLINE_HOURS, DEFAULT_MIN_MARGIN, SOD_MODES, isDirty, nextTier, preview, toDraft, validate, type ApproverKind, type RulesDraft, type RulesView, type SoDMode } from "@/lib/policyRulesLogic";
import { Btn } from "../ui";
import { inputCls, Notice, Panel, useErrText, useLoad } from "./AdminParts";
import { AdminAccessRules, AdminPolicyExplain } from "./AdminAccessRules";

function Rule({ title, what, example, children, help }: { title: string; what: string; example: string; children: ReactNode; help?: ConceptId }) {
  return (
    <div className="rounded-[10px] border border-line p-4">
      <h3 className="text-[13px] font-semibold text-ink">{title}{help && <ConceptHelp id={help} className="ml-1.5" />}</h3>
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
  const choices = useLoad(() => loadApproverChoices()).data;
  const [base, setBase] = useState<RulesView | null>(null);
  const [draft, setDraft] = useState<RulesDraft | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  useEffect(() => { if (data) { setBase(data); setDraft(toDraft(data)); } }, [data]);

  const issues = useMemo(() => (draft && base ? validate(draft, base) : []), [draft, base]);
  const nameOf = (kind: ApproverKind, ref: string) =>
    (kind === "person" ? choices?.people.find((p) => p.id === ref)?.name : choices?.positions.find((p) => p.id === ref)?.name) ?? ref;
  const lines = useMemo(() => (draft ? preview(draft, base ?? undefined, locale, nameOf) : []), [draft, base, locale, choices]); // eslint-disable-line react-hooks/exhaustive-deps
  const who = (kind: string, ref: string) => (ref && (kind === "person" || kind === "position") ? t(`doa.who.${kind}`, { name: ref }) : t(`doa.who.${kind}`));
  const dirty = !!(draft && base && isDirty(draft, toDraft(base)));
  if (!draft || !base) return err ? <Notice kind="err">{err}</Notice> : <p className="text-[12.5px] text-mute">{t("adm.rules.loading")}</p>;

  const set = (p: Partial<RulesDraft>) => { setDraft({ ...draft, ...p }); setMsg(null); setConfirming(false); };
  const bad = (f: string) => issues.some((i) => i.field === f);
  const off = !canEdit || busy;
  const setTier = (i: number, p: Partial<RulesDraft["tiers"][number]>) => set({ tiers: draft.tiers.map((x, j) => (j === i ? { ...x, ...p } : x)) });
  const setDisc = (i: number, p: Partial<RulesDraft["discounts"][number]>) => set({ discounts: draft.discounts.map((x, j) => (j === i ? { ...x, ...p } : x)) });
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
    <Panel title={t("adm.rules.title")} help="authorityMatrix" body={t("adm.rules.body")} testid="adm-rules">
      {!canEdit && <Notice kind="warn">{t("adm.rules.ownerOnly")}</Notice>}
      {err && <Notice kind="err">{err}</Notice>}

      <Rule title={t("adm.rules.th.title")} what={t("adm.rules.th.what")} example={t("adm.rules.th.example")}>
        <div className="flex items-center gap-2">
          <input data-testid="rules-threshold" aria-label={t("adm.rules.th.title")} inputMode="decimal" className={`${inputCls} w-36 ${bad("threshold") ? "border-err" : ""}`} placeholder={t("adm.rules.th.ph")}
            value={draft.threshold} disabled={off} onChange={(e) => set({ threshold: e.target.value })} />
          <span className="text-[12.5px] text-mute">{t("adm.rules.th.unit")}</span>
        </div>
      </Rule>

      <Rule title={t("doa.tiers.title")} help="approvalChain" what={t("doa.tiers.what")} example={t("doa.tiers.example")}>
        <div className="flex flex-wrap items-end gap-2">
          <label className="min-w-0 text-[11.5px] font-medium text-mute">
            <span className="mb-1 block">{t("doa.currency.label")}</span>
            <input data-testid="rules-currency" maxLength={3} className={`${inputCls} w-24 uppercase ${bad("currency") ? "border-err" : ""}`} placeholder="USD" value={draft.currency} disabled={off} onChange={(e) => set({ currency: e.target.value })} />
          </label>
          <p className="max-w-md pb-1.5 text-[12px] text-mute">{t("doa.currency.help")}</p>
        </div>
        {draft.tiers.length === 0 && <p className="text-[12.5px] text-mute">{t("doa.tiers.none")}</p>}
        {draft.tiers.map((tier, i) => (
          <div key={i} className="space-y-2 rounded-md border border-line p-3" data-testid={`rules-tier-${i}`}>
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("adm.rules.tier.amount")}</span>
                <input data-testid={`rules-tier-amount-${i}`} inputMode="decimal" className={`${inputCls} w-32 ${bad(`tier${i}`) ? "border-err" : ""}`} value={tier.amount} disabled={off} onChange={(e) => setTier(i, { amount: e.target.value })} />
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("doa.tier.currency")}</span>
                <input data-testid={`rules-tier-currency-${i}`} maxLength={3} className={`${inputCls} w-20 uppercase`} placeholder={(draft.currency || "USD").toUpperCase()} value={tier.currency} disabled={off} onChange={(e) => setTier(i, { currency: e.target.value })} />
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("doa.tier.approver")}</span>
                <select data-testid={`rules-tier-approver-${i}`} className={`${inputCls} w-72 max-w-full`} value={tier.kind} disabled={off} onChange={(e) => setTier(i, { kind: e.target.value as ApproverKind | "", ref: "" })}>
                  <option value="">{t("doa.tier.choose")}</option>
                  {APPROVER_KINDS.map((k) => <option key={k} value={k}>{t(`doa.kind.${k}`)}</option>)}
                </select>
              </label>
              {tier.kind === "person" && (
                <label className="min-w-0 text-[11.5px] font-medium text-mute">
                  <span className="mb-1 block">{t("doa.tier.person")}</span>
                  <select data-testid={`rules-tier-person-${i}`} className={`${inputCls} w-52`} value={tier.ref} disabled={off} onChange={(e) => setTier(i, { ref: e.target.value })}>
                    <option value="">{t("doa.tier.choose")}</option>
                    {(choices?.people ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </label>
              )}
              {tier.kind === "position" && (
                <label className="min-w-0 text-[11.5px] font-medium text-mute">
                  <span className="mb-1 block">{t("doa.tier.position")}</span>
                  <select data-testid={`rules-tier-position-${i}`} className={`${inputCls} w-60`} value={tier.ref} disabled={off} onChange={(e) => setTier(i, { ref: e.target.value })}>
                    <option value="">{t("doa.tier.choose")}</option>
                    {(choices?.positions ?? []).map((p) => <option key={p.id} value={p.id}>{p.office} · {p.name}</option>)}
                  </select>
                </label>
              )}
            </div>
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("doa.tier.commitment")}</span>
                <select data-testid={`rules-tier-commitment-${i}`} className={`${inputCls} w-56`} value={tier.commitment} disabled={off} onChange={(e) => setTier(i, { commitment: e.target.value })}>
                  <option value="">{t("doa.commitment.any")}</option>
                  {COMMITMENTS.map((c) => <option key={c} value={c}>{t(`doa.commitment.${c}`)}</option>)}
                </select>
              </label>
              <label className="min-w-0 text-[11.5px] font-medium text-mute">
                <span className="mb-1 block">{t("doa.tier.hours")}</span>
                <input data-testid={`rules-tier-hours-${i}`} inputMode="numeric" className={`${inputCls} w-24`} placeholder={draft.hours || String(DEFAULT_DEADLINE_HOURS)} value={tier.hours} disabled={off} onChange={(e) => setTier(i, { hours: e.target.value })} />
              </label>
              <Btn disabled={off} onClick={() => set({ tiers: draft.tiers.filter((_, j) => j !== i) })}>{t("adm.rules.tier.remove", { n: i + 1 })}</Btn>
            </div>
          </div>
        ))}
        <div><Btn data-testid="rules-tier-add" disabled={off} onClick={() => set({ tiers: [...draft.tiers, nextTier(draft)] })}>{t("adm.rules.tier.add")}</Btn></div>
      </Rule>

      <Rule title={t("doa.deadline.title")} what={t("doa.deadline.what")} example={t("doa.deadline.example")}>
        <label className="block text-[11.5px] font-medium text-mute">
          <span className="mb-1 block">{t("doa.deadline.hours")}</span>
          <input data-testid="rules-hours" inputMode="numeric" className={`${inputCls} w-28 ${bad("hours") ? "border-err" : ""}`} placeholder={String(DEFAULT_DEADLINE_HOURS)} value={draft.hours} disabled={off} onChange={(e) => set({ hours: e.target.value })} />
        </label>
      </Rule>

      <Rule title={t("pricing.title")} what={t("pricing.what")} example={t("pricing.example")}>
        <Check id="rules-pricing-off" checked={draft.pricingOff} disabled={off} onChange={(v) => set({ pricingOff: v })} label={t("pricing.off")} />
        {!draft.pricingOff && (
          <>
            {draft.discounts.map((d, i) => (
              <div key={i} className="flex flex-wrap items-end gap-2 rounded-md border border-line p-3" data-testid={`rules-disc-${i}`}>
                <label className="min-w-0 text-[11.5px] font-medium text-mute">
                  <span className="mb-1 block">{t("pricing.tier.pct")}</span>
                  <input data-testid={`rules-disc-pct-${i}`} inputMode="decimal" className={`${inputCls} w-28 ${bad(`disc${i}`) ? "border-err" : ""}`} value={d.pct} disabled={off} onChange={(e) => setDisc(i, { pct: e.target.value })} />
                </label>
                <label className="min-w-0 text-[11.5px] font-medium text-mute">
                  <span className="mb-1 block">{t("doa.tier.approver")}</span>
                  <select data-testid={`rules-disc-approver-${i}`} className={`${inputCls} w-72 max-w-full`} value={d.kind} disabled={off} onChange={(e) => setDisc(i, { kind: e.target.value as ApproverKind | "", ref: "" })}>
                    <option value="">{t("doa.tier.choose")}</option>
                    {APPROVER_KINDS.map((k) => <option key={k} value={k}>{t(`doa.kind.${k}`)}</option>)}
                  </select>
                </label>
                {d.kind === "person" && (
                  <select aria-label={t("doa.tier.person")} data-testid={`rules-disc-person-${i}`} className={`${inputCls} w-52`} value={d.ref} disabled={off} onChange={(e) => setDisc(i, { ref: e.target.value })}>
                    <option value="">{t("doa.tier.choose")}</option>
                    {(choices?.people ?? []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                )}
                {d.kind === "position" && (
                  <select aria-label={t("doa.tier.position")} data-testid={`rules-disc-position-${i}`} className={`${inputCls} w-60`} value={d.ref} disabled={off} onChange={(e) => setDisc(i, { ref: e.target.value })}>
                    <option value="">{t("doa.tier.choose")}</option>
                    {(choices?.positions ?? []).map((p) => <option key={p.id} value={p.id}>{p.office} · {p.name}</option>)}
                  </select>
                )}
                <Btn disabled={off} onClick={() => set({ discounts: draft.discounts.filter((_, j) => j !== i) })}>{t("pricing.tier.remove", { n: i + 1 })}</Btn>
              </div>
            ))}
            <div><Btn data-testid="rules-disc-add" disabled={off} onClick={() => set({ discounts: [...draft.discounts, { pct: "", kind: "direction", ref: "" }] })}>{t("pricing.tier.add")}</Btn></div>
            <label className="block text-[11.5px] font-medium text-mute">
              <span className="mb-1 block">{t("pricing.margin.label")}</span>
              <input data-testid="rules-margin" inputMode="decimal" className={`${inputCls} w-28 ${bad("margin") ? "border-err" : ""}`} placeholder={String(DEFAULT_MIN_MARGIN)} value={draft.minMargin} disabled={off} onChange={(e) => set({ minMargin: e.target.value })} />
            </label>
            <p className="text-[12px] text-mute">{t("pricing.margin.help", { pct: DEFAULT_MIN_MARGIN })}</p>
          </>
        )}
      </Rule>

      <Rule title={t("sod.title")} help="sod" what={t("sod.what")} example={t("sod.example")}>
        <label className="block text-[11.5px] font-medium text-mute">
          <span className="mb-1 block">{t("sod.mode.label")}</span>
          <select data-testid="rules-sod" className={`${inputCls} w-80 max-w-full`} value={draft.sod} disabled={off} onChange={(e) => set({ sod: e.target.value as SoDMode })}>
            {SOD_MODES.map((m) => <option key={m} value={m}>{t(`sod.mode.${m}`)}</option>)}
          </select>
        </label>
        <p className="text-[12px] text-mute">{t("sod.closed.note")}</p>
      </Rule>

      <BudgetOwners />

      <Rule title={t("adm.rules.dual.title")} help="singleApprover" what={t("adm.rules.dual.what")} example={t("adm.rules.dual.example")}>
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

      <Rule title={t("doa.self.title")} what={t("doa.self.what")} example={t("doa.self.example")}>
        <p className="rounded-md border border-ok/30 bg-ok/5 px-3 py-2 text-[12.5px] text-ink" data-testid="rules-self-state">{draft.selfOk ? t("doa.self.stateOff") : t("doa.self.stateOn")}</p>
        <Check id="rules-self" checked={draft.selfOk} disabled={off} onChange={(v) => set({ selfOk: v })} label={t("doa.self.allow")} />
        <p className="text-[12px] text-mute">{t("doa.self.direction")}</p>
      </Rule>

      <Rule title={t("acc.title")} what={t("acc.what")} example={t("acc.example")}>
        <AdminAccessRules rules={draft.access} onChange={(access) => set({ access })} off={off} bad={bad} />
      </Rule>
      <Rule title={t("acc.x.title")} what={t("acc.x.what")} example="">
        <AdminPolicyExplain />
      </Rule>

      {extraN > 0 && <p className="text-[12px] text-mute">{t("adm.rules.extras", { n: extraN })}</p>}

      <div className="rounded-[10px] border border-accent/30 bg-accent/5 p-4" data-testid="rules-preview">
        <h3 className="text-[13px] font-semibold text-ink">{t("adm.rules.pv.title")}</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-ink2">
          {lines.map((l, i) => <li key={i}>{t(l.key, l.vars && "kind" in l.vars ? { ...l.vars, who: who(String(l.vars.kind), String(l.vars.ref ?? "")), commitment: l.vars.commitment ? t(`doa.commitment.${l.vars.commitment}`) : "" } : l.vars)}</li>)}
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

/** Who answers for the budget of each department: the approvals that a rule sends to «el responsable del presupuesto» go to them. */
function BudgetOwners() {
  const { t } = useT();
  const errText = useErrText();
  const canEdit = useCan("members:manage");
  const { data, err } = useLoad(() => budgetOwnersApi.list());
  const people = useLoad(() => loadApproverChoices()).data?.people ?? [];
  const [rows, setRows] = useState<BudgetOwnerRow[] | null>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  useEffect(() => { if (data) setRows(data); }, [data]);
  const change = async (dept: string, user: string) => {
    setMsg(null);
    try { setRows(await budgetOwnersApi.set(dept, user)); setMsg({ kind: "ok", text: t("doa.budget.saved") }); } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  return (
    <Rule title={t("doa.budget.title")} what={t("doa.budget.what")} example={t("doa.budget.example")}>
      {err && <Notice kind="err">{err}</Notice>}
      {rows && rows.length === 0 && <p className="text-[12.5px] text-mute">{t("doa.budget.none")}</p>}
      <ul className="space-y-2" data-testid="rules-budget-owners">
        {(rows ?? []).map((r) => (
          <li key={r.department_id} className="flex flex-wrap items-center gap-2">
            <span className="w-56 text-[12.5px] text-ink">{r.department_name}</span>
            <select aria-label={t("doa.budget.pick", { name: r.department_name })} data-testid={`rules-budget-${r.department_id}`} className={`${inputCls} w-56`}
              value={r.owner_id} disabled={!canEdit} onChange={(e) => change(r.department_id, e.target.value)}>
              <option value="">{r.effective_name ? t("doa.budget.leader", { name: r.effective_name }) : t("doa.budget.noLeader")}</option>
              {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </li>
        ))}
      </ul>
      {!canEdit && <p className="text-[12px] text-mute">{t("doa.budget.direction")}</p>}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
    </Rule>
  );
}
