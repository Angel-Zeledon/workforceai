"use client";
import { useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { fmtUsd } from "@/lib/i18n-core";
import { branchIds, buildTree, nodeTotals, visibleNodes, type DirectionRow, type TreeNode } from "@/lib/directionLogic";
import { destinations } from "@/lib/branchLogic";
import { Btn } from "../ui";
import { MoveBranchDialog } from "./MoveBranchDialog";

/**
 * The departments as a tree (department › subdepartment › …). Each line shows the totals of its whole branch; a branch
 * folds and unfolds. «Mover» opens the preview of what the move changes and asks for confirmation.
 */
export function DirectionTree({ rows, onEnter, onChanged }: { rows: DirectionRow[]; onEnter: (r: DirectionRow) => void; onChanged: () => void }) {
  const { t } = useT();
  const roots = useMemo(() => buildTree(rows), [rows]);
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const [moving, setMoving] = useState<DirectionRow | null>(null);
  const nodes = useMemo(() => visibleNodes(roots, collapsed), [roots, collapsed]);
  const general = rows.find((r) => r.general);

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
          <Line key={n.row.id} n={n} open={!collapsed.has(n.row.id)} onToggle={() => toggle(n.row.id)} onEnter={() => onEnter(n.row)} onMove={n.row.general ? undefined : () => setMoving(n.row)} />
        ))}
      </ul>
      {moving && (
        <MoveBranchDialog row={moving} fromParent={moving.parent_id || general?.id || ""} onClose={() => setMoving(null)}
          places={destinations(rows, branchIds(roots, moving.id), moving.parent_id || general?.id || "")}
          onMoved={() => { setMoving(null); onChanged(); }} />
      )}
    </div>
  );
}

function Line({ n, open, onToggle, onEnter, onMove }: { n: TreeNode; open: boolean; onToggle: () => void; onEnter: () => void; onMove?: () => void }) {
  const { t } = useT();
  const r = n.row;
  const total = nodeTotals(r);
  const hasKids = n.children.length > 0;
  const name = r.general ? t("offices.general") : r.name;
  return (
    <li role="treeitem" aria-level={n.level + 1} aria-expanded={hasKids ? open : undefined} data-testid={`direction-node-${r.id}`}
      className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2" style={{ paddingLeft: `${12 + Math.min(n.level, 8) * 20}px` }}>
      <button type="button" aria-label={t(open ? "branch.tree.fold" : "branch.tree.unfold", { name })} disabled={!hasKids} onClick={onToggle}
        className={`h-7 w-7 shrink-0 rounded-[8px] text-[13px] ${hasKids ? "text-ink2 hover:bg-panel2" : "invisible"}`}>{open ? "▾" : "▸"}</button>
      <span className="min-w-0 flex-1 truncate text-[14px] font-semibold text-ink">{name}
        {r.needs_attention && <span className="ml-2 rounded-full bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent">{t("branch.tree.waiting", { n: total.pending_approvals })}</span>}
      </span>
      <span data-testid={`direction-node-totals-${r.id}`} className="text-[12.5px] text-mute">
        {t("branch.tree.totals", { departments: total.departments, people: total.people, agents: total.agents, spent: fmtUsd(total.spent_month_usd) })}
      </span>
      <span className="flex gap-2">
        <Btn data-testid={`direction-node-enter-${r.id}`} onClick={onEnter}>{t("dir.enter")}</Btn>
        {onMove && <Btn data-testid={`direction-node-move-${r.id}`} onClick={onMove}>{t("branch.move.button")}</Btn>}
      </span>
    </li>
  );
}
