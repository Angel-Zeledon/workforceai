import { call } from "./api";
import { MOCK } from "./config";
import { readSiem, readSink, type SiemView, type SinkView } from "./siemLogic";

/** Contract: backend/internal/api/siem.go. Only the platform administration (TI) uses it; the server keeps the cursor of every
 *  destination and decides who may do what. In the demo (MOCK) nothing leaves the browser. */
const base = "/settings/siem";
const sid = (id: string) => `${base}/sinks/${encodeURIComponent(id)}`;

export const siemApi = {
  get: async (): Promise<SiemView> => (MOCK ? readSiem({ sinks: [] }) : readSiem(await call("GET", base))),
  create: async (body: Record<string, unknown>): Promise<SinkView> => readSink(await call("POST", `${base}/sinks`, body)),
  change: async (id: string, body: Record<string, unknown>): Promise<SinkView> => readSink(await call("PATCH", sid(id), body)),
  remove: (id: string) => call("DELETE", sid(id)),
  test: (id: string) => call("POST", `${sid(id)}/test`),
  resume: async (id: string): Promise<SiemView> => readSiem(await call("POST", `${sid(id)}/resume`)),
};
