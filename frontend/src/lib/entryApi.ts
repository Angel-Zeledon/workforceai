import { call } from "./api";
import { normalizeRoute, type EntryAgent, type EntryRoute } from "./entryLogic";

/** The single entry of the employee chat. Contract: backend/internal/api/entry_route.go. */
export const entryApi = {
  /** The agents the person may use, with their department (the pin menu and the labels of the question). */
  agents: async (): Promise<EntryAgent[]> => normalizeRoute({ action: "none", ...(await call<Record<string, unknown>>("GET", "/me/entry/agents")) }).agents,
  route: async (b: { text: string; pinned?: string; current?: string; choice?: string }): Promise<EntryRoute> =>
    normalizeRoute(await call<unknown>("POST", "/me/entry/route", b)),
};
