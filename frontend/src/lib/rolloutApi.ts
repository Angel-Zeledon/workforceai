import { MOCK } from "./config";
import { call } from "./api";
import type { RoView, RoWave, RoWaveForm } from "./rolloutLogic";
import { waveBody } from "./rolloutLogic";

/** «Despliegue por oleadas». Contract: backend/internal/api/rollout.go. The server decides who may plan, confirm, start and decide. */
const enc = encodeURIComponent;
const EMPTY: RoView = { rollout: { waves: [], decisions: [], enabled: false, items: [] }, can_plan: true, can_confirm_connectors: true };

export const rolloutApi = {
  overview: async (): Promise<RoView> => (MOCK ? EMPTY : call<RoView>("GET", "/rollout")),
  create: (f: RoWaveForm): Promise<RoWave> => call("POST", "/rollout/waves", waveBody(f)),
  update: (id: string, f: RoWaveForm): Promise<RoWave> => call("PUT", `/rollout/waves/${enc(id)}`, waveBody(f)),
  assign: (wave: string, dept: string) => call("PUT", `/rollout/waves/${enc(wave)}/departments/${enc(dept)}`),
  unassign: (dept: string) => call("DELETE", `/rollout/departments/${enc(dept)}`),
  readiness: (dept: string, item: string, done: boolean, note: string) => call("PUT", `/rollout/departments/${enc(dept)}/readiness/${enc(item)}`, { done, note }),
  start: (wave: string): Promise<RoWave> => call("POST", `/rollout/waves/${enc(wave)}/start`),
  decide: (wave: string, decision: "go" | "no_go", reason: string, override: boolean) => call("POST", `/rollout/waves/${enc(wave)}/decision`, { decision, reason, override }),
};
