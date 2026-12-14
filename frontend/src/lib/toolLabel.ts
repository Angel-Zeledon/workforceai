/** A tool of a system profile (`create_purchase_order`) in words a person reads («Crear orden de compra»). The raw id is
 * only for IT, inside «Detalles técnicos». Words are translated one by one; the nouns after the verb are read in the
 * order of the language (es/pt: «purchase order» -> «orden de compra»). A word nobody translated stays as it is. */
type Loc = string;

const RAW = `
account.read | Consultar cuenta | Read account | Consultar conta
account.write | Modificar cuenta | Update account | Alterar conta
activity.read | Consultar actividad | Read activity | Consultar atividade
activity.write | Registrar actividad | Log activity | Registrar atividade
add_comment | Agregar comentario | Add comment | Adicionar comentário
alta_proveedor | Dar de alta proveedor | Register supplier | Cadastrar fornecedor
approve_invoice | Aprobar factura | Approve invoice | Aprovar fatura
approve_purchase_order | Aprobar orden de compra | Approve purchase order | Aprovar pedido de compra
bank_account.write | Modificar cuenta bancaria | Update bank account | Alterar conta bancária
cancel_agreement | Cancelar acuerdo | Cancel agreement | Cancelar acordo
change_compensation | Cambiar compensación | Change compensation | Alterar remuneração
contact.read | Consultar contacto | Read contact | Consultar contato
contact.write | Modificar contacto | Update contact | Alterar contato
coql_query | Consulta de datos CRM | CRM data query | Consulta de dados do CRM
create_activity | Crear actividad | Create activity | Criar atividade
create_ap_bill | Crear factura de proveedor | Create vendor bill | Criar fatura de fornecedor
create_ap_invoice | Crear factura de proveedor | Create vendor invoice | Criar fatura de fornecedor
create_ap_payment | Crear pago a proveedor | Create vendor payment | Criar pagamento a fornecedor
create_asiento | Crear asiento contable | Create journal entry | Criar lançamento contábil
create_business_partner | Crear socio de negocio | Create business partner | Criar parceiro de negócio
create_change_request | Crear solicitud de cambio | Create change request | Criar solicitação de mudança
create_envelope_draft | Crear borrador de sobre de firma | Create signature envelope draft | Criar rascunho de envelope de assinatura
create_gl_journal_entry | Crear asiento del libro mayor | Create ledger journal entry | Criar lançamento do razão
create_goods_receipt_po | Crear recepción de mercancía | Create goods receipt | Criar recebimento de mercadoria
create_incident | Crear incidente | Create incident | Criar incidente
create_journal_batch | Crear lote de asientos | Create journal batch | Criar lote de lançamentos
create_journal_entry | Crear asiento contable | Create journal entry | Criar lançamento contábil
create_outgoing_payment | Crear pago saliente | Create outgoing payment | Criar pagamento efetuado
create_partner | Crear socio | Create partner | Criar parceiro
create_payables_invoice | Crear factura por pagar | Create payables invoice | Criar fatura a pagar
create_payables_payment | Crear pago por pagar | Create payables payment | Criar pagamento a pagar
create_poliza | Crear póliza contable | Create accounting voucher | Criar lançamento contábil
create_purchase_order | Crear orden de compra | Create purchase order | Criar pedido de compra
create_receipt | Crear recibo | Create receipt | Criar recibo
create_receiver | Crear receptor | Create receiver | Criar destinatário
create_record | Crear registro | Create record | Criar registro
create_request | Crear solicitud | Create request | Criar solicitação
create_requisition | Crear requisición | Create requisition | Criar requisição
create_supplier | Crear proveedor | Create supplier | Criar fornecedor
create_supplier_invoice | Crear factura de proveedor | Create supplier invoice | Criar fatura de fornecedor
create_task | Crear tarea | Create task | Criar tarefa
create_ticket | Crear ticket | Create ticket | Criar chamado
create_ticket_draft | Crear borrador de ticket | Create ticket draft | Criar rascunho de chamado
create_vendor | Crear proveedor | Create vendor | Criar fornecedor
create_vendor_bill | Crear factura de proveedor | Create vendor bill | Criar fatura de fornecedor
create_vendor_payment | Crear pago a proveedor | Create vendor payment | Criar pagamento a fornecedor
create_vendor_payment_journal | Crear diario de pagos a proveedores | Create vendor payment journal | Criar diário de pagamentos a fornecedores
db.read | Consultar base de datos | Query database | Consultar banco de dados
delete_record | Eliminar registro | Delete record | Excluir registro
delete_request | Eliminar solicitud | Delete request | Excluir solicitação
delete_ticket | Eliminar ticket | Delete ticket | Excluir chamado
download_signed_agreement | Descargar acuerdo firmado | Download signed agreement | Baixar acordo assinado
download_signed_document | Descargar documento firmado | Download signed document | Baixar documento assinado
get_account | Consultar cuenta | Get account | Consultar conta
get_accounts | Consultar cuentas | Get accounts | Consultar contas
get_agreement_status | Consultar estado de un acuerdo | Get agreement status | Consultar status de um acordo
get_asiento | Consultar asiento contable | Get journal entry | Consultar lançamento contábil
get_business_partner | Consultar socio de negocio | Get business partner | Consultar parceiro de negócio
get_company | Consultar empresa | Get company | Consultar empresa
get_contact | Consultar contacto | Get contact | Consultar contato
get_contacts | Consultar contactos | Get contacts | Consultar contatos
get_deal | Consultar negociación | Get deal | Consultar negociação
get_deals | Consultar negociaciones | Get deals | Consultar negociações
get_employee | Consultar empleado | Get employee | Consultar funcionário
get_envelope_status | Consultar estado de un sobre de firma | Get envelope status | Consultar status de um envelope de assinatura
get_invoice | Consultar factura | Get invoice | Consultar fatura
get_journal_batch | Consultar lote de asientos | Get journal batch | Consultar lote de lançamentos
get_opportunity | Consultar oportunidad | Get opportunity | Consultar oportunidade
get_organization | Consultar organización | Get organization | Consultar organização
get_person | Consultar persona | Get person | Consultar pessoa
get_poliza | Consultar póliza contable | Get accounting voucher | Consultar lançamento contábil
get_proveedor | Consultar proveedor | Get supplier | Consultar fornecedor
get_purchase_order | Consultar orden de compra | Get purchase order | Consultar pedido de compra
get_record | Consultar registro | Get record | Consultar registro
get_request | Consultar solicitud | Get request | Consultar solicitação
get_supplier | Consultar proveedor | Get supplier | Consultar fornecedor
get_ticket | Consultar ticket | Get ticket | Consultar chamado
get_vendor | Consultar proveedor | Get vendor | Consultar fornecedor
get_worker | Consultar trabajador | Get worker | Consultar colaborador
invoice.read | Consultar factura | Read invoice | Consultar fatura
journal_entry.post | Contabilizar asiento | Post journal entry | Lançar lançamento contábil
journal_entry.read | Consultar asiento contable | Read journal entry | Consultar lançamento contábil
list_activities | Listar actividades | List activities | Listar atividades
list_articles | Listar artículos | List articles | Listar artigos
list_assets | Listar activos | List assets | Listar ativos
list_cuentas | Listar cuentas contables | List ledger accounts | Listar contas contábeis
list_engagements | Listar interacciones | List engagements | Listar interações
list_g_l_entries | Listar asientos del libro mayor | List ledger entries | Listar lançamentos do razão
list_gl_entries | Listar asientos del libro mayor | List ledger entries | Listar lançamentos do razão
list_job_requisitions | Listar requisiciones de empleo | List job requisitions | Listar requisições de vaga
list_journal_entries | Listar asientos contables | List journal entries | Listar lançamentos contábeis
list_positions | Listar puestos | List positions | Listar posições
list_queues | Listar colas | List queues | Listar filas
list_suppliers | Listar proveedores | List suppliers | Listar fornecedores
list_tickets | Listar tickets | List tickets | Listar chamados
list_time_off | Listar ausencias | List time off | Listar ausências
odata_read | Consulta de datos del sistema | System data query | Consulta de dados do sistema
opportunity.read | Consultar oportunidad | Read opportunity | Consultar oportunidade
opportunity.write | Modificar oportunidad | Update opportunity | Alterar oportunidade
payment.create | Crear pago | Create payment | Criar pagamento
post_account_move | Contabilizar movimiento contable | Post account move | Lançar movimento contábil
post_general_journal | Contabilizar diario general | Post general journal | Lançar diário geral
post_goods_receipt | Contabilizar recepción de mercancía | Post goods receipt | Lançar recebimento de mercadoria
post_journal | Contabilizar diario | Post journal | Lançar diário
post_journal_entry | Contabilizar asiento | Post journal entry | Lançar lançamento contábil
post_outgoing_payment | Contabilizar pago saliente | Post outgoing payment | Lançar pagamento efetuado
post_purchase_invoice | Contabilizar factura de compra | Post purchase invoice | Lançar fatura de compra
post_purchase_receipt | Contabilizar recepción de compra | Post purchase receipt | Lançar recebimento de compra
post_vendor_payment | Contabilizar pago a proveedor | Post vendor payment | Lançar pagamento a fornecedor
purchase_order.read | Consultar orden de compra | Read purchase order | Consultar pedido de compra
query_objects | Consultar objetos del sistema | Query system objects | Consultar objetos do sistema
read_file | Leer archivo | Read file | Ler arquivo
read_query | Consulta de lectura | Read-only query | Consulta de leitura
record.delete | Eliminar registro | Delete record | Excluir registro
register_payment | Registrar pago | Register payment | Registrar pagamento
registrar_pago | Registrar pago | Register payment | Registrar pagamento
release_purchase_order | Liberar orden de compra | Release purchase order | Liberar pedido de compra
rest_query | Consulta de datos del sistema | System data query | Consulta de dados do sistema
search_crm_objects | Buscar en el CRM | Search CRM records | Buscar no CRM
search_employees | Buscar empleados | Search employees | Buscar funcionários
search_files | Buscar archivos | Search files | Buscar arquivos
search_read | Buscar y leer registros | Search and read records | Buscar e ler registros
search_records | Buscar registros | Search records | Buscar registros
search_requests | Buscar solicitudes | Search requests | Buscar solicitações
search_requisitions | Buscar requisiciones | Search requisitions | Buscar requisições
search_tickets | Buscar tickets | Search tickets | Buscar chamados
search_workers | Buscar trabajadores | Search workers | Buscar colaboradores
send_agreement | Enviar acuerdo a firma | Send agreement for signature | Enviar acordo para assinatura
send_envelope | Enviar sobre a firma | Send envelope for signature | Enviar envelope para assinatura
send_reply | Enviar respuesta | Send reply | Enviar resposta
soql_query | Consulta de datos CRM | CRM data query | Consulta de dados do CRM
sql_query | Consulta de datos | Data query | Consulta de dados
suiteql_query | Consulta de datos del sistema | System data query | Consulta de dados do sistema
supplier.read | Consultar proveedor | Read supplier | Consultar fornecedor
supplier.write | Modificar proveedor | Update supplier | Alterar fornecedor
terminate_employee | Dar de baja a un empleado | Terminate employee | Desligar funcionário
terminate_worker | Dar de baja a un trabajador | Terminate worker | Desligar colaborador
timbrar_cfdi | Timbrar factura electrónica (CFDI) | Stamp electronic invoice (CFDI) | Carimbar fatura eletrônica (CFDI)
transition_request | Cambiar estado de una solicitud | Change request status | Alterar status de uma solicitação
update_account | Actualizar cuenta | Update account | Atualizar conta
update_bank_details | Actualizar datos bancarios | Update bank details | Atualizar dados bancários
update_bp_bank_account | Actualizar cuenta bancaria del socio | Update partner bank account | Atualizar conta bancária do parceiro
update_company | Actualizar empresa | Update company | Atualizar empresa
update_contact | Actualizar contacto | Update contact | Atualizar contato
update_cuenta_bancaria | Actualizar cuenta bancaria | Update bank account | Atualizar conta bancária
update_deal | Actualizar negociación | Update deal | Atualizar negociação
update_employee | Actualizar empleado | Update employee | Atualizar funcionário
update_opportunity | Actualizar oportunidad | Update opportunity | Atualizar oportunidade
update_organization | Actualizar organización | Update organization | Atualizar organização
update_person | Actualizar persona | Update person | Atualizar pessoa
update_record | Actualizar registro | Update record | Atualizar registro
update_supplier_bank_account | Actualizar cuenta bancaria del proveedor | Update supplier bank account | Atualizar conta bancária do fornecedor
update_ticket | Actualizar ticket | Update ticket | Atualizar chamado
update_vendor_bank_account | Actualizar cuenta bancaria del proveedor | Update vendor bank account | Atualizar conta bancária do fornecedor
update_vendor_bank_details | Actualizar datos bancarios del proveedor | Update vendor bank details | Atualizar dados bancários do fornecedor
update_worker | Actualizar trabajador | Update worker | Atualizar colaborador
void_envelope | Anular sobre de firma | Void signature envelope | Anular envelope de assinatura
write_partner_bank | Modificar datos bancarios del socio | Update partner bank details | Alterar dados bancários do parceiro
`;

/** id -> [es, en, pt] */
export const TOOL_LABELS: Record<string, [string, string, string]> = Object.fromEntries(
  RAW.trim().split("\n").map((l) => {
    const [id, es, en, pt] = l.split("|").map((s) => s.trim());
    return [id, [es, en, pt] as [string, string, string]];
  }),
);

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
  const whole = TOOL_LABELS[id.trim()];
  if (whole) return whole[i];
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
