/** Pure helpers of the "Plano de control" of the Agents screen (one line per agent: office, autonomy, state, last
 *  activity, spend of the month, pause). No React, no network. */

interface TaskTimes { agent_id: string; created_at: string; started_at: string | null; finished_at: string | null }

/** Last time each agent did something: the latest of the created / started / finished stamps of its tasks (ms).
 *  An agent without tasks is simply absent (nothing is invented). */
export function lastActivityByAgent(tasks: readonly TaskTimes[]): Record<string, number> {
  const out: Record<string, number> = {};
  for (const t of tasks) {
    for (const iso of [t.created_at, t.started_at, t.finished_at]) {
      const ms = iso ? Date.parse(iso) : NaN;
      if (!Number.isNaN(ms) && ms > (out[t.agent_id] ?? 0)) out[t.agent_id] = ms;
    }
  }
  return out;
}

/** "just now" under a minute, otherwise the stall.age.* keys ("hace 5 min", "hace 3 h", "hace 2 días"). */
export function relativeAge(ms: number, now: number): { key: string; n?: number } {
  const minutes = Math.max(0, (now - ms) / 60_000);
  if (minutes < 1) return { key: "cp.justNow" };
  const m = Math.floor(minutes);
  if (m < 120) return { key: "stall.age.min", n: m };
  if (m < 48 * 60) return { key: "stall.age.hours", n: Math.floor(m / 60) };
  return { key: "stall.age.days", n: Math.floor(m / (24 * 60)) };
}

/** Spend of the month by agent from the governance overview; absent agents are absent (never a made-up zero). */
export function monthSpendByAgent(agents: readonly { id: string; month_spend_usd: number }[] | null | undefined): Record<string, number> {
  const out: Record<string, number> = {};
  for (const a of agents ?? []) if (typeof a.month_spend_usd === "number") out[a.id] = a.month_spend_usd;
  return out;
}

export type OrgSwitch = "on" | "freeze" | "lockdown" | "readonly" | "unknown";

/** Status of the organization's emergency brake for the header line ("unknown" until the controls load). */
export function orgSwitchStatus(c: { kill_switch_level?: string; mode?: string } | null | undefined): OrgSwitch {
  if (!c || !c.kill_switch_level) return "unknown";
  if (c.kill_switch_level === "freeze" || c.kill_switch_level === "lockdown") return c.kill_switch_level;
  return c.mode === "read_only" ? "readonly" : "on";
}
