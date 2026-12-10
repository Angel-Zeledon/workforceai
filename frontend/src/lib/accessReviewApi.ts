import { MOCK } from "./config";
import { call } from "./api";
import { download } from "../components/admin/governanceApi";
import { formBody, type ArDetail, type ArForm, type ArItem, type ArList, type ArMine } from "./accessReviewLogic";

/** «Revisiones de acceso». Contract: backend/internal/api/access_reviews.go. The server decides who may do what. */

export const accessReviewApi = {
  list: async (): Promise<ArList> => (MOCK ? { campaigns: [], can_manage: true, can_export: true } : call<ArList>("GET", "/access-reviews")),
  mine: async (): Promise<ArMine[]> => (MOCK ? [] : (await call<{ campaigns: ArMine[] }>("GET", "/access-reviews/mine")).campaigns ?? []),
  detail: async (id: string): Promise<ArDetail> => call<ArDetail>("GET", `/access-reviews/${encodeURIComponent(id)}`),
  items: async (id: string): Promise<{ items: ArItem[]; names?: Record<string, string> }> => call("GET", `/access-reviews/${encodeURIComponent(id)}/items`),
  start: async (f: ArForm) => call("POST", "/access-reviews", formBody(f)),
  decide: async (item: string, decision: "certify" | "revoke", comment: string): Promise<ArItem> =>
    call<ArItem>("POST", `/access-reviews/items/${encodeURIComponent(item)}/decision`, { decision, comment }),
  reassign: async (item: string, reviewer: string): Promise<ArItem> =>
    call<ArItem>("POST", `/access-reviews/items/${encodeURIComponent(item)}/reassign`, { reviewer_id: reviewer }),
  close: async (id: string) => call("POST", `/access-reviews/${encodeURIComponent(id)}/close`),
  exportCsv: async (id: string): Promise<void> => { await download(`/access-reviews/${encodeURIComponent(id)}/export?format=csv`, `revision-accesos-${id}.csv`); },
  exportJson: async (id: string): Promise<void> => { await download(`/access-reviews/${encodeURIComponent(id)}/export?format=json`, `revision-accesos-${id}.json`); },
};
