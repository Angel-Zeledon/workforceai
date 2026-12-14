import type { BulkRow, CapEntry, CapItem, CapKind } from "../capabilitiesLogic";
import type { CapRule } from "../capabilitiesApi";

/**
 * Demo of the capabilities (NEXT_PUBLIC_MOCK=true): a small kit per role, a short catalog, and the same rules as the server:
 * a lock of the company or a department cannot be lifted from below (409 capability_locked). Same shapes as
 * backend/internal/api/capabilities.go.
 */
const KITS: Record<string, { skills: string[]; tools: string[]; connections: { id: string; name: string; why: string }[] }> = {
  legal: { skills: ["nda-review", "contract-renewal-calendar", "signature-authority-check"], tools: ["fs", "contract_review", "docs"],
    connections: [{ id: "docusign", name: "DocuSign", why: "Para enviar a firma un contrato ya aprobado; el envío lo aprueba una persona con poder." }] },
  sales: { skills: ["price-floor-check", "crm-hygiene-review", "sales-forecast-call"], tools: ["fs", "crm", "email", "proposal_builder"],
    connections: [{ id: "salesforce", name: "Salesforce", why: "Para leer cuentas y oportunidades y proponer cambios que una persona aprueba." }] },
  accounting: { skills: ["three-way-match", "bank-statement-import", "cfdi-invoice-reader"], tools: ["fs", "ledger", "spreadsheet"],
    connections: [{ id: "sap_s4hana", name: "SAP S/4HANA", why: "Para consultar asientos y pagos; registrar o pagar siempre lo aprueba una persona." }] },
};
const FALLBACK = { skills: ["meeting-notes"], tools: ["fs", "docs"], connections: [] as { id: string; name: string; why: string }[] };

const CATALOG: CapEntry[] = [
  { id: "docusign", kind: "esign", name: "DocuSign", vendor: "DocuSign", transport: "mcp", concrete: true, addable: true, professions: ["legal", "sales"],
    what: "Envía contratos a firma electrónica y consulta su estado.", data: "Contratos, firmantes y estado de los sobres.",
    tools: [{ name: "get_envelope_status", risk: "READ", approval: "none" }, { name: "send_envelope", risk: "WRITE", approval: "person" }] },
  { id: "salesforce", kind: "crm", name: "Salesforce", vendor: "Salesforce", transport: "mcp", concrete: true, addable: true, professions: ["sales"],
    what: "Lee cuentas, contactos y oportunidades; los cambios los aprueba una persona.", data: "Cuentas, contactos, oportunidades.",
    tools: [{ name: "search_records", risk: "READ", approval: "none" }, { name: "update_record", risk: "WRITE", approval: "person" }] },
  { id: "sap_s4hana", kind: "erp", name: "SAP S/4HANA", vendor: "SAP", transport: "mcp", concrete: true, addable: true, professions: ["accounting", "procurement"],
    what: "Consulta asientos, proveedores y órdenes; registrar o pagar siempre lo aprueba una persona.", data: "Asientos contables, proveedores, órdenes de compra.",
    tools: [{ name: "get_invoice", risk: "READ", approval: "none" }, { name: "post_journal_entry", risk: "WRITE", approval: "person" }] },
  { id: "sharepoint", kind: "documents", name: "SharePoint / OneDrive", vendor: "Microsoft", transport: "integration", concrete: true, addable: false, professions: ["legal", "hr", "accounting"],
    what: "Busca documentos con los permisos de cada persona.", data: "Archivos y carpetas de la persona.", tools: [] },
];

export class MockCapabilities {
  private company: CapRule[] = [];
  private office: Record<string, CapRule[]> = {};
  private agent: Record<string, Record<string, "off" | "on">> = {};

  matches(seg: string[]): boolean {
    return seg[0] === "capabilities" || (seg[0] === "offices" && seg[2] === "capabilities") || (seg[0] === "agents" && seg[2] === "capabilities");
  }
  reset() { this.company = []; this.office = {}; this.agent = {}; }

  private lockOf(kind: CapKind, id: string, office?: string): string {
    const hit = (rs: CapRule[]) => rs.some((r) => r.rule.ref.kind === kind && r.rule.ref.id === id && r.rule.mode === "forbid");
    if (hit(this.company)) return "company";
    if (office && hit(this.office[office] ?? [])) return `office:${office}`;
    return "";
  }
  private offDefault(kind: CapKind, id: string, office?: string): string {
    const hit = (rs: CapRule[]) => rs.some((r) => r.rule.ref.kind === kind && r.rule.ref.id === id && r.rule.mode === "off");
    if (hit(this.company)) return "company";
    if (office && hit(this.office[office] ?? [])) return `office:${office}`;
    return "";
  }
  private put(rs: CapRule[], scope: string, b: { kind: CapKind; id: string; mode: string; reason?: string }): CapRule[] {
    const rest = rs.filter((r) => !(r.rule.ref.kind === b.kind && r.rule.ref.id === b.id));
    if (b.mode === "default") return rest;
    return [...rest, { scope, rule: { ref: { kind: b.kind, id: b.id }, mode: b.mode as "forbid" | "off" | "on", reason: b.reason ?? "" }, by: "demo", at: new Date().toISOString() }];
  }
  private locked(): never { throw Object.assign(new Error("capability_locked"), { status: 409, code: "capability_locked" }); }

  private items(agentId: string, role: string, office: string): CapItem[] {
    const kit = KITS[role] ?? FALLBACK;
    const mk = (kind: CapKind, id: string, extra: Partial<CapItem> = {}): CapItem => {
      const lock = this.lockOf(kind, id, office);
      const off = this.offDefault(kind, id, office);
      const own = this.agent[agentId]?.[`${kind}:${id}`];
      const enabled = !lock && (own === "on" || (own !== "off" && !off));
      return { kind, id, enabled, forbidden: !!lock, by: lock || (!enabled ? (own === "off" ? "agent" : off) : ""), ...extra };
    };
    return [
      ...kit.skills.map((s) => mk("skill", s, { why: "Cubre un flujo obligatorio de este departamento." })),
      ...kit.tools.map((t) => mk("tool", t)),
      ...kit.connections.map((c) => mk("connection", c.id, { name: c.name, why: c.why })),
    ];
  }

  handle(method: string, seg: string[], body: any, q: URLSearchParams, agents: { id: string; name: string; role: string }[], officeOf: (agentId: string) => string): unknown {
    if (seg[0] === "capabilities") {
      if (seg[1] === "catalog" && seg[3] === "add") return { id: `cn_${seg[2]}`, status: "active", grants_count: 0, label: body?.label ?? seg[2] };
      if (seg[1] === "catalog") {
        const s = (q.get("q") ?? "").toLowerCase(), p = q.get("profession") ?? "", k = q.get("kind") ?? "";
        return { entries: CATALOG.filter((e) => (!s || `${e.name} ${e.what}`.toLowerCase().includes(s)) && (!p || e.professions.includes(p)) && (!k || e.kind === k)),
          professions: ["accounting", "hr", "legal", "procurement", "sales"] };
      }
      if (method === "PUT") this.company = this.put(this.company, "company", body);
      return { scope: "company", rules: this.company };
    }
    if (seg[0] === "offices") {
      const id = seg[1];
      if (seg[3] === "agents") {
        const agentsHere: BulkRow[] = agents.filter((a) => officeOf(a.id) === id).map((a) => {
          const its = this.items(a.id, a.role, id);
          return { agent_id: a.id, name: a.name, role: a.role, total: its.length, off: its.filter((i) => !i.enabled).map((i) => ({ kind: i.kind, id: i.id, forbidden: i.forbidden, by: i.by })) };
        });
        return { agents: agentsHere };
      }
      if (method === "PUT") {
        if (this.lockOf(body.kind, body.id) && body.mode !== "forbid") this.locked();
        this.office[id] = this.put(this.office[id] ?? [], `office:${id}`, body);
      }
      return { scope: `office:${id}`, rules: this.office[id] ?? [] };
    }
    const a = agents.find((x) => x.id === seg[1]);
    const office = officeOf(seg[1]);
    if (method === "PUT") {
      if (this.lockOf(body.kind, body.id, office)) this.locked();
      const m = (this.agent[seg[1]] ??= {});
      if (body.mode === "default") delete m[`${body.kind}:${body.id}`]; else m[`${body.kind}:${body.id}`] = body.mode;
    }
    const role = a?.role ?? "";
    return { profession: KITS[role] ? role : "", items: this.items(seg[1], role, office) };
  }
}
