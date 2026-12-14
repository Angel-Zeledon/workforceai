"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { notifyApi, PlanError, type ContractView } from "@/lib/notifyApi";
import { barPercent, limitText, money, poolKey, ruleKey, stateKey } from "@/lib/contractLogic";
import { ErrorLine } from "../connections/shared";

/**
 * Tu contrato (plan Corporativo): read only, for the direction and the finance function. The server decides who reads it
 * (contract:read, GET /contract); the amounts are in the contract's currency (the pool), never our model cost.
 */
export function ContractPanel() {
  const { t, locale } = useT();
  const [v, setV] = useState<ContractView | null>(null);
  const [err, setErr] = useState("");

  useEffect(() => {
    notifyApi.contract().then((d) => { setV(d); setErr(""); })
      .catch((e) => setErr(e instanceof PlanError && e.status === 403 ? t("corpplan.forbidden") : t("corpplan.loadError")));
  }, [t]);

  if (err) return <ErrorLine msg={err} />;
  if (!v) return <div className="h-40 animate-pulse rounded-xl bg-panel2" />;
  if (!v.active) return <section data-testid="contract-none" className="rounded-xl border border-line bg-panel p-5 text-[13px] text-ink2">{t("corpplan.none")}</section>;

  const day = (iso?: string) => (iso ? new Date(iso).toLocaleDateString(locale === "en" ? "en-US" : locale === "pt" ? "pt-BR" : "es-CR", { dateStyle: "long", timeZone: "UTC" }) : "");
  const m = (n: number) => money(n, v.currency, locale);
  const pk = poolKey(v.pool_period);
  const unlimited = t("corpplan.limits.unlimited");
  const empty = t("corpplan.billing.empty");
  const rows: [string, string][] = [
    [t("corpplan.billing.contact"), v.billing_contact || empty],
    [t("corpplan.billing.po"), v.po_number || empty],
    [t("corpplan.billing.invoiceEmail"), v.invoice_email || empty],
    [t("corpplan.billing.taxId"), v.tax_id || empty],
    [t("corpplan.billing.terms"), t("corpplan.billing.termsDays", { n: v.payment_terms_days })],
  ];
  const limits: [string, number][] = [
    [t("corpplan.limits.seats"), v.limits.seats], [t("corpplan.limits.agents"), v.limits.agents],
    [t("corpplan.limits.departments"), v.limits.departments], [t("corpplan.limits.concurrency"), v.limits.concurrency],
  ];

  return (
    <div data-testid="contract-panel" className="space-y-4">
      <section className="rounded-xl border border-line bg-panel p-5">
        <h2 className="text-[15px] font-semibold text-ink">{t("corpplan.title")} <ConceptHelp id="dirFinance" className="ml-1.5" /></h2>
        <p className="mt-1 text-[12.5px] text-mute">{t("corpplan.subtitle")}</p>
        <p className="mt-3 text-[12.5px] text-ink2">
          <span className="font-medium">{t("corpplan.term")}: </span>
          {v.term_start && v.term_end ? t("corpplan.termRange", { from: day(v.term_start), to: day(v.term_end) })
            : v.term_start ? t("corpplan.termOpen", { from: day(v.term_start) }) : empty}
        </p>
      </section>

      <section data-testid="contract-pool" className="rounded-xl border border-line bg-panel p-5">
        {pk ? (
          <>
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h3 className="text-[13.5px] font-semibold text-ink">{t(pk)}</h3>
              <span className="text-[12px] text-mute">{t("corpplan.period", { from: day(v.period_start), to: day(v.period_end) })}</span>
            </div>
            <div className="mt-4 flex items-baseline justify-between gap-2 text-[12.5px]">
              <span className="text-ink2">{t("corpplan.consumed")}</span>
              <span className="font-mono text-ink">{m(v.consumed)} <span className="text-mute">{t("corpplan.of", { pool: m(v.pool_committed) })}</span></span>
            </div>
            <span role="progressbar" aria-label={t("corpplan.consumed")} aria-valuemin={0} aria-valuemax={100} aria-valuenow={barPercent(v.percent_used)} className="mt-2 block h-2 overflow-hidden rounded-full bg-line">
              <span className={`block h-full ${v.state === "over" ? "bg-err" : v.state === "warn" ? "bg-warn" : "bg-accent"}`} style={{ width: `${barPercent(v.percent_used)}%` }} />
            </span>
            <p className={`mt-2 text-[12.5px] ${v.state === "ok" ? "text-mute" : v.state === "warn" ? "font-medium text-warn" : "font-medium text-err"}`}>{t(stateKey(v.state))}</p>
            <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
              <div className="rounded-lg border border-line p-3 text-[12.5px]"><span className="text-ink2">{t("corpplan.remaining")}</span><span className="float-right font-mono text-ink">{m(v.remaining)}</span></div>
              <div className="rounded-lg border border-line p-3 text-[12.5px]"><span className="text-ink2">{t("corpplan.overage")}</span><span className="float-right font-mono text-ink">{m(v.overage)}</span></div>
            </div>
            <p className="mt-3 text-[12.5px] text-ink2"><span className="font-medium">{t("corpplan.rule.title")}: </span>{t(ruleKey(v.overage_rule))}</p>
          </>
        ) : <p className="text-[13px] text-ink2">{t("corpplan.pool.none")}</p>}
      </section>

      <section data-testid="contract-billing" className="rounded-xl border border-line bg-panel p-5">
        <h3 className="text-[13.5px] font-semibold text-ink">{t("corpplan.billing.title")}</h3>
        <dl className="mt-3 grid gap-x-6 gap-y-2 text-[12.5px] sm:grid-cols-2">
          {rows.map(([k, val]) => <div key={k}><dt className="text-mute">{k}</dt><dd className="text-ink">{val}</dd></div>)}
        </dl>
      </section>

      <section data-testid="contract-limits" className="rounded-xl border border-line bg-panel p-5">
        <h3 className="text-[13.5px] font-semibold text-ink">{t("corpplan.limits.title")} <ConceptHelp id="cap" className="ml-1.5" /></h3>
        <dl className="mt-3 grid gap-x-6 gap-y-2 text-[12.5px] sm:grid-cols-2">
          {limits.map(([k, n]) => <div key={k}><dt className="text-mute">{k}</dt><dd className="text-ink">{limitText(n, unlimited)}</dd></div>)}
        </dl>
      </section>
      <p className="text-[12px] text-mute">{t("corpplan.changes")}</p>
    </div>
  );
}
