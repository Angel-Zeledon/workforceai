import { MOCK } from "./config";
import { call } from "./api";

/** «Mis conexiones»: the accounts a person signs in with themselves to connections that take personal accounts (MCP servers
 *  and custom APIs that log in with OAuth). Contract: backend/internal/api/connections.go (/connections/me). The tokens
 *  never reach the browser. */
import type { CredMode } from "./myConnectionsLogic";
export type { CredMode } from "./myConnectionsLogic";
export { credModeOf, returnState } from "./myConnectionsLogic";
export interface PersonalOffer { connection_id: string; label: string; provider: string; mode: CredMode; connected: boolean; required: boolean }

let mock: PersonalOffer[] = [];

export const myConnectionsApi = {
  list: async (): Promise<PersonalOffer[]> => (MOCK ? mock.map((o) => ({ ...o })) : (await call<{ connections: PersonalOffer[] }>("GET", "/connections/me")).connections ?? []),
  /** The address of the consent screen of the company's system; the browser goes there and comes back to the app. */
  start: async (id: string): Promise<string> => (MOCK ? "" : (await call<{ auth_url: string }>("POST", `/connections/${id}/me/start`, {})).auth_url),
  disconnect: async (id: string): Promise<PersonalOffer[]> => {
    if (MOCK) { mock = mock.map((o) => (o.connection_id === id ? { ...o, connected: false } : o)); return mock.map((o) => ({ ...o })); }
    return (await call<{ connections: PersonalOffer[] }>("DELETE", `/connections/${id}/me`)).connections ?? [];
  },
  /** An administrator chooses whose login serves a connection. */
  setMode: async (id: string, mode: CredMode): Promise<void> => { if (!MOCK) await call("PUT", `/connections/${id}/cred-mode`, { mode }); },
};

