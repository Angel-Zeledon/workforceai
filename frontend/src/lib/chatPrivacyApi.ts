import { call } from "./api";
import { MOCK } from "./config";
import type { ChatNotice, ChatRule } from "./chatPrivacyLogic";

/** Contract: backend/internal/api/chat_read.go. */
export interface ChatReadSettings { rules: ChatRule[]; countries: Record<string, string>; default_mode: string }

// Demo: nobody can read a personal chat until the company records a rule.
let demoRules: ChatRule[] = [];

export const chatPrivacyApi = {
  /** What can be read of the person's own chats, by whom, on which basis, and (when the rule shows it) every read. */
  mine: (): Promise<ChatNotice> =>
    MOCK
      ? Promise.resolve({ readable: demoRules.some((r) => r.mode === "legal_basis"), readers: [], country: "", reads_shown: false, leader_reads: false, reads: [] })
      : call<ChatNotice>("GET", "/me/chat-privacy"),
  settings: async (): Promise<ChatReadSettings> =>
    MOCK ? { rules: demoRules, countries: {}, default_mode: "none" } : call<ChatReadSettings>("GET", "/settings/chat-read"),
  saveRule: async (r: { country: string; mode: string; legal_basis: string; notify_employee: boolean }): Promise<void> => {
    if (MOCK) { demoRules = [...demoRules.filter((x) => x.country !== r.country), { ...r, mode: r.mode as ChatRule["mode"] }]; return; }
    await call("PUT", "/settings/chat-read/rules", r);
  },
  removeRule: async (country: string): Promise<void> => {
    if (MOCK) { demoRules = demoRules.filter((x) => x.country !== country); return; }
    await call("DELETE", `/settings/chat-read/rules?${new URLSearchParams({ country })}`);
  },
  setCountry: async (user_id: string, country: string): Promise<void> => { if (!MOCK) await call("PUT", "/settings/chat-read/people", { user_id, country }); },
};
