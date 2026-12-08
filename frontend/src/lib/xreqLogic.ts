/**
 * "Pedir a otro departamento": pure rules of the screens. Contract: backend/internal/api/xreq.go.
 * The server decides who sees and answers what; this file only presents it.
 */

export type XreqStatus = "sent" | "accepted" | "running" | "delivered" | "rejected" | "failed" | "cancelled";

export interface XreqField { key: string; label: string; kind: "text" | "longtext" | "date"; required: boolean }

export interface XreqType {
  id: string; office_id: string; title: string; description: string; fields: XreqField[];
  allow_attachments: boolean; needs_approval: boolean; turnaround_days: number; active: boolean; office_name?: string;
}

export interface XreqDirectoryEntry { office_id: string; office_name: string; types: XreqType[] }

export interface XreqItem {
  id: string; type_id: string; type_title: string; title: string;
  from_office: string; from_office_name: string; to_office: string; to_office_name: string;
  requested_by: string; requested_by_name: string;
  answers: { key: string; label: string; value: string }[];
  attachments: { n: number; name: string; size: number; truncated?: boolean }[];
  needs_approval: boolean; status: XreqStatus; reason?: string; result_text?: string; result_path?: string;
  due_at?: string; created_at: string; updated_at: string; delivered_at?: string;
  as_requester: boolean; as_receiver: boolean; can_decide: boolean; can_cancel: boolean;
}

export const statusKey = (s: string) => `xreq.status.${["sent", "accepted", "running", "delivered", "rejected", "failed", "cancelled"].includes(s) ? s : "sent"}`;

/** What the person asked (their own or their department's), newest first as the server sends it. */
export const mineOf = (items: XreqItem[]) => items.filter((i) => i.as_requester);
/** What other departments asked of the ones the person looks after. */
export const queueOf = (items: XreqItem[]) => items.filter((i) => i.as_receiver);
/** What waits for the person's answer. */
export const toDecide = (items: XreqItem[]) => items.filter((i) => i.can_decide);
/** Still open: not yet delivered, rejected, failed or withdrawn. */
export const isOpen = (s: string) => s === "sent" || s === "accepted" || s === "running";

/** The labels of the required fields still empty (the server checks again). */
export function missingRequired(type: Pick<XreqType, "fields">, values: Record<string, string>): string[] {
  return type.fields.filter((f) => f.required && !(values[f.key] ?? "").trim()).map((f) => f.label);
}

/** Departments to ask: the ones that publish something, never the one the person asks from. */
export function askableOffices(dir: XreqDirectoryEntry[], from: string): XreqDirectoryEntry[] {
  return dir.filter((d) => d.office_id !== from && d.types.length > 0);
}

/** "Plazo, Contraparte*" -> fields (one per line; a trailing * makes it required; a name with "(fecha)" is a date, "(largo)" a long text). */
export function parseFields(text: string): XreqField[] {
  return text.split("\n").map((l) => l.trim()).filter(Boolean).map((l, i) => {
    const required = l.endsWith("*");
    let label = required ? l.slice(0, -1).trim() : l;
    let kind: XreqField["kind"] = "text";
    const m = /\((fecha|largo)\)\s*$/i.exec(label);
    if (m) { kind = m[1].toLowerCase() === "fecha" ? "date" : "longtext"; label = label.slice(0, m.index).trim(); }
    return { key: `campo_${i + 1}`, label, kind, required };
  });
}

export function fieldsText(fields: XreqField[]): string {
  return fields.map((f) => `${f.label}${f.kind === "date" ? " (fecha)" : f.kind === "longtext" ? " (largo)" : ""}${f.required ? "*" : ""}`).join("\n");
}

/** Attachment paths typed one per line. */
export const parsePaths = (text: string) => text.split("\n").map((l) => l.trim()).filter(Boolean);

/** The request an item of "Te necesitan" points to ("/pedidos?request=<id>"). */
export function requestOfTarget(target: string): string {
  const m = /[?&]request=([^&]+)/.exec(target);
  return m ? decodeURIComponent(m[1]) : "";
}
