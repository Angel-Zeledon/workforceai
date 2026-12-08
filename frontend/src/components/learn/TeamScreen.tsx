"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useT } from "@/lib/i18n";
import { academyApi } from "@/lib/capacitacion/api";
import { loadAllRutas } from "@/lib/capacitacion/content";
import { flattenUnits, trainingCounts } from "@/lib/capacitacion/logic";
import { useLearnAuth } from "@/lib/capacitacion/store";
import { RUTA_IDS, type RutaId, type TeamRow } from "@/lib/capacitacion/types";
import { ErrorBox, LearnShell, SignInCard, Skeleton, btnGhost, btnPrimary, fmtDate } from "./LearnShell";
import { Icon } from "../icons";

/** «Mi equipo»: who studied, who passed and who is certified. Owners and admins see the company; a lead, their departments. */
export function TeamScreen() {
  const { t } = useT();
  const { signedIn, loading } = useLearnAuth();
  const [rows, setRows] = useState<TeamRow[] | null>(null);
  const [totals, setTotals] = useState<Partial<Record<RutaId, number>>>({});
  const [error, setError] = useState<unknown>(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [busyTraining, setBusyTraining] = useState(false);

  const load = useCallback(() => {
    setError(null);
    academyApi.team().then(setRows).catch((e) => { setRows(null); setError(e); });
  }, []);
  useEffect(() => { if (signedIn) load(); }, [signedIn, load]);
  useEffect(() => { void loadAllRutas().then((all) => setTotals(Object.fromEntries(RUTA_IDS.map((id) => [id, all[id] ? flattenUnits(all[id]!).length : 0])))); }, []);

  const shown = useMemo(() => {
    const s = q.trim().toLowerCase();
    return (rows ?? []).filter((r) => !s || `${r.name} ${r.email} ${r.offices.join(" ")}`.toLowerCase().includes(s));
  }, [rows, q]);

  const save = async (get: () => Promise<Blob>, name: string, setFlag: (b: boolean) => void) => {
    setFlag(true);
    try {
      const blob = await get();
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch (e) { setError(e); } finally { setFlag(false); }
  };
  const download = () => save(() => academyApi.teamCsv(), "capacitacion-equipo.csv", setBusy);
  const downloadTraining = () => save(() => academyApi.trainingCsv(), "formacion-por-departamento.csv", setBusyTraining);
  const counts = useMemo(() => trainingCounts(rows ?? []), [rows]);

  const forbidden = (error as { status?: number } | null)?.status === 403;
  return (
    <LearnShell width="max-w-5xl">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div><h1 className="text-[26px] font-semibold tracking-tight" data-testid="team-title">{t("learn.nav.team")}</h1><p className="mt-1.5 max-w-2xl text-[14.5px] text-ink2">{t("learn.team.lead")}</p></div>
        {rows && rows.length > 0 && (
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => void downloadTraining()} disabled={busyTraining} className={btnPrimary} data-testid="team-training-csv"><Icon name="doc" size={15} />{busyTraining ? t("learn.team.downloading") : t("acad2.team.csv")}</button>
            <button type="button" onClick={() => void download()} disabled={busy} className={btnGhost} data-testid="team-csv"><Icon name="doc" size={15} />{busy ? t("learn.team.downloading") : t("learn.team.csv")}</button>
          </div>
        )}
      </div>

      {loading ? <div className="mt-6"><Skeleton /></div>
        : !signedIn ? <div className="mt-6"><SignInCard title={t("learn.team.signin.title")} body={t("learn.team.signin.body")} /></div>
        : forbidden ? <p data-testid="team-forbidden" className="mt-6 rounded-[10px] border border-line bg-panel2 p-5 text-[14px] text-ink2">{t("learn.team.forbidden")}</p>
        : error ? <div className="mt-6"><ErrorBox error={error} onRetry={load} /></div>
        : rows === null ? <div className="mt-6"><Skeleton /></div>
        : rows.length === 0 ? <p className="mt-6 rounded-[10px] border border-line bg-panel2 p-5 text-[14px] text-ink2">{t("learn.team.empty")}</p>
        : (
          <>
            <p data-testid="team-training-counts" className="mt-5 text-[13.5px] text-ink2">{t("acad2.team.counts", { done: counts.completed, review: counts.review, none: counts.none })}</p>
            <div className="mt-3"><label className="sr-only" htmlFor="team-q">{t("learn.team.search")}</label>
              <input id="team-q" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("learn.team.search")} className="min-h-11 w-full rounded-md border border-line-strong bg-panel px-3 text-[14px] outline-none focus:border-accent sm:max-w-xs" /></div>
            <div className="mt-4 overflow-x-auto rounded-[10px] border border-line">
              <table className="w-full min-w-[820px] border-collapse text-left text-[13.5px]" data-testid="team-table">
                <thead className="bg-panel2 text-[12px] font-semibold text-ink2">
                  <tr><th className="px-3 py-2.5">{t("learn.team.col.person")}</th><th className="px-3 py-2.5">{t("learn.team.col.offices")}</th>
                    {RUTA_IDS.map((id) => <th key={id} className="px-3 py-2.5">{t(`learn.route.${id}.short`)}</th>)}
                    <th className="px-3 py-2.5">{t("acad2.team.col.training")}</th><th className="px-3 py-2.5">{t("learn.team.col.certs")}</th><th className="px-3 py-2.5">{t("learn.team.col.last")}</th></tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {shown.map((r) => (
                    <tr key={r.user_id} data-testid="team-row" className="align-top">
                      <td className="px-3 py-3"><b className="block font-medium text-ink">{r.name}</b><span className="block text-[12px] text-mute">{r.email}</span></td>
                      <td className="px-3 py-3 text-ink2">{r.offices.join(", ") || "—"}</td>
                      {RUTA_IDS.map((id) => <td key={id} className="whitespace-nowrap px-3 py-3 text-ink2">{totals[id] ? t("learn.team.units", { n: r.progress[id] ?? 0, total: totals[id] ?? 0 }) : (r.progress[id] ?? 0)}</td>)}
                      <td className="px-3 py-3" data-testid="team-training">{r.training?.status === "completed" ? <span className="inline-block rounded-full bg-ok/10 px-2 py-0.5 text-[11.5px] font-medium text-ok">{t("acad2.done.title")} · {fmtDate(r.training.completed_at)}</span> : r.training?.status === "review" ? <span className="text-[12.5px] text-warn">{t("acad2.review.badge")}</span> : <span className="text-mute">{t("acad2.team.none")}</span>}</td>
                      <td className="px-3 py-3">{r.certs.length ? r.certs.map((c) => <span key={c.code} className="mb-1 mr-1 inline-block rounded-full bg-ok/10 px-2 py-0.5 text-[11.5px] font-medium text-ok">{t(`learn.route.${c.cert}.short`)} · {fmtDate(c.issued_at)}</span>) : <span className="text-mute">—</span>}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-ink2">{fmtDate(r.last_attempt) || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {shown.length === 0 && <p className="mt-3 text-[13.5px] text-mute">{t("learn.team.none")}</p>}
          </>
        )}
      <p className="mt-6"><Link href="/capacitacion" className={btnGhost}>{t("learn.back.home")}</Link></p>
    </LearnShell>
  );
}
