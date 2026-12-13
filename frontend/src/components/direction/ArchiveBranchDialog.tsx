"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { branchApi } from "@/lib/branchApi";
import { archiveLines, blockerLine, daysLeft, type ArchivePreview } from "@/lib/branchLogic";
import type { DirectionRow } from "@/lib/directionLogic";
import { Btn, Loading } from "../ui";
import { BranchModal } from "./BranchModal";

/**
 * Closes a branch (the department and everything under it). Nothing is deleted: it can be restored for 30 days. The person
 * reads what closing does, and whatever blocks it (agents or people still inside, approvals waiting, a legal hold), and
 * confirms that preview; if the tree changed meanwhile the server refuses the old confirmation and the new one is shown.
 */
export function ArchiveBranchDialog({ row, onClose, onDone }: { row: DirectionRow; onClose: () => void; onDone: () => void }) {
  const { t } = useT();
  const [pv, setPv] = useState<ArchivePreview | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const [changed, setChanged] = useState(false);

  const load = async (again: boolean) => {
    try { setPv(await branchApi.archivePreview(row.id)); setChanged(again); setErr(null); } catch (e) { setErr(e); }
  };
  useEffect(() => { void load(false); }, [row.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const confirm = async () => {
    if (!pv) return;
    setBusy(true);
    try { await branchApi.archive(row.id, pv.token); onDone(); } catch (e) {
      if (e && typeof e === "object" && (e as { code?: unknown }).code === "tree_changed") await load(true); else setErr(e);
    } finally { setBusy(false); }
  };

  const blocked = !pv || pv.blockers.length > 0;
  return (
    <BranchModal title={t("branch.ar.title", { name: row.name })} testid="branch-archive-dialog" err={err} onClose={onClose}
      actions={<Btn data-testid="branch-archive-confirm" kind="danger" disabled={busy || blocked} onClick={() => void confirm()}>{t("branch.ar.confirm")}</Btn>}>
      {!pv && err == null && <Loading rows={2} />}
      {pv && (
        <div data-testid="branch-archive-preview" className="space-y-2">
          {changed && <p role="status" className="rounded-[10px] bg-accent-soft px-3 py-2 text-[13px] text-accent">{t("branch.move.changed")}</p>}
          <ul className="space-y-1.5">{archiveLines(pv).map((l, i) => <li key={i}>{t(l.key, l.vars)}</li>)}</ul>
          <p className="text-[13px] text-ink2">{t("branch.ar.until", { days: Math.max(daysLeft(pv.recover_until, Date.now()), 1) })}</p>
          {pv.blockers.length > 0 && (
            <ul role="alert" className="space-y-1 rounded-[10px] border border-err/25 bg-err/5 px-3 py-2 text-[13px] text-ink2">
              {pv.blockers.map((b, i) => { const l = blockerLine(b); return <li key={i}>{t(l.key, l.vars)}</li>; })}
            </ul>
          )}
        </div>
      )}
    </BranchModal>
  );
}
