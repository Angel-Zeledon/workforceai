"use client";
import { useState } from "react";
import { trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { bizworkApi, type CheckResult, type Claim, type ReviewResult } from "@/lib/bizworkApi";
import { sortFindings, verdictKey } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

const TYPES = ["", "price", "health", "environment", "warranty", "performance", "other"] as const;

/** «Afirmaciones aprobadas»: what the department may say, with the support behind each one, and the check of a piece. */
export function ClaimsPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const { data, err, reload } = useLoad(() => bizworkApi.claims());
  const act = useAction();
  const [form, setForm] = useState({ text: "", title: "", ref: "", until: "", markets: "" });
  const [text, setText] = useState("");
  const [res, setRes] = useState<ReviewResult | null>(null);
  const review = useAction();

  const add = () => act.run(async () => {
    await bizworkApi.createClaim({
      office_id: officeId, text: form.text, valid_until: form.until || undefined,
      markets: form.markets.split(/[ ,;]+/).map((m) => m.trim().toUpperCase()).filter(Boolean),
      support: { kind: form.ref ? "document" : "study", title: form.title, ref: form.ref },
    });
    setForm({ text: "", title: "", ref: "", until: "", markets: "" });
    reload();
  });
  const decide = (c: Claim, kind: "approve" | "withdraw") => act.run(async () => { await (kind === "approve" ? bizworkApi.approveClaim(c.id) : bizworkApi.withdrawClaim(c.id)); reload(); });
  const check = () => review.run(async () => setRes(await bizworkApi.review({ text, office_id: officeId })));
  const mine = data?.claims ?? [];

  return (
    <div className="grid gap-6" data-testid="bz-claims">
      <section>
        <PanelHead title={t("bz.review.title")} hint={t("bz.review.hint")} />
        <Card className="grid gap-2.5">
          <textarea data-testid="bz-review-text" value={text} onChange={(e) => setText(e.target.value)} rows={5} placeholder={t("bz.review.ph")} className={inputCls} />
          <div className="flex items-center gap-2">
            <button type="button" data-testid="bz-review-run" disabled={!text.trim() || review.busy} onClick={check} className={btnPrimary}>{t("bz.review.run")}</button>
            {res && <button type="button" onClick={() => { setRes(null); setText(""); }} className={btnGhost}>{t("bz.clear")}</button>}
          </div>
          <ErrorNote err={review.err} />
          {res && <ReviewResultView r={res.claims} />}
        </Card>
      </section>

      <section>
        <PanelHead title={t("bz.claims.title")} help="approvedClaims" hint={t("bz.claims.hint")} />
        <ErrorNote err={err} onRetry={reload} />
        {!data && !err && <Loading rows={3} />}
        {data && mine.length === 0 && <Empty>{t("bz.claims.empty")}</Empty>}
        <ul className="grid gap-2">
          {mine.map((c) => (
            <li key={c.id}>
              <Card testid="bz-claim">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <p className="min-w-0 flex-1 text-[13.5px] font-medium text-ink">{c.text}</p>
                  <div className="flex flex-wrap gap-1.5">
                    <Pill tone={c.status === "approved" ? "ok" : c.status === "withdrawn" ? "mute" : "warn"}>{t(`bz.claim.status.${c.status}`)}</Pill>
                    {c.comparative && <Pill tone="info">{t("bz.claim.legal")}</Pill>}
                  </div>
                </div>
                <p className="mt-1 text-[12px] text-mute">
                  {t("bz.claim.support")}: {c.support.title || c.support.ref || t("bz.claim.none")}
                  {c.valid_until ? ` · ${t("bz.claim.until", { date: c.valid_until })}` : ""}
                  {c.markets?.length ? ` · ${c.markets.join(", ")}` : ""}
                  {c.office_name ? ` · ${c.office_name}` : ""}
                </p>
                <div className="mt-2 flex gap-2">
                  {c.status !== "approved" && c.status !== "withdrawn" && <button type="button" className={btnPrimary} disabled={act.busy} onClick={() => decide(c, "approve")}>{t("bz.claim.approve")}</button>}
                  {c.status !== "withdrawn" && <button type="button" className={btnGhost} disabled={act.busy} onClick={() => decide(c, "withdraw")}>{t("bz.claim.withdraw")}</button>}
                </div>
              </Card>
            </li>
          ))}
        </ul>
        <ErrorNote err={act.err} className="mt-2" />
        <Card className="mt-3 grid gap-2.5" testid="bz-claim-form">
          <h3 className="text-[13px] font-semibold text-ink">{t("bz.claim.new")}</h3>
          <Field label={t("bz.claim.text")}><textarea rows={2} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} className={inputCls} /></Field>
          <div className="grid gap-2.5 sm:grid-cols-2">
            <Field label={t("bz.claim.supportTitle")} hint={t("bz.claim.supportHint")}><input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className={inputCls} /></Field>
            <Field label={t("bz.claim.supportRef")}><input value={form.ref} onChange={(e) => setForm({ ...form, ref: e.target.value })} placeholder="/Marketing/estudio.pdf" className={inputCls} /></Field>
            <Field label={t("bz.claim.validUntil")}><input type="date" value={form.until} onChange={(e) => setForm({ ...form, until: e.target.value })} className={inputCls} /></Field>
            <Field label={t("bz.claim.markets")} hint={t("bz.claim.marketsHint")}><input value={form.markets} onChange={(e) => setForm({ ...form, markets: e.target.value })} placeholder="MX, ES" className={inputCls} /></Field>
          </div>
          <div><button type="button" data-testid="bz-claim-add" disabled={!form.text.trim() || act.busy} onClick={add} className={btnPrimary}>{t("bz.claim.add")}</button></div>
        </Card>
      </section>
    </div>
  );
}

export function ReviewResultView({ r }: { r: CheckResult }) {
  const { t } = useT();
  if (!r.findings?.length) return <p className="text-[13px] text-mute" data-testid="bz-review-none">{t("bz.review.none")}</p>;
  return (
    <div className="grid gap-2" data-testid="bz-review-result">
      <p className="text-[13px] font-semibold text-ink">{r.blocking > 0 ? t("bz.review.blocked", { n: r.blocking }) : t("bz.review.clean")}{r.needs_legal ? ` ${t("bz.review.needsLegal")}` : ""}</p>
      {sortFindings(r.findings as never).map((f, i) => (
        <div key={i} className={`rounded-lg border px-3 py-2 text-[12.5px] ${f.blocking ? "border-red-200 bg-red-50/50" : "border-line bg-panel2"}`}>
          <div className="flex flex-wrap items-center gap-2"><Pill tone={f.blocking ? "bad" : "ok"}>{t(verdictKey(f.verdict))}</Pill><span className="text-ink">«{f.sentence}»</span></div>
          {f.claim && <p className="mt-1 text-mute">{t("bz.review.claim")}: {f.claim}</p>}
          {f.support && (f.support.title || f.support.ref) && <p className="text-mute">{t("bz.claim.support")}: {f.support.title || f.support.ref}</p>}
          <p className="mt-0.5 text-ink2">{trOrKey(codeKey("bz.review.r.", f.reason_code), "bz.review.r.other", argVars(f.reason_args))}</p>
        </div>
      ))}
    </div>
  );
}

export { TYPES as CLAIM_TYPES };
