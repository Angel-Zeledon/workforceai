"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { holdingApi, type Holding, type HoldingFigures, type HoldingMine, type HoldingTemplate } from "@/lib/dataProtectionApi";
import { floorGaps, money, readTemplateFile, toggleIn } from "@/lib/dataProtectionLogic";
import { guardApi } from "@/lib/dataProtectionApi";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/**
 * Group of companies (holding). The direction of the group sees counters of its companies (cost, usage, agents,
 * compliance), shares approved templates downward and sets the minimum every company must apply. It never sees a company's
 * files, memory or conversations: nothing here reads them. A company joins with a single-use code its OWNER redeems.
 * Contract: backend/internal/api/holding.go.
 */
export function HoldingSettings() {
  const { t } = useT();
  const [mine, setMine] = useState<HoldingMine | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => { holdingApi.mine().then((m) => { setMine(m); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "hold.err.load" }))); }, []);
  useEffect(load, [load]);
  if (!mine) return <div className="mx-auto max-w-4xl p-4 sm:p-6">{error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}</div>;
  return (
    <div className="mx-auto grid max-w-4xl gap-4 p-4 sm:p-6" data-testid="holding">
      <p className="text-[13px] leading-snug text-mute">{t("hold.intro")}</p>
      {mine.directing.map((h) => <DirectionPanel key={h.id} holding={h} />)}
      <CompanyPanel company={mine.company} onChange={load} />
      <CreateAndJoin onDone={load} />
    </div>
  );
}

function Box({ title, children, testid }: { title: string; children: React.ReactNode; testid?: string }) {
  return (
    <fieldset className="grid gap-2 rounded-lg border border-line px-3 py-3" data-testid={testid}>
      <legend className="px-1 text-[13px] font-semibold text-ink">{title}</legend>
      {children}
    </fieldset>
  );
}

function useAct() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const act = async (fn: () => Promise<unknown>, ok: string, key = "hold.err.save", after?: () => void) => {
    setBusy(true); setError(null); setDone(null);
    try { await fn(); setDone(ok); after?.(); } catch (e) { setError(errorText(e, { fallbackKey: key })); } finally { setBusy(false); }
  };
  const lines = (<>{error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}{done && <div role="status" className="text-[12.5px] font-semibold text-emerald-700">{done}</div>}</>);
  return { busy, act, lines };
}

function CreateAndJoin({ onDone }: { onDone: () => void }) {
  const { t } = useT();
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const { busy, act, lines } = useAct();
  return (
    <Box title={t("hold.start.title")} testid="hold-start">
      <p className="text-[12.5px] leading-snug text-mute">{t("hold.start.intro")}</p>
      <div className="flex flex-wrap gap-2">
        <input className={`${inputCls} max-w-xs`} aria-label={t("hold.create.name")} placeholder={t("hold.create.name")} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
        <button type="button" data-testid="hold-create" className={btnPrimary} disabled={busy || !name.trim()} onClick={() => void act(() => holdingApi.create(name.trim()), t("hold.created"), "hold.err.save", () => { setName(""); onDone(); })}>{t("hold.create")}</button>
      </div>
      <div className="flex flex-wrap gap-2">
        <input className={`${inputCls} max-w-xs`} aria-label={t("hold.join.code")} placeholder={t("hold.join.code")} value={code} onChange={(e) => setCode(e.target.value)} maxLength={200} autoComplete="off" />
        <button type="button" data-testid="hold-join" className={btnGhost} disabled={busy || !code.trim()} onClick={() => void act(() => holdingApi.join(code.trim()), t("hold.joined"), "hold.err.save", () => { setCode(""); onDone(); })}>{t("hold.join")}</button>
      </div>
      <p className="text-[11.5px] text-mute">{t("hold.start.owner")}</p>
      {lines}
    </Box>
  );
}

function CompanyPanel({ company, onChange }: { company: Holding | null; onChange: () => void }) {
  const { t } = useT();
  const [offers, setOffers] = useState<HoldingTemplate[]>([]);
  const { busy, act, lines } = useAct();
  const [confirm, setConfirm] = useState(false);
  useEffect(() => { if (company) holdingApi.offers().then((o) => setOffers(o.templates)).catch(() => setOffers([])); }, [company]);
  if (!company) return null;
  return (
    <Box title={t("hold.company.title", { name: company.name })} testid="hold-company">
      <p className="text-[12.5px] leading-snug text-mute">{t("hold.company.intro")}</p>
      {offers.length > 0 && (
        <div className="grid gap-1.5">
          <span className="text-[12.5px] font-semibold text-ink">{t("hold.offers.title")}</span>
          {offers.map((o) => (
            <div key={o.id} className="flex items-center gap-2 rounded-lg border border-line px-3 py-2 text-[13px]">
              <span className="flex-1 font-semibold text-ink">{o.name}</span>
              <button type="button" className={btnGhost} disabled={busy} onClick={() => void act(() => holdingApi.receive(o.id), t("hold.offers.received"))}>{t("hold.offers.receive")}</button>
            </div>
          ))}
          <p className="text-[11.5px] text-mute">{t("hold.offers.help")}</p>
        </div>
      )}
      {confirm ? (
        <div className="grid gap-2 rounded-lg border border-red-300 p-3">
          <p className="text-[12.5px] text-red-700">{t("hold.leave.warn")}</p>
          <div className="flex gap-2">
            <button type="button" data-testid="hold-leave" className={btnDanger} disabled={busy} onClick={() => void act(() => holdingApi.leave(), t("hold.left"), "hold.err.save", () => { setConfirm(false); onChange(); })}>{t("hold.leave")}</button>
            <button type="button" className={btnGhost} onClick={() => setConfirm(false)}>{t("dp.cancel")}</button>
          </div>
        </div>
      ) : <div><button type="button" className={btnDanger} onClick={() => setConfirm(true)}>{t("hold.leave.ask")}</button></div>}
      {lines}
    </Box>
  );
}

function DirectionPanel({ holding }: { holding: Holding }) {
  const { t } = useT();
  const [f, setF] = useState<HoldingFigures | null>(null);
  const [tpls, setTpls] = useState<HoldingTemplate[]>([]);
  const [regions, setRegions] = useState<string[]>([]);
  const [zdr, setZdr] = useState(false);
  const [regionList, setRegionList] = useState<string[]>([]);
  const [code, setCode] = useState<{ code: string; expires_at: string } | null>(null);
  const [email, setEmail] = useState("");
  const [tplName, setTplName] = useState("");
  const [tplText, setTplText] = useState<string | null>(null);
  const { busy, act, lines } = useAct();
  const id = holding.id;
  const load = useCallback(() => {
    holdingApi.figures(id).then((x) => { setF(x); setZdr(x.policy.zero_retention_required); setRegions(x.policy.data_regions ?? []); }).catch(() => setF(null));
    holdingApi.templates(id).then((x) => setTpls(x.templates)).catch(() => setTpls([]));
  }, [id]);
  useEffect(load, [load]);
  useEffect(() => { guardApi.get().then((v) => setRegionList(v.regions)).catch(() => setRegionList(["us", "mx", "br", "eu", "latam"])); }, []);
  const policy = { zero_retention_required: f?.policy.zero_retention_required ?? false, data_regions: f?.policy.data_regions ?? [] };

  return (
    <Box title={t("hold.dir.title", { name: holding.name })} testid={`hold-dir-${id}`}>
      {f && (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="hold-totals">
            {[["hold.tot.companies", String(f.totals.companies)], ["hold.tot.agents", String(f.totals.agents)], ["hold.tot.spend", money(f.totals.month_spend_usd)], ["hold.tot.compliant", `${f.totals.compliant_companies}/${f.totals.companies}`]].map(([k, v]) => (
              <div key={k} className="rounded-lg border border-line px-3 py-2"><div className="text-[11.5px] text-mute">{t(k)}</div><div className="text-[16px] font-semibold text-ink">{v}</div></div>
            ))}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-[12.5px]" data-testid="hold-table">
              <thead><tr className="text-mute"><th className="py-1 pr-2">{t("hold.col.company")}</th><th className="pr-2">{t("hold.col.agents")}</th><th className="pr-2">{t("hold.col.spend")}</th><th className="pr-2">{t("hold.col.tasks")}</th><th className="pr-2">{t("hold.col.holds")}</th><th className="pr-2">{t("hold.col.compliance")}</th><th /></tr></thead>
              <tbody>
                {f.companies.map((c) => {
                  const gaps = floorGaps(c, policy);
                  return (
                    <tr key={c.org_id} className="border-t border-line">
                      <td className="py-1.5 pr-2 font-semibold text-ink">{c.name}</td>
                      {c.unavailable ? <td colSpan={4} className="pr-2 text-amber-700">{t("hold.col.unavailable")}</td> : (<><td className="pr-2">{c.agents}</td><td className="pr-2">{money(c.month_spend_usd)}</td><td className="pr-2">{c.tasks}</td><td className="pr-2">{c.legal_holds}</td></>)}
                      <td className="pr-2">{c.unavailable ? "" : gaps.length === 0 ? <span className="font-semibold text-emerald-700">{t("hold.ok")}</span> : <span className="text-amber-700">{gaps.map((g) => t(`hold.gap.${g}`)).join(" · ")}</span>}</td>
                      <td><button type="button" className="text-[12px] text-red-600 underline" disabled={busy} onClick={() => { if (window.confirm(t("hold.expel.confirm", { name: c.name }))) void act(() => holdingApi.expel(id, c.org_id), t("hold.expelled"), "hold.err.save", load); }}>{t("hold.expel")}</button></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="text-[11.5px] text-mute">{t("hold.nodata")}</p>
        </>
      )}

      <div className="grid gap-2 rounded-lg border border-line p-3" data-testid="hold-policy">
        <b className="text-[13px] text-ink">{t("hold.policy.title")}</b>
        <p className="text-[12.5px] text-mute">{t("hold.policy.intro")}</p>
        <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={zdr} onChange={(e) => setZdr(e.target.checked)} />{t("hold.policy.zdr")}</label>
        <div className="flex flex-wrap gap-1.5 text-[12.5px]">
          {regionList.map((r) => <label key={r} className={`flex items-center gap-1 rounded-md border px-2 py-1 ${regions.includes(r) ? "border-[#0A66C2] bg-panel2/60" : "border-line"}`}><input type="checkbox" checked={regions.includes(r)} onChange={() => setRegions(toggleIn(regions, r))} />{t(`dp.region.${r}`)}</label>)}
        </div>
        <div><button type="button" data-testid="hold-policy-save" className={btnPrimary} disabled={busy} onClick={() => void act(() => holdingApi.setPolicy(id, { zero_retention_required: zdr, data_regions: regions }), t("hold.policy.saved"), "hold.err.save", load)}>{t("hold.policy.save")}</button></div>
      </div>

      <div className="grid gap-2 rounded-lg border border-line p-3" data-testid="hold-invite">
        <b className="text-[13px] text-ink">{t("hold.invite.title")}</b>
        <p className="text-[12.5px] text-mute">{t("hold.invite.intro")}</p>
        <div><button type="button" data-testid="hold-code" className={btnGhost} disabled={busy} onClick={() => void act(async () => { setCode(await holdingApi.code(id)); }, t("hold.invite.made"))}>{t("hold.invite.make")}</button></div>
        {code && <div className="rounded-lg bg-panel2 px-3 py-2 text-[12.5px]"><code data-testid="hold-code-value" className="break-all font-mono text-[13px]">{code.code}</code><div className="text-mute">{t("hold.invite.expires", { when: fmtDateTime(code.expires_at) })}</div></div>}
      </div>

      <div className="grid gap-2 rounded-lg border border-line p-3" data-testid="hold-templates">
        <b className="text-[13px] text-ink">{t("hold.tpl.title")}</b>
        <p className="text-[12.5px] text-mute">{t("hold.tpl.intro")}</p>
        {tpls.map((x) => (
          <div key={x.id} className="flex items-center gap-2 text-[13px]"><span className="flex-1 text-ink">{x.name}{x.retired_at ? ` · ${t("hold.tpl.retired")}` : ""}</span>
            {!x.retired_at && <button type="button" className="text-[12px] text-red-600 underline" disabled={busy} onClick={() => void act(() => holdingApi.retire(id, x.id), t("hold.tpl.retiredOk"), "hold.err.save", load)}>{t("hold.tpl.retire")}</button>}</div>
        ))}
        <div className="flex flex-wrap items-center gap-2">
          <input className={`${inputCls} max-w-xs`} aria-label={t("hold.tpl.name")} placeholder={t("hold.tpl.name")} value={tplName} onChange={(e) => setTplName(e.target.value)} maxLength={120} />
          <input type="file" accept=".json,application/json" aria-label={t("hold.tpl.file")} onChange={async (e) => { const fl = e.target.files?.[0]; setTplText(fl ? readTemplateFile(await fl.text()) : null); }} className="text-[12px]" />
          <button type="button" data-testid="hold-share" className={btnPrimary} disabled={busy || !tplName.trim() || !tplText} onClick={() => void act(() => holdingApi.share(id, tplName.trim(), tplText!), t("hold.tpl.shared"), "hold.err.save", () => { setTplName(""); setTplText(null); load(); })}>{t("hold.tpl.share")}</button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2" data-testid="hold-directors">
        <input className={`${inputCls} max-w-xs`} type="email" aria-label={t("hold.dirs.email")} placeholder={t("hold.dirs.email")} value={email} onChange={(e) => setEmail(e.target.value)} />
        <button type="button" className={btnGhost} disabled={busy || !email.trim()} onClick={() => void act(() => holdingApi.addDirector(id, email.trim()), t("hold.dirs.added"), "hold.err.save", () => setEmail(""))}>{t("hold.dirs.add")}</button>
      </div>
      {lines}
    </Box>
  );
}
