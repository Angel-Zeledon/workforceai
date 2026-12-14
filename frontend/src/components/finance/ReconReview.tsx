"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { trOrKey, useT } from "@/lib/i18n";
import { argVars, codeKey } from "@/lib/serverText";
import { errorText } from "@/lib/errors";
import { finReportApi, type ReviewDetail, type ReviewRest, type ReviewSummary } from "@/lib/finReportApi";
import { decidedCount, decisionBody, easyPairs, money, setAll, type Choice, type ReviewItem, type ReviewPair } from "@/lib/finReportLogic";
import { btnGhost, btnPrimary } from "../org/shared";


/** Why a suggested or matched pair was made, in the person's language: the server sends a code, the gap and the days are numbers. */
function pairWhy(p: ReviewPair, t: (k: string, v?: Record<string, string | number>) => string): string {
  const when = p.days === 0 ? t("finreview.when.0") : p.days === 1 ? t("finreview.when.1") : t("finreview.when.n", { n: p.days });
  const gap = money(Math.abs(p.diff));
  const vars = {
    ...argVars(p.reason_args), when,
    what: p.diff === 0 ? t("finreview.what.same") : t("finreview.what.diff", { diff: gap }),
    tol: p.diff === 0 ? "" : t("finreview.tol", { diff: gap }),
  };
  return trOrKey(codeKey("finreview.r.", p.reason_code), "finreview.r.other", vars);
}

/** Why a movement has no pair, in the person's language. */
function restWhy(u: ReviewRest): string {
  return trOrKey(codeKey("finreview.u.", u.code), "finreview.u.other", argVars(u.args));
}

function Side({ label, items }: { label: string; items: ReviewItem[] }) {
  return (
    <div className="min-w-0 text-[12px]">
      <p className="font-semibold text-ink2">{label}</p>
      {items.map((it) => (
        <p key={it.id} className="truncate text-ink" title={it.source}>{it.date} · {it.text || it.ref || "—"}{it.ref && it.text ? ` · ${it.ref}` : ""} · <span className="font-semibold tabular-nums">{money(it.amount)}</span></p>
      ))}
    </div>
  );
}

/** Reconciliations kept for review: the suggested matches with the reason of each, confirm or reject them in batch (a person
 * decides; the numbers were computed by the server), and download the workbook again with the decisions. */
export function ReconReview({ officeId, openId }: { officeId: string; openId?: string }) {
  const { t } = useT();
  const [list, setList] = useState<ReviewSummary[] | null>(null);
  const [cur, setCur] = useState<ReviewDetail | null>(null);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const loadList = useCallback(async () => {
    try { setList(await finReportApi.reviews(officeId)); setErr(""); } catch (e) { setList([]); setErr(errorText(e)); }
  }, [officeId]);
  useEffect(() => { void loadList(); }, [loadList]);

  const open = useCallback(async (id: string) => {
    setBusy(true); setMsg(""); setErr("");
    try { setCur(await finReportApi.review(id)); setChoices({}); } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  }, []);
  useEffect(() => { if (openId) void open(openId); }, [openId, open]);

  const apply = async () => {
    if (!cur) return;
    const body = decisionBody(choices);
    if (body.confirm.length + body.reject.length === 0) { setErr(t("finreview.err.none")); return; }
    setBusy(true); setErr(""); setMsg("");
    try {
      const r = await finReportApi.decide(cur.id, body);
      setCur(r.review); setChoices({});
      setMsg(t("finreview.done", { c: r.outcome.confirmed, r: r.outcome.rejected }) + ((r.outcome.skipped ?? []).length ? " " + t("finreview.skipped", { n: (r.outcome.skipped ?? []).length }) : ""));
      void loadList();
    } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };

  const download = async () => {
    if (!cur) return;
    setBusy(true); setErr("");
    try {
      const url = URL.createObjectURL(await finReportApi.exportReview(cur.id));
      const a = document.createElement("a");
      a.href = url; a.download = `conciliacion-${cur.id}.xlsx`; a.click();
      URL.revokeObjectURL(url);
    } catch (e) { setErr(errorText(e)); }
    setBusy(false);
  };

  const pick = (id: string, c: Choice) => setChoices((s) => ({ ...s, [id]: s[id] === c ? "" : c }));

  return (
    <section className="rounded-[10px] border border-line bg-panel p-4" data-testid="recon-review">
      <h3 className="text-sm font-semibold text-ink">{t("finreview.title")} <ConceptHelp id="reconciliation" className="ml-1.5" /></h3>
      <p className="mt-1 text-xs text-muted">{t("finreview.hint")}</p>
      {err && <p role="alert" className="mt-2 text-xs text-red-600">{err}</p>}
      {msg && <p role="status" className="mt-2 text-xs text-ink2">{msg}</p>}
      {list && list.length === 0 && !cur && <p className="mt-3 text-xs text-muted">{t("finreview.empty")}</p>}
      {!cur && (list ?? []).length > 0 && (
        <ul className="mt-3 grid gap-1.5">
          {(list ?? []).map((r) => (
            <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line px-3 py-2">
              <span className="min-w-0 text-[13px] text-ink"><span className="font-semibold">{r.title}</span> · {t("finreview.counts", { p: r.pending, m: r.matched, u: r.unmatched })}</span>
              <button type="button" className={btnGhost} onClick={() => void open(r.id)}>{t("finreview.open")}</button>
            </li>
          ))}
        </ul>
      )}
      {cur && (
        <div className="mt-3 grid gap-3" data-testid="recon-review-open">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[13px] font-semibold text-ink">{cur.title}</p>
            <div className="flex gap-2">
              <button type="button" className={btnGhost} onClick={() => { setCur(null); void loadList(); }}>{t("finreview.back")}</button>
              <button type="button" className={btnGhost} disabled={busy} onClick={() => void download()}>{t("finreview.export")}</button>
            </div>
          </div>
          <p className="text-[12px] text-ink2" data-testid="recon-totals">
            {t("finreview.totals", { a: cur.label_a, sa: money(cur.totals.sum_a), b: cur.label_b, sb: money(cur.totals.sum_b), d: money(cur.totals.pending_difference) })}
            {!cur.totals.parts_add_up && <span className="ml-1 font-semibold text-red-600">{t("finreview.noadd")}</span>}
          </p>
          <div>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-[13px] font-semibold text-ink">{t("finreview.suggested", { n: cur.suggested.length })}</p>
              {cur.suggested.length > 0 && (
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={btnGhost} onClick={() => setChoices(setAll(easyPairs(cur.suggested), "confirm"))}>{t("finreview.easy", { n: easyPairs(cur.suggested).length })}</button>
                  <button type="button" className={btnGhost} onClick={() => setChoices(setAll(cur.suggested, "confirm"))}>{t("finreview.allConfirm")}</button>
                  <button type="button" className={btnGhost} onClick={() => setChoices(setAll(cur.suggested, "reject"))}>{t("finreview.allReject")}</button>
                  <button type="button" className={btnGhost} onClick={() => setChoices({})}>{t("finreview.clear")}</button>
                </div>
              )}
            </div>
            {cur.suggested.length === 0 && <p className="mt-2 text-xs text-muted">{t("finreview.noSuggested")}</p>}
            <ul className="mt-2 grid gap-2">
              {cur.suggested.map((p: ReviewPair) => (
                <li key={p.id} className="rounded-lg border border-line p-3" data-testid="suggestion">
                  <div className="grid gap-2 sm:grid-cols-2"><Side label={cur.label_a} items={p.a} /><Side label={cur.label_b} items={p.b} /></div>
                  <p className="mt-1 text-[12px] text-muted">{pairWhy(p, t)}</p>
                  <div className="mt-2 flex gap-2" role="group" aria-label={t("finreview.decide")}>
                    <button type="button" aria-pressed={choices[p.id] === "confirm"} className={choices[p.id] === "confirm" ? btnPrimary : btnGhost} onClick={() => pick(p.id, "confirm")}>{t("finreview.confirm")}</button>
                    <button type="button" aria-pressed={choices[p.id] === "reject"} className={choices[p.id] === "reject" ? btnPrimary : btnGhost} onClick={() => pick(p.id, "reject")}>{t("finreview.reject")}</button>
                  </div>
                </li>
              ))}
            </ul>
            {cur.suggested.length > 0 && <button type="button" className={`${btnPrimary} mt-3`} disabled={busy || decidedCount(choices) === 0} onClick={() => void apply()}>{t("finreview.apply", { n: decidedCount(choices) })}</button>}
          </div>
          {(cur.unmatched_a.length > 0 || cur.unmatched_b.length > 0) && (
            <details className="text-[12px]">
              <summary className="cursor-pointer font-semibold text-ink">{t("finreview.unmatched", { n: cur.unmatched_a.length + cur.unmatched_b.length })}</summary>
              <ul className="mt-2 grid gap-1">
                {[...cur.unmatched_a.map((u) => ({ u, l: cur.label_a })), ...cur.unmatched_b.map((u) => ({ u, l: cur.label_b }))].slice(0, 200).map(({ u, l }) => (
                  <li key={l + u.id} className="text-ink2">{l}: {u.date} · {u.text || u.ref || "—"} · <span className="tabular-nums">{money(u.amount)}</span> — {restWhy(u)}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}
    </section>
  );
}
