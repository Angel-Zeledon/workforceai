import { call } from "./api";
import type { ArchivePreview, CeilingResult, CeilingView, ClosedBranch, MovePreview, SplitView } from "./branchLogic";

const enc = encodeURIComponent;

/** Contract: backend/internal/api/office_branch.go. Every write that changes the tree takes the token of its preview. */
export const branchApi = {
  movePreview: (id: string, parent_id: string) => call<MovePreview>("POST", `/offices/${enc(id)}/move/preview`, { parent_id }),
  move: (id: string, parent_id: string, confirm_token: string) => call<unknown>("POST", `/offices/${enc(id)}/move`, { parent_id, confirm_token }),
  archivePreview: (id: string) => call<ArchivePreview>("POST", `/offices/${enc(id)}/archive/preview`, {}),
  archive: (id: string, confirm_token: string) => call<unknown>("POST", `/offices/${enc(id)}/archive`, { confirm_token }),
  closed: () => call<{ closed: ClosedBranch[] }>("GET", "/offices/closed"),
  restore: (id: string, parent_id?: string) => call<unknown>("POST", `/offices/${enc(id)}/restore`, parent_id === undefined ? {} : { parent_id }),
  ceiling: (id: string) => call<CeilingView>("GET", `/offices/${enc(id)}/autonomy-ceiling`),
  setCeiling: (id: string, level: string, dry_run = false) => call<CeilingResult>("PUT", `/offices/${enc(id)}/autonomy-ceiling`, { level, dry_run }),
  split: (id: string) => call<SplitView>("GET", `/offices/${enc(id)}/budget-split`),
  setSplit: (id: string, shares: { child_id: string; pct: number }[], dry_run = false) => call<SplitView>("PUT", `/offices/${enc(id)}/budget-split`, { shares, dry_run }),
};
