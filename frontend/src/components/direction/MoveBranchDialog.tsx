"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { branchApi } from "@/lib/branchApi";
import { blockerLine, branchErrorKey, canConfirmMove, isTreeChanged, previewFromError, previewLines, type MovePreview } from "@/lib/branchLogic";
import type { DirectionRow } from "@/lib/directionLogic";
import { Btn } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/** General is the top of the tree: moving "under General" is the first level, which the server calls an empty parent. */
const TOP = "__top";
const parentArg = (d: string): string => (d === TOP ? "" : d);

/**
 * Moves a branch (a department and everything under it) under another one. It first says what changes (people, agents,
 * rules, limits, budgets, approvals in flight, which of them get stricter or looser) and only moves after the person has
 * confirmed that preview. If the tree changed while they read, the server refuses the old confirmation: the new preview is
 * shown and they confirm again.
 */
export function MoveBranchDialog({ row, places, fromParent, onClose, onMoved }: {
  row: DirectionRow; places: DirectionRow[]; fromParent: string; onClose: () => void; onMoved: () => void;
}) {
  const { t } = useT();
  const [dest, setDest] = useState("");
  const [seenFor, setSeenFor] = useState<string | null>(null);
  const [preview, setPreview] = useState<MovePreview | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [changed, setChanged] = useState(false);

  useEffect(() => { setPreview(null); setSeenFor(null); setChanged(false); }, [dest]);

  const look = async () => {
    setBusy(true); setErr(null);
    try { setPreview(await branchApi.movePreview(row.id, parentArg(dest))); setSeenFor(dest); } catch (e) { setErr(e); } finally { setBusy(false); }
  };
  const confirm = async () => {
    if (!preview) return;
    setBusy(true); setErr(null);
    try { await branchApi.move(row.id, parentArg(dest), preview.token); onMoved(); } catch (e) {
      const fresh = isTreeChanged(e) ? previewFromError(e) : null;
      if (fresh) { setPreview(fresh); setChanged(true); } else setErr(e);
    } finally { setBusy(false); }
  };

  const errKey = err ? branchErrorKey(err) : null;
  return (
    <div role="dialog" aria-modal="true" aria-label={t("branch.move.title", { name: row.name })} data-testid="branch-move-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4">
      <div className="max-h-[90vh] w-full max-w-lg overflow-y-auto rounded-[10px] border border-line bg-panel p-5 shadow-lg">
        <h2 className="text-[16px] font-semibold text-ink">{t("branch.move.title", { name: row.name })}</h2>
        <p className="mt-1 text-[13px] text-ink2">{t("branch.move.intro")}</p>
        <label className="mt-4 block text-[12.5px] font-medium text-ink2" htmlFor="branch-dest">{t("branch.move.to")}</label>
        <select id="branch-dest" data-testid="branch-move-dest" value={dest} onChange={(e) => setDest(e.target.value)}
          className="mt-1 min-h-10 w-full rounded-[10px] border border-line-strong bg-panel px-3 text-[13.5px] text-ink">
          <option value="">{t("branch.move.pick")}</option>
          {places.map((p) => <option key={p.id} value={p.general ? TOP : p.id}>{p.general ? t("offices.general") : p.path || p.name}</option>)}
        </select>
        {!preview && <div className="mt-3"><Btn data-testid="branch-move-look" kind="primary" disabled={!dest || busy} onClick={() => void look()}>{t("branch.move.look")}</Btn></div>}

        {preview && (
          <div className="mt-4 space-y-2" data-testid="branch-move-preview">
            {changed && <p role="status" className="rounded-[10px] bg-accent-soft px-3 py-2 text-[13px] text-accent">{t("branch.move.changed")}</p>}
            <ul className="space-y-1.5 text-[13.5px] text-ink">
              {previewLines(preview).map((l, i) => <li key={i}>{t(l.key, l.vars)}</li>)}
            </ul>
            {preview.blockers.length > 0 && (
              <ul role="alert" className="space-y-1 rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-[13px] text-ink2">
                {preview.blockers.map((b, i) => { const l = blockerLine(b); return <li key={i}>{t(l.key, l.vars)}</li>; })}
              </ul>
            )}
          </div>
        )}

        {errKey ? <p role="alert" data-testid="branch-move-error" className="mt-3 rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-[13px] text-ink2">{t(errKey)}</p>
          : err != null && <div className="mt-3"><ErrorNote err={err} context={{ fallbackKey: "branch.err.generic" }} /></div>}

        <div className="mt-5 flex justify-end gap-2">
          <Btn onClick={onClose}>{t("branch.cancel")}</Btn>
          {preview && <Btn data-testid="branch-move-confirm" kind="primary" disabled={busy || !canConfirmMove(preview, dest, seenFor ?? "")} onClick={() => void confirm()}>{t("branch.move.confirm")}</Btn>}
        </div>
      </div>
    </div>
  );
}
