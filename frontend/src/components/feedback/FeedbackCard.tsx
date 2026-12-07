"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { feedbackApi } from "@/lib/feedbackApi";
import { errKey, pctText, pctTone, reasonKey, type AgentFeedback } from "@/lib/feedbackLogic";
import { Card } from "../ui";

const TONE = { good: "#2f7d55", mixed: "#a8741a", bad: "#b4443c", none: "#6b7280" } as const;

/** Utility of an agent (thumbs of the last 30 days) for the lead of its office and direction. Hidden for anybody else. */
export function FeedbackCard({ id }: { id: string }) {
  const { t, locale } = useT();
  const [data, setData] = useState<AgentFeedback | null>(null);
  const [hidden, setHidden] = useState(false);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState("");
  const load = useCallback(async () => {
    try { setData(await feedbackApi.agent(id)); setHidden(false); } catch (e) {
      const s = (e as { status?: number })?.status;
      setHidden(s === 403 || s === 404 || s === undefined);
    }
  }, [id]);
  useEffect(() => { setData(null); setErr(""); void load(); }, [load]);
  if (hidden || !data) return null;
  const u = data.utility;
  const tone = pctTone(u.useful_pct);
  const convert = async (voteId: string) => {
    setBusy(voteId); setErr("");
    try { await feedbackApi.toCase(id, voteId); await load(); } catch (e) { setErr(errKey(e)); }
    setBusy("");
  };
  return (
    <Card title={t("fb.card.title")}>
      <div data-testid="fb-card">
        {u.votes === 0 ? <p className="text-[11.5px] text-mute">{t("fb.card.empty", { days: data.window_days })}</p> : (
          <>
            <div className="flex items-baseline gap-3">
              <div data-testid="fb-pct" className="text-3xl font-semibold leading-none tracking-tight" style={{ color: TONE[tone] }}>{pctText(u)}</div>
              <div className="text-[11.5px] text-ink2">
                <div>{t("fb.card.votes", { n: u.votes, up: u.up, down: u.down })}</div>
                <div className="text-mute">{t("fb.card.window", { days: data.window_days })}</div>
              </div>
            </div>
            {u.reasons.length > 0 && (
              <p className="mt-2 text-[11.5px] text-ink2">
                <span className="font-semibold">{t("fb.card.reasons")}</span>{" "}
                {u.reasons.map((r) => `${t(reasonKey(r.reason))} (${r.count})`).join(" · ")}
              </p>
            )}
          </>
        )}
        {data.items.length > 0 && (
          <ul className="mt-3 space-y-1.5" aria-label={t("fb.card.comments")}>
            {data.items.map((i) => (
              <li key={i.id} className="rounded-lg border border-line p-2 text-[11.5px]">
                <div className="flex items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="font-medium text-ink">{i.reason ? t(reasonKey(i.reason)) : t("fb.card.noReason")}
                      <span className="ml-2 font-normal text-mute">{new Date(i.created_at).toLocaleDateString(locale, { dateStyle: "medium" })}</span></div>
                    {i.comment && <p className="mt-0.5 break-words text-ink2">{i.comment}</p>}
                  </div>
                  {i.case_id ? <span className="shrink-0 text-[10.5px] font-semibold text-[#2f7d55]">{t("fb.card.converted")}</span>
                    : i.convertible && (
                      <button type="button" disabled={busy === i.id} onClick={() => void convert(i.id)} data-testid="fb-convert"
                        className="min-h-[32px] shrink-0 rounded-lg border border-line-strong px-2 text-[11.5px] font-semibold text-accent hover:border-accent disabled:opacity-50">{t("fb.card.convert")}</button>
                    )}
                </div>
              </li>
            ))}
          </ul>
        )}
        {err && <div role="alert" className="mt-1 text-[11px] text-err">{t(err)}</div>}
      </div>
    </Card>
  );
}
