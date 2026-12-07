import { ApiError } from "../api";
import { fieldsOf, matches, validate, type LibItem, type LibStatus } from "../requestLibraryLogic";

/**
 * The library of requests in the demo (NEXT_PUBLIC_MOCK=true): a few ready-to-use requests of RR. HH., Ventas,
 * Contabilidad, Legal and the whole company, with the same rules as backend/internal/api/request_library.go on what
 * the screens reach. The demo person is direction (manages every department they belong to) and a member of
 * General, RR. HH., Ventas, Contabilidad and Legal; they are not in Dirección, which stays closed.
 */
const MINE = ["general", "rrhh", "ventas", "contabilidad", "legal"];
const fail = (status: number, code: string): never => { throw new ApiError(`mock -> ${status}`, status, code); };
const now = () => new Date().toISOString();
const DAY = 86400_000;

function seed(): LibItem[] {
  const mk = (id: string, title: string, text: string, office_id: string, uses: number, extra: Partial<LibItem> = {}): LibItem => ({
    id, title, text, office_id, agent_id: "", status: "published", author: "u_marta", uses, fields: fieldsOf(text), mine: false, can_edit: true,
    created_at: new Date(Date.now() - (30 - uses % 20) * DAY).toISOString(), updated_at: now(), ...extra,
  });
  return [
    mk("rl_1", "Resumir un contrato y marcar riesgos", "Resume el contrato de {{cliente}} y marca las cláusulas de riesgo: plazos, penalizaciones, renovación automática y responsabilidad.", "legal", 34, { agent_id: "legal" }),
    mk("rl_2", "Preparar la nómina del mes", "Prepara la nómina de {{mes}} con los archivos de asistencia y horas extra que te paso. Avísame de cualquier diferencia con el mes anterior.", "rrhh", 21, { agent_id: "hr" }),
    mk("rl_3", "Anuncio de una vacante", "Redacta el anuncio para la vacante de {{puesto}} en {{ciudad}}: responsabilidades, requisitos y rango salarial. Tono cercano y claro.", "rrhh", 9, { agent_id: "hr" }),
    mk("rl_4", "Propuesta comercial para un cliente", "Prepara una propuesta comercial para {{cliente}} con el producto {{producto}}, usando los precios y condiciones de la carpeta de Ventas.", "ventas", 27, { agent_id: "sales" }),
    mk("rl_5", "Seguimiento tras una reunión", "Escribe un correo de seguimiento para {{cliente}} con lo acordado en la reunión de {{fecha}}. No lo envíes: déjalo para mi revisión.", "ventas", 6, { agent_id: "sales" }),
    mk("rl_6", "Conciliar el banco del mes", "Concilia el extracto bancario de {{mes}} con los registros contables y lista las diferencias que no cuadran.", "contabilidad", 15, { agent_id: "accounting" }),
    mk("rl_7", "Cierre mensual: lista de pendientes", "Haz la lista de pendientes para el cierre de {{mes}}: facturas por emitir, gastos sin comprobante y cuentas por conciliar.", "contabilidad", 0, { agent_id: "accounting" }),
    mk("rl_8", "Resumen de una reunión", "Resume la reunión de {{tema}} en cinco puntos: decisiones, responsables y fechas.", "general", 41),
    mk("rl_9", "Acuerdo de confidencialidad", "Prepara un acuerdo de confidencialidad con {{contraparte}} por {{plazo}} años a partir del modelo del departamento.", "legal", 0,
      { status: "proposed", author: "u_legal", mine: false }),
  ];
}

export class MockRequestLibrary {
  private items: LibItem[] = seed();
  private seq = 100;

  reset() { this.items = seed(); this.seq = 100; }
  matches(seg: string[]) { return seg[0] === "request-library"; }

  private usable(it: LibItem): boolean {
    if (it.status === "published") return MINE.includes(it.office_id);
    return (it.status === "private" || it.status === "proposed") && it.mine;
  }
  private manages(office: string): boolean { return !!office && MINE.includes(office); }
  private view(it: LibItem): LibItem {
    return { ...it, fields: fieldsOf(it.text), can_edit: this.manages(it.office_id) || (it.mine && (it.status === "private" || it.status === "proposed")) };
  }
  private find(id: string): LibItem {
    const it = this.items.find((x) => x.id === id);
    if (!it || !(this.usable(it) || (it.status !== "private" && this.manages(it.office_id)))) return fail(404, "not_found");
    return it;
  }

  async handle(method: string, seg: string[], body: any, q: URLSearchParams): Promise<unknown> {
    const [, id, action] = seg;
    if (!id) {
      if (method === "GET") {
        const query = q.get("q") ?? "";
        const rows = q.get("manage") === "1"
          ? this.items.filter((i) => i.status !== "private" && this.manages(i.office_id))
          : this.items.filter((i) => this.usable(i));
        return rows.filter((i) => matches(i, query)).map((i) => this.view(i));
      }
      if (method === "POST") {
        if (validate({ title: String(body?.title ?? ""), text: String(body?.text ?? "") })) return fail(400, "invalid");
        const office = String(body?.office_id ?? "");
        if (office && !this.manages(office)) return fail(403, "forbidden");
        const it: LibItem = {
          id: `rl_${++this.seq}`, title: String(body.title).trim(), text: String(body.text).trim(), office_id: office, agent_id: String(body.agent_id ?? ""),
          status: office ? "published" : "private", author: "demo", uses: 0, fields: [], mine: true, can_edit: true, created_at: now(), updated_at: now(),
        };
        this.items.push(it);
        return this.view(it);
      }
    }
    if (!id) return fail(404, "not_found");
    const it = this.find(id);
    const view = () => this.view(it);
    if (method === "PUT") {
      if (!this.view(it).can_edit) return fail(403, "forbidden");
      if (validate({ title: String(body?.title ?? ""), text: String(body?.text ?? "") })) return fail(400, "invalid");
      Object.assign(it, { title: String(body.title).trim(), text: String(body.text).trim(), agent_id: String(body.agent_id ?? ""), updated_at: now() });
      return view();
    }
    if (method === "DELETE") {
      if (!this.view(it).can_edit) return fail(403, "forbidden");
      it.status = "archived";
      return view();
    }
    if (method === "POST" && action === "use") {
      if (!this.usable(it)) return fail(404, "not_found");
      it.uses += 1;
      return view();
    }
    if (method === "POST" && action === "propose") {
      const office = String(body?.office_id ?? "");
      if (!it.mine || !MINE.includes(office)) return fail(403, "forbidden");
      Object.assign(it, { office_id: office, status: "proposed" as LibStatus, updated_at: now() });
      return view();
    }
    if (method === "POST" && action === "publish") {
      if (!this.manages(it.office_id)) return fail(403, "forbidden");
      it.status = "published";
      return view();
    }
    return fail(404, "not_found");
  }
}
