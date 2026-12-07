"use client";
import { useEffect, useState } from "react";
import { create } from "zustand";
import { useT } from "@/lib/i18n";
import { feedbackApi } from "@/lib/feedbackApi";
import { REASONS, MAX_COMMENT, cleanComment, clickAction, errKey, type MyVote, type VoteReason, type VoteValue } from "@/lib/feedbackLogic";

/** My votes per conversation (loaded once, on the first answer shown); each vote by message id. */
interface VotesState {
  byConv: Record<string, Record<string, MyVote>>;
  loading: Set<string>;
  load: (conv: string) => void;
  set: (conv: string, v: MyVote | { message_id: string; value: null }) => void;
}
const useVotes = create<VotesState>((set, get) => ({
  byConv: {},
  loading: new Set(),
  load: (conv) => {
    if (get().byConv[conv] || get().loading.has(conv)) return;
    get().loading.add(conv);
    feedbackApi.mine(conv)
      .then((list) => set((s) => ({ byConv: { ...s.byConv, [conv]: Object.fromEntries(list.map((v) => [v.message_id, v])) } })))
      .catch(() => set((s) => ({ byConv: { ...s.byConv, [conv]: {} } })))
      .finally(() => get().loading.delete(conv));
  },
  set: (conv, v) => set((s) => {
    const cur = { ...(s.byConv[conv] ?? {}) };
    if (v.value === null) delete cur[v.message_id]; else cur[v.message_id] = v as MyVote;
    return { byConv: { ...s.byConv, [conv]: cur } };
  }),
}));

function Thumb({ down, filled }: { down?: boolean; filled: boolean }) {
  return (
    <svg aria-hidden width="14" height="14" viewBox="0 0 24 24" fill={filled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" style={down ? { transform: "rotate(180deg)" } : undefined}>
      <path d="M7 11v9H4a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h3Zm0 0 4-8a2.5 2.5 0 0 1 2.5 2.5V9H19a2 2 0 0 1 2 2.3l-1.2 7A2 2 0 0 1 17.8 20H7" />
    </svg>
  );
}

/** Thumb up / down on an answer of an agent: discreet (shown on hover, focus or touch), one vote per person, changeable and removable. */
export function MessageFeedback({ conv, id }: { conv: string; id: string }) {
  const { t } = useT();
  const mine = useVotes((s) => s.byConv[conv]?.[id]);
  const load = useVotes((s) => s.load);
  const put = useVotes((s) => s.set);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState<VoteReason | "">("");
  const [comment, setComment] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { load(conv); }, [conv, load]);

  const save = async (value: VoteValue, why = "", text = "") => {
    setBusy(true); setErr("");
    try {
      await feedbackApi.vote(conv, id, value, why, text);
      put(conv, { message_id: id, value, reason: why as VoteReason | "", comment: text });
      setAsking(false);
    } catch (e) { setErr(errKey(e)); }
    setBusy(false);
  };
  const click = async (value: VoteValue) => {
    if (clickAction(mine?.value, value) === "remove") {
      setBusy(true); setErr("");
      try { await feedbackApi.remove(conv, id); put(conv, { message_id: id, value: null }); setAsking(false); } catch (e) { setErr(errKey(e)); }
      setBusy(false);
      return;
    }
    if (value === "up") { await save("up"); return; }
    await save("down"); // the thumb counts at once; the reason is optional
    setReason(""); setComment(""); setAsking(true);
  };
  const btn = (v: VoteValue) => {
    const on = mine?.value === v;
    return (
      <button type="button" data-testid={`fb-${v}`} aria-pressed={on} disabled={busy} onClick={() => void click(v)}
        aria-label={t(v === "up" ? "fb.up" : "fb.down")} title={t(v === "up" ? "fb.up" : "fb.down")}
        className={`flex h-8 w-8 items-center justify-center rounded-md transition hover:bg-panel2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent sm:h-6 sm:w-6 ${on ? "text-accent" : "text-mute hover:text-ink"}`}>
        <Thumb down={v === "down"} filled={on} />
      </button>
    );
  };
  const revealed = !!mine || asking;
  return (
    <div data-testid="fb" className="mt-0.5">
      <div role="group" aria-label={t("fb.group")}
        className={`flex items-center gap-0.5 transition-opacity focus-within:opacity-100 [@media(hover:none)]:opacity-100 ${revealed ? "opacity-100" : "opacity-0 group-hover:opacity-100"}`}>
        {btn("up")}{btn("down")}
        {mine && !asking && <span className="ml-1 text-[10.5px] text-mute" role="status">{t("fb.thanks")}</span>}
        {mine?.value === "down" && !asking && (
          <button type="button" onClick={() => { setReason((mine.reason as VoteReason) || ""); setComment(mine.comment || ""); setAsking(true); }}
            className="ml-1 text-[10.5px] font-medium text-accent hover:underline">{t("fb.why.edit")}</button>
        )}
      </div>
      {asking && (
        <div data-testid="fb-why" className="mt-1 max-w-[320px] rounded-[10px] border border-line bg-panel p-2 text-[11.5px]">
          <div id={`fb-why-${id}`} className="font-semibold text-ink2">{t("fb.why.title")}</div>
          <div role="radiogroup" aria-labelledby={`fb-why-${id}`} className="mt-1 flex flex-wrap gap-1">
            {REASONS.map((r) => (
              <button key={r} type="button" role="radio" aria-checked={reason === r} onClick={() => setReason(reason === r ? "" : r)}
                className={`min-h-[32px] rounded-full border px-2.5 text-[11.5px] ${reason === r ? "border-accent bg-accent-soft font-semibold text-accent" : "border-line-strong text-ink2 hover:border-accent"}`}>
                {t(`fb.reason.${r}`)}
              </button>
            ))}
          </div>
          <input value={comment} maxLength={MAX_COMMENT} onChange={(e) => setComment(e.target.value)} aria-label={t("fb.comment")} placeholder={t("fb.comment")}
            className="mt-1.5 w-full rounded-lg border border-line bg-panel2 px-2 py-1.5 text-base text-ink sm:text-[12px]" />
          <div className="mt-1.5 flex items-center gap-2">
            <button type="button" disabled={busy} onClick={() => void save("down", reason, cleanComment(comment))}
              className="min-h-[32px] rounded-lg bg-accent px-3 text-[12px] font-semibold text-white disabled:opacity-50">{t("fb.send")}</button>
            <button type="button" onClick={() => setAsking(false)} className="min-h-[32px] px-2 text-[12px] font-medium text-mute hover:text-ink">{t("fb.skip")}</button>
          </div>
        </div>
      )}
      {err && <div role="alert" className="mt-0.5 text-[10.5px] text-err">{t(err)}</div>}
    </div>
  );
}
