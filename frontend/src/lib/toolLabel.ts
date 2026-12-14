/** A tool of a system profile (`create_purchase_order`) in words a person reads («Crear orden de compra»). The raw id is
 * only for IT, inside «Detalles técnicos». Words are translated one by one; the nouns after the verb are read in the
 * order of the language (es/pt: «purchase order» -> «orden de compra»). A word nobody translated stays as it is. */
type Loc = string;

const VERBS: Record<string, [string, string, string]> = {
  create: ["Crear", "Create", "Criar"], get: ["Consultar", "Get", "Consultar"], list: ["Listar", "List", "Listar"],
  update: ["Actualizar", "Update", "Atualizar"], search: ["Buscar", "Search", "Buscar"], find: ["Buscar", "Find", "Buscar"],
  submit: ["Enviar", "Submit", "Enviar"], send: ["Enviar", "Send", "Enviar"], approve: ["Aprobar", "Approve", "Aprovar"],
  reject: ["Rechazar", "Reject", "Rejeitar"], post: ["Contabilizar", "Post", "Lançar"], cancel: ["Cancelar", "Cancel", "Cancelar"],
  delete: ["Eliminar", "Delete", "Excluir"], read: ["Leer", "Read", "Ler"], export: ["Exportar", "Export", "Exportar"],
  register: ["Registrar", "Register", "Registrar"], reverse: ["Reversar", "Reverse", "Estornar"], release: ["Liberar", "Release", "Liberar"],
  pay: ["Pagar", "Pay", "Pagar"], void: ["Anular", "Void", "Anular"], close: ["Cerrar", "Close", "Fechar"],
  lookup: ["Consultar", "Look up", "Consultar"], check: ["Revisar", "Check", "Verificar"], validate: ["Validar", "Validate", "Validar"],
  upload: ["Subir", "Upload", "Enviar"], download: ["Descargar", "Download", "Baixar"], assign: ["Asignar", "Assign", "Atribuir"],
  add: ["Agregar", "Add", "Adicionar"], set: ["Definir", "Set", "Definir"], request: ["Solicitar", "Request", "Solicitar"],
  sync: ["Sincronizar", "Sync", "Sincronizar"], fetch: ["Obtener", "Fetch", "Obter"], run: ["Ejecutar", "Run", "Executar"],
  convert: ["Convertir", "Convert", "Converter"], generate: ["Generar", "Generate", "Gerar"], apply: ["Aplicar", "Apply", "Aplicar"],
  transfer: ["Transferir", "Transfer", "Transferir"], match: ["Conciliar", "Match", "Conciliar"], receive: ["Recibir", "Receive", "Receber"],
};

const NOUNS: Record<string, [string, string, string]> = {
  purchase: ["compra", "purchase", "compra"], order: ["orden", "order", "pedido"], po: ["orden de compra", "purchase order", "pedido de compra"],
  vendor: ["proveedor", "vendor", "fornecedor"], supplier: ["proveedor", "supplier", "fornecedor"], bill: ["factura", "bill", "fatura"],
  invoice: ["factura", "invoice", "fatura"], payment: ["pago", "payment", "pagamento"], payments: ["pagos", "payments", "pagamentos"],
  journal: ["diario", "journal", "diário"], entry: ["asiento", "entry", "lançamento"], entries: ["asientos", "entries", "lançamentos"],
  account: ["cuenta", "account", "conta"], accounts: ["cuentas", "accounts", "contas"], balance: ["saldo", "balance", "saldo"],
  bank: ["banco", "bank", "banco"], transfer: ["transferencia", "transfer", "transferência"], employee: ["empleado", "employee", "funcionário"],
  employees: ["empleados", "employees", "funcionários"], absence: ["ausencia", "absence", "ausência"], leave: ["permiso", "leave", "licença"],
  time: ["tiempo", "time", "tempo"], off: ["libre", "off", "folga"], request: ["solicitud", "request", "solicitação"],
  requests: ["solicitudes", "requests", "solicitações"], requisition: ["requisición", "requisition", "requisição"], ticket: ["ticket", "ticket", "chamado"],
  incident: ["incidente", "incident", "incidente"], change: ["cambio", "change", "mudança"], issue: ["caso", "issue", "caso"],
  note: ["nota", "note", "nota"], comment: ["comentario", "comment", "comentário"], internal: ["interna", "internal", "interna"],
  contact: ["contacto", "contact", "contato"], customer: ["cliente", "customer", "cliente"], deal: ["negociación", "deal", "negociação"],
  opportunity: ["oportunidad", "opportunity", "oportunidade"], task: ["tarea", "task", "tarefa"], record: ["registro", "record", "registro"],
  receipt: ["recibo", "receipt", "recibo"], goods: ["mercancías", "goods", "mercadorias"], delivery: ["entrega", "delivery", "entrega"],
  contract: ["contrato", "contract", "contrato"], candidate: ["candidato", "candidate", "candidato"], offer: ["oferta", "offer", "oferta"],
  position: ["puesto", "position", "posição"], job: ["empleo", "job", "vaga"], company: ["empresa", "company", "empresa"],
  partner: ["socio", "partner", "parceiro"], business: ["negocio", "business", "negócio"], organization: ["organización", "organization", "organização"],
  activity: ["actividad", "activity", "atividade"], call: ["llamada", "call", "ligação"], event: ["evento", "event", "evento"],
  appointment: ["cita", "appointment", "compromisso"], status: ["estado", "status", "status"], detail: ["detalle", "detail", "detalhe"],
  details: ["detalles", "details", "detalhes"], history: ["historial", "history", "histórico"], report: ["informe", "report", "relatório"],
  document: ["documento", "document", "documento"], documents: ["documentos", "documents", "documentos"], file: ["archivo", "file", "arquivo"],
  attachment: ["adjunto", "attachment", "anexo"], user: ["usuario", "user", "usuário"], department: ["departamento", "department", "departamento"],
  ledger: ["libro mayor", "ledger", "razão"], gl: ["contable", "GL", "contábil"], ap: ["por pagar", "payable", "a pagar"], ar: ["por cobrar", "receivable", "a receber"],
  article: ["artículo", "article", "artigo"], item: ["artículo", "item", "item"], line: ["línea", "line", "linha"], lines: ["líneas", "lines", "linhas"],
  batch: ["lote", "batch", "lote"], product: ["producto", "product", "produto"], products: ["productos", "products", "produtos"],
  price: ["precio", "price", "preço"], inventory: ["inventario", "inventory", "estoque"], stock: ["existencias", "stock", "estoque"],
  application: ["solicitud", "application", "candidatura"], workflow: ["flujo", "workflow", "fluxo"], date: ["fecha", "date", "data"],
  sourcing: ["abastecimiento", "sourcing", "sourcing"], approval: ["aprobación", "approval", "aprovação"],
  approvals: ["aprobaciones", "approvals", "aprovações"], budget: ["presupuesto", "budget", "orçamento"], tax: ["impuesto", "tax", "imposto"],
  expense: ["gasto", "expense", "despesa"], expenses: ["gastos", "expenses", "despesas"], summary: ["resumen", "summary", "resumo"],
  list: ["lista", "list", "lista"], info: ["información", "info", "informações"], profile: ["perfil", "profile", "perfil"],
  worker: ["trabajador", "worker", "trabalhador"], person: ["persona", "person", "pessoa"], asiento: ["asiento", "entry", "lançamento"],
  proveedor: ["proveedor", "vendor", "fornecedor"], poliza: ["póliza", "journal entry", "apólice"],
  rfx: ["licitación", "RFx", "licitação"], cfdi: ["CFDI", "CFDI", "CFDI"], sku: ["SKU", "SKU", "SKU"], and: ["y", "and", "e"],
  new: ["nuevo", "new", "novo"], open: ["abierto", "open", "aberto"], overdue: ["vencido", "overdue", "vencido"], pending: ["pendiente", "pending", "pendente"],
};
const LOCS: string[] = ["es", "en", "pt"];
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

const PHRASES: Record<string, [string, string, string]> = {
  "time off": ["ausencia", "time off", "folga"], "purchase order": ["orden de compra", "purchase order", "pedido de compra"],
  "journal entry": ["asiento contable", "journal entry", "lançamento contábil"],
};

export function toolLabel(id: string, locale: Loc): string {
  const i = Math.max(0, LOCS.indexOf(locale));
  const words = id.trim().split(/[_\-.\s]+/).filter(Boolean).map((w) => w.toLowerCase());
  if (words.length === 0) return id;
  const verb = VERBS[words[0]];
  const rest = verb ? words.slice(1) : words;
  const nouns: string[] = [];
  for (let j = 0; j < rest.length; j++) {
    const two = PHRASES[`${rest[j]} ${rest[j + 1] ?? ""}`];
    if (two) { nouns.push(two[i]); j++; continue; }
    nouns.push(NOUNS[rest[j]]?.[i] ?? rest[j]);
  }
  // es/pt read a chain of nouns from the last to the first: «vendor bill» -> «factura de proveedor» (not with «and»)
  const ordered = locale === "en" || rest.includes("and") ? nouns.join(" ") : [...nouns].reverse().join(" de ");
  return cap([verb?.[i], ordered].filter(Boolean).join(" ").trim());
}

/** A name that arrives from the server: when it still looks like an id (`create_purchase_order`, `erp.get_asiento`) it is read as words; a real name stays. */
export const readableName = (name: string, locale: Loc): string => (/^[a-z0-9]+([_.][a-z0-9]+)+$/.test(name) ? toolLabel(name.split(".").pop() ?? name, locale) : name);
