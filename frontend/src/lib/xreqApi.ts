/** Client of the requests between departments (backend/internal/api/xreq.go). */
import { call } from "./api";
import type { XreqDirectoryEntry, XreqField, XreqItem, XreqType } from "./xreqLogic";

const enc = encodeURIComponent;

export interface XreqTypeInput {
  office_id?: string; title: string; description: string; fields: XreqField[];
  allow_attachments: boolean; needs_approval: boolean; turnaround_days: number; active?: boolean;
}

export const xreqApi = {
  directory: () => call<XreqDirectoryEntry[]>("GET", "/xrequests/directory"),
  types: (office: string) => call<XreqType[]>("GET", `/xrequests/types?office_id=${enc(office)}`),
  createType: (b: XreqTypeInput) => call<XreqType>("POST", "/xrequests/types", b),
  updateType: (id: string, b: XreqTypeInput) => call<XreqType>("PUT", `/xrequests/types/${enc(id)}`, b),
  list: () => call<XreqItem[]>("GET", "/xrequests"),
  submit: (b: { type_id: string; from_office_id: string; title: string; values: Record<string, string>; attachments: string[] }) =>
    call<XreqItem>("POST", "/xrequests", b),
  decide: (id: string, decision: "approve" | "reject", reason = "") => call<XreqItem>("POST", `/xrequests/${enc(id)}/decision`, { decision, reason }),
  cancel: (id: string) => call<XreqItem>("POST", `/xrequests/${enc(id)}/cancel`, {}),
  attachment: (id: string, n: number) => call<{ name: string; text: string; truncated: boolean }>("GET", `/xrequests/${enc(id)}/attachments/${n}`),
};
