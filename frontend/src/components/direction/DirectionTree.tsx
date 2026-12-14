"use client";
import { countsLine } from "@/lib/counts";
import { useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { fmtUsd } from "@/lib/i18n-core";
import { branchIds, buildTree, leadsLine, nodeTotals, visibleNodes, type DirectionRow, type TreeNode } from "@/lib/directionLogic";
import { destinations } from "@/lib/branchLogic";
import { Btn } from "../ui";
import { MoveBranchDialog } from "./MoveBranchDialog";
import { ArchiveBranchDialog } from "./ArchiveBranchDialog";
import { CeilingDialog } from "./CeilingDialog";
import { SplitDialog } from "./SplitDialog";
import { ClosedBranches } from "./ClosedBranches";
import { OfficeStopButton, useOfficeStops } from "./OfficeStopControl";
import type { OfficeStopList } from "@/lib/officeStopLogic";

/**
 * The departments as a tree (department › subdepartment › …). Each line shows the totals of its whole branch; a branch
 * folds and unfolds. «Mover» opens the preview of what the move changes and asks for confirmation.
 */
export function DirectionTree({ rows, onEnter, onChanged, onTrace }: { rows: DirectionRow[]; onEnter: (r: DirectionRow) => void; onChanged: () => void; onTrace?: (r: DirectionRow) => void }) {
  const { t } = useT();
  const roots = useMemo(() => buildTree(rows), [rows]);
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const [moving, setMoving] = useState<DirectionRow | null>(null);
  const [dlg, setDlg] = useState<{ kind: "archive" | "ceiling" | "split"; row: DirectionRow } | null>(null);
  const [closedVersion, setClosedVersion] = useState(0);
  const nodes = useMemo(() => visibleNodes(roots, collapsed), [roots, collapsed]);
  const general = rows.find((r) => r.general);
  const [stops, setStops] = useOfficeStops();

  const toggle = (id: string) => setCollapsed((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const setAll = (fold: boolean) => setCollapsed(fold ? new Set(rows.filter((r) => (r.children?.length ?? 0) > 0).map((r) => r.id)) : new Set());

  return (
    <div data-testid="direction-tree">
      <div className="mb-2 flex gap-2">
        <Btn data-testid="direction-tree-expand" onClick={() => setAll(false)}>{t("branch.tree.expand")}</Btn>
        <Btn data-testid="direction-tree-collapse" onClick={() => setAll(true)}>{t("branch.tree.collapse")}</Btn>
      </div>
      <ul role="tree" className="divide-y divide-line overflow-hidden rounded-[10px] border border-line bg-panel">
        {nodes.map((n) => (
          <Line key={n.row.id} n={n} open={!collapsed.has(n.row.id)} onToggle={() => toggle(n.row.id)} onEnter={() => onEnter(n.row)} stop={<OfficeStopButton officeId={n.row.id} name={n.row.general ? t("offices.general") : n.row.name} general={n.row.general} rows={rows} list={stops} onList={setStops} />} onTrace={onTrace ? () => onTrace(n.row) : undefined} onMove={n.row.general ? undefined : () => setMoving(n.row)}
            onArchive={n.row.general ? undefined : () => setDlg({ kind: "archive", row: n.row })} onCeiling={n.row.general ? undefined : () => setDlg({ kind: "ceiling", row: n.row })}
            onSplit={n.row.children?.length ? () => setDlg({ kind: "split", row: n.row }) : undefined} />
        ))}
      </ul>
      <ClosedBranches places={rows} version={closedVersion} onRestored={onChanged} />
      {dlg?.kind === "archive" && <ArchiveBranchDialog row={dlg.row} onClose={() => setDlg(null)} onDone={() => { setDlg(null); setClosedVersion((v) => v + 1); onChanged(); }} />}
      {dlg?.kind === "ceiling" && <CeilingDialog row={dlg.row} onClose={() => setDlg(null)} onDone={() => { setDlg(null); onChanged(); }} />}
      {dlg?.kind === "split" && <SplitDialog row={dlg.row} onClose={() => setDlg(null)} onDone={() => { setDlg(null); onChanged(); }} />}
      {moving && (
        <MoveBranchDialog row={moving} fromParent={moving.parent_id || general?.id || ""} onClose={() => setMoving(null)}
          places={destinations(rows, branchIds(roots, moving.id), moving.parent_id || general?.id || "")}
          onMoved={() => { setMoving(null); onChanged(); }} />
      )}
    </div>
  );
}

function Line({ n, open, onToggle, onEnter, stop, onTrace, onMove, onArchive, onCeiling, onSplit }: {
  n: TreeNode; open: boolean; onToggle: () => void; onEnter: () => void; stop?: React.ReactNode; onTrace?: () => void; onMove?: () => void; onArchive?: () => void; onCeiling?: () => void; onSplit?: () => void;
}) {
  const { t } = useT();
  const r = n.row;
  const total = nodeTotals(r);
  const hasKids = n.children.length > 0;
  const name = r.general ? t("offices.general") : r.name;
  return (
    <li role="treeitem" aria-selected={false} aria-level={n.level + 1} aria-expanded={hasKids ? open : undefined} data-testid={`direction-node-${r.id}`}
      className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2" style={{ paddingLeft: `${12 + Math.min(n.level, 8) * 20}px` }}>
      <button type="button" aria-label={t(open ? "branch.tree.fold" : "branch.tree.unfold", { name })} disabled={!hasKids} onClick={onToggle}
        className={`h-7 w-7 shrink-0 rounded-[8px] text-[13px] ${hasKids ? "text-ink2 hover:bg-panel2" : "invisible"}`}>{open ? "▾" : "▸"}</button>
      <span className="min-w-0 flex-1 truncate text-[14px] font-semibold text-ink">{name}
        {r.needs_attention && <span className="ml-2 rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent">{t("branch.tree.waiting", { n: total.pending_approvals })}</span>}
      </span>
      {leadsLine(r) && <span className="hidden text-[12px] text-mute md:inline">{t(r.leads.length > 1 ? "dir.leads.many" : "dir.leads.one", { names: leadsLine(r) })}</span>}
      <span data-testid={`direction-node-totals-${r.id}`} className="text-[12.5px] text-mute">
        {[countsLine(t, [["departments", total.departments], ["people", total.people], ["agents", total.agents]]), t("branch.tree.spent", { spent: fmtUsd(total.spent_month_usd) })].join(" · ")}
      </span>
      <span className="flex gap-2">
        <Btn data-testid={`direction-node-enter-${r.id}`} onClick={onEnter}>{t("dir.enter")}</Btn>
        {stop}
        {onTrace && <Btn data-testid={`direction-node-trace-${r.id}`} onClick={onTrace}>{t("co.row.trace")}</Btn>}
        {onMove && <Btn data-testid={`direction-node-move-${r.id}`} onClick={onMove}>{t("branch.move.button")}</Btn>}
        {onCeiling && <Btn data-testid={`direction-node-ceiling-${r.id}`} onClick={onCeiling}>{t("branch.ce.button")}</Btn>}
        {onSplit && <Btn data-testid={`direction-node-split-${r.id}`} onClick={onSplit}>{t("branch.sp.button")}</Btn>}
        {onArchive && <Btn data-testid={`direction-node-archive-${r.id}`} kind="danger" onClick={onArchive}>{t("branch.ar.button")}</Btn>}
      </span>
    </li>
  );
}
