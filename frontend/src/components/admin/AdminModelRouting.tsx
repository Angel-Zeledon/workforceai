"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { modelRoutingApi } from "@/lib/modelRoutingApi";
import {
  TIERS, addToOrder, capChoices, capState, deptRows, draftOf, isDirty, modelSource, moveInOrder, problems, providerName, removeFromOrder,
  type RoutingDraft, type RoutingView, type Tier,
} from "@/lib/modelRoutingLogic";
import { Btn } from "../ui";
import { Field, inputCls, Notice, Panel, useErrText, useLoad } from "./AdminParts";

type Msg = { kind: "ok" | "err"; text: string } | null;

/**
 * Model routing of the company (Administración › Políticas): which model answers each tier (small, standard, large), adaptive
 * routing, the order of the fallback providers and, optionally, a tier ceiling per department that goes down the tree (the
 * strictest wins). What the company sets here replaces what the installation sets; with nothing set the installation's
 * applies. Only the platform administration (TI) writes: the server decides, everyone else reads.
 */
export function AdminModelRouting() {
  const { t } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => modelRoutingApi.get());
  const [view, setView] = useState<RoutingView | null>(null);
  const [draft, setDraft] = useState<RoutingDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<Msg>(null);
  useEffect(() => { if (data) { setView(data); setDraft(draftOf(data)); } }, [data]);
  const issues = useMemo(() => (draft ? problems(draft) : []), [draft]);
  if (!view || !draft) return err ? <Notice kind="err">{err}</Notice> : null;

  const custom = t("mrt.prov.custom");
  const name = (p: string) => providerName(p, custom);
  const edit = view.can_edit && !busy;
  const dirty = isDirty(draft, draftOf(view));
  const set = (p: Partial<RoutingDraft>) => { setDraft({ ...draft, ...p }); setMsg(null); };
  const setModel = (tier: Tier, provider: string, value: string) => set({ tiers: { ...draft.tiers, [tier]: { ...draft.tiers[tier], [provider]: value } } });
  const providers = view.configured_providers;
  const bad = (f: string) => issues.some((i) => i.field === f);

  const save = async () => {
    if (issues.length) { setMsg({ kind: "err", text: t(issues[0].key) }); return; }
    setBusy(true); setMsg(null);
    try {
      const v = await modelRoutingApi.save(draft);
      setView(v); setDraft(draftOf(v)); setMsg({ kind: "ok", text: t("mrt.saved") });
    } catch (e) { setMsg({ kind: "err", text: errText(e) }); reload(); } finally { setBusy(false); }
  };
  const setCap = async (office: string, tier: "" | Tier) => {
    setBusy(true); setMsg(null);
    try { const v = await modelRoutingApi.setDeptCap(office, tier); setView(v); setMsg({ kind: "ok", text: t("mrt.cap.saved") }); }
    catch (e) { setMsg({ kind: "err", text: errText(e) }); reload(); } finally { setBusy(false); }
  };
  const orderChoices = providers.filter((p) => !draft.order.includes(p));
  const installOrder = view.install.order.map(name).join(", ");

  return (
    <Panel title={t("mrt.title")} body={t("mrt.body")} testid="adm-model-routing">
      {!view.can_edit && <Notice kind="warn">{t("mrt.readOnly")}</Notice>}
      {err && <Notice kind="err">{err}</Notice>}
      {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
      {providers.length === 0 && <p className="text-[12.5px] text-mute" data-testid="mrt-no-providers">{t("mrt.noProviders")}</p>}

      <div className="space-y-4">
        {TIERS.map((tier) => (
          <div key={tier} data-testid={`mrt-tier-${tier}`} className="rounded-[10px] border border-line p-4">
            <h3 className="text-[13px] font-semibold text-ink">{t(`mrt.tier.${tier}`)}</h3>
            <p className="mt-1 text-[12.5px] leading-relaxed text-ink2">{t(`mrt.tier.${tier}.what`)}</p>
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {providers.map((p) => {
                const src = modelSource(view, draft, tier, p);
                return (
                  <Field key={p} label={name(p)}
                    hint={src.source === "install" ? t("mrt.fromInstall", { model: src.value }) : src.source === "none" ? t("mrt.normalModel") : undefined}>
                    <input data-testid={`mrt-model-${tier}-${p}`} className={`${inputCls} ${bad(`${tier}.${p}`) ? "border-err" : ""}`} disabled={!edit}
                      value={draft.tiers[tier]?.[p] ?? ""} placeholder={view.install.tiers?.[tier]?.[p] ?? ""} onChange={(e) => setModel(tier, p, e.target.value)} />
                  </Field>
                );
              })}
            </div>
          </div>
        ))}

        <div className="rounded-[10px] border border-line p-4" data-testid="mrt-adaptive">
          <h3 className="text-[13px] font-semibold text-ink">{t("mrt.adaptive.title")}</h3>
          <p className="mt-1 text-[12.5px] leading-relaxed text-ink2">{t("mrt.adaptive.what")}</p>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <Field label={t("mrt.adaptive.mode")} hint={draft.adaptive === "inherit" ? t(view.install.adaptive ? "mrt.adaptive.installOn" : "mrt.adaptive.installOff") : undefined}>
              <select data-testid="mrt-adaptive-mode" className={inputCls} disabled={!edit} value={draft.adaptive} onChange={(e) => set({ adaptive: e.target.value as RoutingDraft["adaptive"] })}>
                <option value="inherit">{t("mrt.adaptive.inherit")}</option>
                <option value="on">{t("mrt.adaptive.on")}</option>
                <option value="off">{t("mrt.adaptive.off")}</option>
              </select>
            </Field>
            <Field label={t("mrt.adaptive.tokens")} hint={t("mrt.adaptive.tokensHint", { n: view.install.adaptive_small || 1200 })}>
              <input data-testid="mrt-adaptive-tokens" type="number" min={100} max={8000} className={`${inputCls} ${bad("adaptiveSmall") ? "border-err" : ""}`} disabled={!edit}
                value={draft.adaptiveSmall} onChange={(e) => set({ adaptiveSmall: e.target.value })} />
            </Field>
          </div>
        </div>

        <div className="rounded-[10px] border border-line p-4" data-testid="mrt-order">
          <h3 className="text-[13px] font-semibold text-ink">{t("mrt.order.title")}</h3>
          <p className="mt-1 text-[12.5px] leading-relaxed text-ink2">{t("mrt.order.what")}</p>
          {draft.order.length === 0
            ? <p className="mt-2 text-[12.5px] text-mute">{installOrder ? t("mrt.order.fromInstall", { list: installOrder }) : t("mrt.order.none")}</p>
            : (
              <ol className="mt-2 space-y-1.5">
                {draft.order.map((p, i) => (
                  <li key={p} data-testid={`mrt-order-${p}`} className="flex items-center gap-2 text-[12.5px] text-ink">
                    <span className="w-5 text-mute">{i + 1}.</span><span className="min-w-0 flex-1 truncate">{name(p)}</span>
                    {edit && <>
                      <Btn disabled={i === 0} onClick={() => set({ order: moveInOrder(draft.order, i, -1) })}>{t("mrt.order.up")}</Btn>
                      <Btn disabled={i === draft.order.length - 1} onClick={() => set({ order: moveInOrder(draft.order, i, 1) })}>{t("mrt.order.down")}</Btn>
                      <Btn onClick={() => set({ order: removeFromOrder(draft.order, p) })}>{t("mrt.order.remove")}</Btn>
                    </>}
                  </li>
                ))}
              </ol>
            )}
          {edit && orderChoices.length > 0 && (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <select data-testid="mrt-order-add" className={`${inputCls} w-56`} value="" onChange={(e) => e.target.value && set({ order: addToOrder(draft.order, e.target.value) })}>
                <option value="">{t("mrt.order.add")}</option>
                {orderChoices.map((p) => <option key={p} value={p}>{name(p)}</option>)}
              </select>
            </div>
          )}
        </div>

        {view.can_edit && (
          <div className="flex flex-wrap items-center gap-2">
            <Btn kind="primary" disabled={!dirty || busy} data-testid="mrt-save" onClick={save}>{t("mrt.save")}</Btn>
            {dirty && <Btn disabled={busy} onClick={() => { setDraft(draftOf(view)); setMsg(null); }}>{t("mrt.discard")}</Btn>}
          </div>
        )}

        <div className="rounded-[10px] border border-line p-4" data-testid="mrt-caps">
          <h3 className="text-[13px] font-semibold text-ink">{t("mrt.cap.title")}</h3>
          <p className="mt-1 text-[12.5px] leading-relaxed text-ink2">{t("mrt.cap.what")}</p>
          {view.departments.length === 0
            ? <p className="mt-2 text-[12.5px] text-mute">{t("mrt.cap.none")}</p>
            : (
              <ul className="mt-3 space-y-1.5">
                {deptRows(view.departments).map(({ d, depth }) => {
                  const st = capState(d);
                  const from = view.departments.find((x) => x.office_id === d.from)?.name ?? "";
                  return (
                    <li key={d.office_id} data-testid={`mrt-cap-${d.office_id}`} className="flex flex-wrap items-center gap-2 text-[12.5px]" style={{ paddingLeft: depth * 16 }}>
                      <span className="min-w-0 flex-1 truncate text-ink">{d.name}</span>
                      {st === "inherited" && <span className="text-[11.5px] text-mute">{t("mrt.cap.inherited", { tier: t(`mrt.tier.${d.effective}`), dept: from })}</span>}
                      <select data-testid={`mrt-cap-select-${d.office_id}`} aria-label={t("mrt.cap.for", { dept: d.name })} className={`${inputCls} w-44`} disabled={!edit} value={d.own}
                        onChange={(e) => void setCap(d.office_id, e.target.value as "" | Tier)}>
                        {capChoices().map((c) => <option key={c || "none"} value={c}>{c ? t("mrt.cap.upTo", { tier: t(`mrt.tier.${c}`) }) : t("mrt.cap.noOwn")}</option>)}
                      </select>
                    </li>
                  );
                })}
              </ul>
            )}
        </div>
      </div>
    </Panel>
  );
}
