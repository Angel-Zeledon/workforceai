/**
 * Client of the temporary helpers (backend/internal/api/agent_tenure.go). In mock mode (NEXT_PUBLIC_MOCK=true) a small
 * in-memory version answers.
 */
import { call } from "./api";
import { MOCK } from "./config";
import type { TemporaryInfo } from "./tenureLogic";

const enc = encodeURIComponent;

export type StayChange = { days: number } | { until: string };

const real = {
  /** Makes the agent a temporary helper, moves its end or brings it back after it ended. */
  set: (agentId: string, change: StayChange) => call<TemporaryInfo>("PUT", `/agents/${enc(agentId)}/temporary`, change),
  /** Lets it end now: no new work, it finishes what it has. */
  end: (agentId: string) => call<TemporaryInfo>("POST", `/agents/${enc(agentId)}/temporary/end`, {}),
};

function mockTenure(): typeof real {
  const day = (d: Date) => d.toISOString().slice(0, 10);
  const info = (ends_on: string, status: TemporaryInfo["status"] = "active"): TemporaryInfo =>
    ({ ends_on, status, days_left: 10, extensions: 0, in_progress_count: 0, in_progress: [], can_manage: true, notice_days: 3, max_days: 180 });
  return {
    set: async (_id, change) => {
      const d = new Date();
      if ("days" in change) d.setUTCDate(d.getUTCDate() + change.days - 1);
      return info("until" in change ? change.until : day(d));
    },
    end: async () => info(day(new Date()), "ended"),
  };
}

export const tenureApi: typeof real = MOCK ? mockTenure() : real;
