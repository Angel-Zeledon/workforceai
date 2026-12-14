package policy

import (
	"fmt"
	"regexp"
	"slices"
	"sort"
	"strings"
)

// Incompatible functions (audit 2026-12-09, «Segregación de funciones»). «The one who asks does not approve» only
// looks at one request; two requests by the same person pass it. The matrix below works across requests: it
// classifies what a person did (registered a supplier, changed its bank account, prepared an entry) and what
// approving a later action means (approving a payment, reviewing an entry), and two duties on the same subject
// (a supplier, an account, an entry, a period) are incompatible for the same person.

// Duty is something a person did, or is doing by deciding an approval.
type Duty string

const (
	DutySupplierMaster Duty = "supplier_master" // registered or changed a supplier
	DutyBankData       Duty = "bank_data"       // registered or changed a bank account
	DutyBankVerify     Duty = "bank_verification"
	DutyPayment        Duty = "payment" // asked for a payment
	DutyPaymentApprove Duty = "payment_approval"
	DutyBankApprove    Duty = "bank_approval"
	// DutySupplierApprove is approving the registration or change of a supplier: the approver of the master data
	// is as close to it as the one who asked (audit 2026-12-09), so they do not approve its payments either.
	DutySupplierApprove Duty = "supplier_approval"
	DutyJournalPrepare  Duty = "journal_prepare" // prepared or posted an entry
	DutyJournalReview   Duty = "journal_review"
	DutyPeriodClose     Duty = "period_close" // signed the close of a period

	// Client onboarding (audit 2026-12-09, «Alta de cliente»): whoever registers or changes a customer (sales, the
	// profile of the client) does not approve its credit.
	DutyCustomerMaster Duty = "customer_master" // registered or changed a customer, or set its credit limit
	DutyCreditApprove  Duty = "credit_approval" // approved the credit limit of a customer

	// Expense audit (audit 2026-12-09, «Auditoría de gastos»): whoever recorded the expenses is not the one who
	// audits them, nor who approves the findings.
	DutyExpenseRecord      Duty = "expense_record"       // recorded or changed expenses
	DutyExpenseAudit       Duty = "expense_audit"        // does a step of the audit of expenses
	DutyExpenseAuditReview Duty = "expense_audit_review" // approves the findings of the audit

	// Purchase to pay (audit «Compras»): requisition, approve the order, receive the goods, register the invoice,
	// approve the payment. One person cannot hold two incompatible steps on the same purchase order.
	DutyRequisition     Duty = "requisition"      // asked for the purchase or prepared its order
	DutyPOApprove       Duty = "po_approval"      // approved or released the purchase order
	DutyGoodsReceipt    Duty = "goods_receipt"    // confirmed the goods or the service were received
	DutyInvoiceRegister Duty = "invoice_register" // registered or posted the supplier invoice
	DutyMatchOverride   Duty = "match_override"   // approved an invoice the 3-way match had blocked
)

// incompatible[x] are the earlier duties that make a person unfit for the duty x on the same subject.
var incompatible = map[Duty][]Duty{
	DutyPaymentApprove: {DutySupplierMaster, DutyBankData, DutySupplierApprove, DutyBankApprove,
		DutyRequisition, DutyPOApprove, DutyGoodsReceipt, DutyInvoiceRegister},
	DutyPOApprove:       {DutyRequisition},
	DutyGoodsReceipt:    {DutyPOApprove},
	DutyInvoiceRegister: {DutyGoodsReceipt, DutyPOApprove},
	DutyMatchOverride:   {DutyRequisition, DutyPOApprove, DutyGoodsReceipt, DutyInvoiceRegister},
	DutyBankApprove:     {DutyBankData},
	DutyBankVerify:      {DutyBankData},
	DutyJournalReview:   {DutyJournalPrepare},
	DutyPeriodClose:     {DutyJournalPrepare},

	DutyCreditApprove:      {DutyCustomerMaster},
	DutyExpenseAuditReview: {DutyExpenseRecord, DutyExpenseAudit},
}

// ValidDuty reports whether d is a duty of the matrix.
func ValidDuty(d Duty) bool {
	switch d {
	case DutySupplierMaster, DutySupplierApprove, DutyBankData, DutyBankVerify, DutyPayment, DutyPaymentApprove, DutyBankApprove,
		DutyJournalPrepare, DutyJournalReview, DutyPeriodClose,
		DutyCustomerMaster, DutyCreditApprove, DutyExpenseRecord, DutyExpenseAudit, DutyExpenseAuditReview,
		DutyRequisition, DutyPOApprove, DutyGoodsReceipt, DutyInvoiceRegister, DutyMatchOverride:
		return true
	}
	return false
}

// IsPriorDuty reports whether having done d (by deciding an approval) makes a person unfit for some later duty.
func IsPriorDuty(d Duty) bool {
	for _, priors := range incompatible {
		if slices.Contains(priors, d) {
			return true
		}
	}
	return false
}

// Incompatible reports whether a person who earlier did `prior` cannot do `now` on the same subject.
func Incompatible(prior, now Duty) bool {
	for _, p := range incompatible[now] {
		if p == prior {
			return true
		}
	}
	return false
}

// Classification is what a call means for the matrix.
type Classification struct {
	// Duty is what the person who asks for the action does; Approves is what the person who approves it does ("" =
	// nothing the matrix cares about).
	Duty     Duty
	Approves Duty
	// Subjects identify what the duty is about: «supplier:acme», «tax:abc123», «acct:0123», «entry:A-17»,
	// «period:2026-11». Two duties are about the same thing when any subject is shared.
	Subjects []string
}

// IsZero reports whether the call matters to the matrix.
func (c Classification) IsZero() bool { return c.Duty == "" && c.Approves == "" }

var (
	writeVerbs   = []string{"create", "add", "register", "update", "edit", "change", "modify", "alta", "registrar", "crear", "modificar", "cambiar", "actualizar", "onboard", "set", "replace", "delete", "remove", "baja", "write", "upsert", "insert", "patch"}
	supplierToks = []string{"supplier", "vendor", "proveedor", "provider", "beneficiary", "beneficiario", "payee", "partner"}
	bankToks     = []string{"bank", "banco", "bancario", "bancaria", "iban", "clabe", "swift", "account", "cuenta"}
	payToks      = []string{"payment", "pay", "pago", "pagar", "transfer", "transferencia", "wire", "disburse", "remit", "make_payment", "payout", "refund"}
	customerToks = []string{"customer", "customers", "client", "clients", "cliente", "clientes", "receptor"}
	expenseToks  = []string{"expense", "expenses", "gasto", "gastos", "viatico", "viaticos", "reimbursement", "reembolso", "reembolsos", "despesa", "despesas", "per_diem"}
	reqToks      = []string{"requisition", "requisicion", "requisiciones", "solicitud_compra", "purchase_request"}
	poToks       = []string{"po", "oc", "order", "orders", "orden", "ordenes", "pedido", "pedidos"}
	poApprVerbs  = []string{"approve", "release", "authorize", "aprobar", "liberar", "autorizar", "confirm", "confirmar"}
	poMakeVerbs  = []string{"create", "add", "draft", "prepare", "crear", "preparar", "generar", "raise", "issue", "emitir", "update", "modify", "edit"}
	receiptToks  = []string{"receipt", "receipts", "receive", "received", "receiving", "receiver", "grn", "recepcion", "recibir", "entrada_mercancia", "goods_receipt", "albaran", "albaranes", "purchase_delivery_note"}
	invoiceToks  = []string{"invoice", "invoices", "bill", "bills", "factura", "facturas", "vendor_bill", "supplier_invoice"}
	invoiceVerbs = []string{"create", "post", "register", "add", "record", "enter", "capture", "registrar", "contabilizar", "capturar", "crear", "book", "upload", "import", "approve", "update"}
	journalToks  = []string{"journal", "poliza", "polizas", "asiento", "asientos", "entry", "entries", "ledger", "financials", "libro", "move"}
	journalVerbs = []string{"create", "post", "prepare", "draft", "add", "record", "registrar", "crear", "preparar", "contabilizar", "modify", "adjust", "ajustar", "financials"}
)

var bankFieldKeys = map[string]bool{
	"iban": true, "clabe": true, "swift": true, "bic": true, "account_number": true, "bank_account": true,
	"cuenta_bancaria": true, "numero_cuenta": true, "numero_de_cuenta": true, "routing_number": true, "aba": true, "cuenta": true,
	"bank_details": true, "datos_bancarios": true,
}

var supplierNameKeys = map[string]bool{
	"supplier": true, "supplier_name": true, "vendor": true, "vendor_name": true, "proveedor": true, "nombre_proveedor": true,
	"payee": true, "beneficiary": true, "beneficiario": true, "supplier_id": true, "vendor_id": true, "proveedor_id": true, "payee_id": true,
}

var customerNameKeys = map[string]bool{
	"customer": true, "customer_name": true, "client": true, "client_name": true, "cliente": true, "nombre_cliente": true, "razon_social": true,
	"receptor": true, "receptor_nombre": true, "nombre_receptor": true, "customer_id": true, "client_id": true, "cliente_id": true, "bill_to": true,
	"nome_cliente": true, "cliente_nome": true,
}

var taxIDKeys = map[string]bool{
	"tax_id": true, "rfc": true, "nit": true, "ruc": true, "cuit": true, "cnpj": true, "ein": true, "vat": true, "vat_id": true, "rut": true, "nif": true, "cif": true,
}

var entryKeys = map[string]bool{"entry_id": true, "journal_id": true, "journal_entry_id": true, "asiento": true, "asiento_id": true, "entry": true}

var periodKeys = map[string]bool{
	"period": true, "periodo": true, "month": true, "mes": true, "fiscal_period": true, "periodo_contable": true, "accounting_period": true,
}

var dateKeys = map[string]bool{"date": true, "fecha": true, "posting_date": true, "fecha_contable": true, "entry_date": true, "fecha_asiento": true}

func hasTok(name string, toks []string) bool {
	parts := strings.FieldsFunc(NormalizeName(name), func(r rune) bool { return r == '_' || r == '.' || r == '-' })
	joined := "_" + strings.Join(parts, "_") + "_"
	for _, t := range toks {
		if slicesContain(parts, t) || strings.Contains(joined, "_"+t+"_") {
			return true
		}
	}
	return false
}

func slicesContain(ss []string, s string) bool {
	for _, x := range ss {
		if x == s {
			return true
		}
	}
	return false
}

// Classify says what a call means for the matrix of incompatible functions. A read never matters. The words of
// the tool and action decide, with the fields of the call as a second witness (bank fields in a call that is not a
// payment are a bank-data change whatever it is called).
func Classify(tool, action string, args map[string]any) Classification {
	// An MCP action names the remote tool in its arguments (tool, arguments): the ERP tool "post_journal_entry" is what
	// the matrix has to read, not the word "act". The remote name is not trusted to be a read by its prefix: it came
	// through mcp.act, so a person already treats it as a write.
	mcpAct := strings.EqualFold(tool, "mcp") && strings.EqualFold(action, "act")
	if mcpAct {
		if n, _ := args["tool"].(string); strings.TrimSpace(n) != "" {
			action = erpWords(n)
			if inner, ok := args["arguments"].(map[string]any); ok {
				args = inner
			}
		}
	}
	if !mcpAct && IsReadOnly(action) {
		return Classification{}
	}
	name := NormalizeName(tool) + "_" + NormalizeName(action)
	act := NormalizeName(action)
	var c Classification
	f := scanSubjects(args)
	purchaseOrder := hasTok(name, []string{"purchase"}) && hasTok(name, poToks) || hasTok(name, []string{"po", "oc"}) ||
		hasTok(name, []string{"orden", "pedido"}) && hasTok(name, []string{"compra"})
	switch {
	case hasTok(name, receiptToks) && !hasTok(act, payToks) && (hasTok(act, writeVerbs) || hasTok(act, journalVerbs) || hasTok(act, []string{"receive", "recibir"})):
		c.Duty, c.Approves = DutyGoodsReceipt, DutyGoodsReceipt
	case hasTok(name, reqToks) && hasTok(act, poApprVerbs):
		c.Duty, c.Approves = DutyPOApprove, DutyPOApprove
	case hasTok(name, reqToks) && hasTok(act, writeVerbs):
		c.Duty, c.Approves = DutyRequisition, DutyPOApprove
	case purchaseOrder && hasTok(act, poApprVerbs):
		c.Duty, c.Approves = DutyPOApprove, DutyPOApprove
	case purchaseOrder && hasTok(act, poMakeVerbs):
		c.Duty, c.Approves = DutyRequisition, DutyPOApprove
	case hasTok(name, invoiceToks) && hasTok(act, invoiceVerbs) && !hasTok(act, payToks):
		c.Duty, c.Approves = DutyInvoiceRegister, DutyInvoiceRegister
	case hasTok(act, payToks) || hasTok(act, []string{"make_payment"}):
		c.Duty, c.Approves = DutyPayment, DutyPaymentApprove
	case hasTok(name, bankToks) && hasTok(act, writeVerbs) && !hasTok(act, journalToks):
		c.Duty, c.Approves = DutyBankData, DutyBankApprove
	case hasTok(name, []string{"credit", "credito"}) && hasTok(name, []string{"limit", "limite", "line", "linea", "cap"}) && hasTok(act, writeVerbs):
		c.Duty, c.Approves = DutyCustomerMaster, DutyCreditApprove // setting a credit limit is approving credit
	case hasTok(name, customerToks) && hasTok(act, writeVerbs) && !hasTok(act, journalToks):
		c.Duty = DutyCustomerMaster
	case hasTok(name, expenseToks) && hasTok(act, writeVerbs):
		c.Duty = DutyExpenseRecord
	case hasTok(name, supplierToks) && hasTok(act, writeVerbs):
		c.Duty, c.Approves = DutySupplierMaster, DutySupplierApprove
		if f.hasBank {
			c.Duty, c.Approves = DutyBankData, DutyBankApprove
		}
	case hasTok(name, journalToks) && hasTok(act, journalVerbs):
		c.Duty, c.Approves = DutyJournalPrepare, DutyJournalReview
	case f.hasBank && hasTok(act, writeVerbs):
		c.Duty, c.Approves = DutyBankData, DutyBankApprove
	}
	if c.IsZero() {
		return c
	}
	if c.Duty == DutyJournalPrepare {
		// an entry is identified by its id when it has one, by its period otherwise
		if len(f.entries) > 0 {
			c.Subjects = f.entries
		} else {
			c.Subjects = f.periods
		}
	} else if c.Duty == DutyCustomerMaster {
		c.Subjects = f.customers
	} else if c.Duty == DutyExpenseRecord {
		c.Subjects = f.periods
	} else if c.Duty == DutyPayment {
		c.Subjects = append(append([]string{}, f.pos...), f.suppliers...) // the supplier (master data) and the order (purchase to pay)
	} else if isP2PDuty(c.Duty) {
		c.Subjects = f.purchaseSubjects()
	} else {
		c.Subjects = f.suppliers
	}
	return c
}

// poKeys name the purchase order (or the requisition that led to it) in a call.
var poKeys = map[string]bool{
	"po": true, "po_number": true, "po_id": true, "po_no": true, "purchase_order": true, "purchase_order_id": true, "purchase_order_number": true,
	"order_id": true, "order_number": true, "orden_compra": true, "orden_de_compra": true, "numero_orden": true, "numero_oc": true, "oc": true,
	"pedido": true, "pedido_id": true, "requisition": true, "requisition_id": true, "requisicion": true, "solicitud": true, "solicitud_id": true,
}

var poNoise = map[string]bool{"po": true, "oc": true, "orden": true, "compra": true, "de": true, "pedido": true, "no": true, "num": true, "numero": true, "order": true, "purchase": true, "req": true, "requisition": true, "requisicion": true}

// PurchaseKey is the form in which two spellings of one purchase order are compared: «PO-0001», «oc 1» and «Orden
// de compra No. 1» are the same order.
func PurchaseKey(s string) string {
	var out []string
	for _, w := range strings.FieldsFunc(strings.ToLower(NormalizeKey(s)), func(r rune) bool { return r == ' ' || r == '-' || r == '_' || r == '/' || r == '.' || r == '#' }) {
		if !poNoise[w] {
			out = append(out, w)
		}
	}
	joined := strings.Join(out, "")
	if t := strings.TrimLeft(joined, "0"); t != "" {
		joined = t
	}
	return joined
}

func isP2PDuty(d Duty) bool {
	switch d {
	case DutyRequisition, DutyPOApprove, DutyGoodsReceipt, DutyInvoiceRegister, DutyMatchOverride, DutyPayment:
		return true
	}
	return false
}

type subjects struct {
	pos       []string
	suppliers []string
	customers []string
	entries   []string
	periods   []string
	hasBank   bool
}

func scanSubjects(args map[string]any) subjects {
	var s subjects
	seen := map[string]bool{}
	add := func(dst *[]string, v string) {
		if v != "" && !seen[v] {
			seen[v] = true
			*dst = append(*dst, v)
		}
	}
	var walkS func(v any, key string, depth int)
	walkS = func(v any, key string, depth int) {
		if depth > 6 {
			return
		}
		k := strings.ToLower(strings.TrimSpace(key))
		switch t := v.(type) {
		case map[string]any:
			for kk, vv := range t {
				walkS(vv, kk, depth+1)
			}
		case []any:
			for _, vv := range t {
				walkS(vv, key, depth+1)
			}
		case string:
			switch {
			case bankFieldKeys[k]:
				s.hasBank = true
				if d := digitsKey(t); len(d) >= 6 {
					add(&s.suppliers, "acct:"+d)
				}
			case poKeys[k]:
				if pk := PurchaseKey(t); pk != "" {
					add(&s.pos, "po:"+pk)
				}
			case supplierNameKeys[k]:
				add(&s.suppliers, "supplier:"+supplierKey(t))
			case customerNameKeys[k]:
				add(&s.customers, "customer:"+supplierKey(t))
			case taxIDKeys[k]:
				add(&s.suppliers, "tax:"+strings.ToLower(digitsLetters(t)))
				add(&s.customers, "tax:"+strings.ToLower(digitsLetters(t)))
			case entryKeys[k]:
				add(&s.entries, "entry:"+NormalizeKey(t))
			case periodKeys[k]:
				add(&s.periods, "period:"+NormalizePeriod(t))
			case dateKeys[k]:
				if p := NormalizePeriod(t); p != "" {
					add(&s.periods, "period:"+p)
				}
			}
		case float64, int, int64:
			if poKeys[k] {
				add(&s.pos, "po:"+PurchaseKey(fmt.Sprint(t)))
			}
			if bankFieldKeys[k] {
				s.hasBank = true
			}
		}
	}
	walkS(args, "", 0)
	sort.Strings(s.suppliers)
	sort.Strings(s.customers)
	return s
}

// purchaseSubjects is what a purchase-to-pay step is about: the order when the call names it, the supplier when it
// does not (so a missing reference cannot make the control disappear).
func (s subjects) purchaseSubjects() []string {
	if len(s.pos) > 0 {
		return s.pos
	}
	return s.suppliers
}

func digitsKey(s string) string {
	var b strings.Builder
	for _, r := range s {
		if r >= '0' && r <= '9' {
			b.WriteRune(r)
		}
	}
	return b.String()
}

func digitsLetters(s string) string {
	var b strings.Builder
	for _, r := range strings.ToLower(s) {
		if (r >= '0' && r <= '9') || (r >= 'a' && r <= 'z') {
			b.WriteRune(r)
		}
	}
	return b.String()
}

var legalSuffix = map[string]bool{
	"sa": true, "de": true, "cv": true, "sas": true, "srl": true, "ltda": true, "inc": true, "llc": true, "ltd": true, "corp": true,
	"co": true, "gmbh": true, "sl": true, "spa": true, "sac": true, "the": true, "y": true, "and": true,
}

// supplierKey is the form in which two spellings of one supplier are compared: without accents, punctuation, case
// or legal suffixes («ACME, S.A. de C.V.» and «Acme» are the same).
func supplierKey(s string) string {
	var out []string
	s = strings.ReplaceAll(s, ".", "") // S.A. and C.V. are single words
	for _, w := range strings.Fields(NormalizeKey(s)) {
		if !legalSuffix[w] {
			out = append(out, w)
		}
	}
	if len(out) == 0 {
		return NormalizeKey(s)
	}
	return strings.Join(out, " ")
}

var months = map[string]int{
	"enero": 1, "ene": 1, "january": 1, "jan": 1, "febrero": 2, "feb": 2, "february": 2, "marzo": 3, "mar": 3, "march": 3,
	"abril": 4, "abr": 4, "april": 4, "apr": 4, "mayo": 5, "may": 5, "junio": 6, "jun": 6, "june": 6, "julio": 7, "jul": 7, "july": 7,
	"agosto": 8, "ago": 8, "august": 8, "aug": 8, "septiembre": 9, "setiembre": 9, "sep": 9, "sept": 9, "september": 9,
	"octubre": 10, "oct": 10, "october": 10, "noviembre": 11, "nov": 11, "november": 11, "diciembre": 12, "dic": 12, "december": 12, "dec": 12,
}

var (
	isoPeriodRe = regexp.MustCompile(`\b(20\d{2})[-/.](0?[1-9]|1[0-2])\b`)
	mYPeriodRe  = regexp.MustCompile(`\b(0?[1-9]|1[0-2])[-/.](20\d{2})\b`)
	yearRe      = regexp.MustCompile(`\b(20\d{2})\b`)
)

// NormalizePeriod turns «noviembre 2026», «nov-2026», «2026-11», «11/2026» and a date «2026-11-30» into «2026-11».
// What it cannot read is returned normalized as text, so two equal spellings still match.
func NormalizePeriod(s string) string {
	t := strings.ToLower(strings.TrimSpace(s))
	if m := isoPeriodRe.FindStringSubmatch(t); m != nil {
		return m[1] + "-" + pad2(m[2])
	}
	if m := mYPeriodRe.FindStringSubmatch(t); m != nil {
		return m[2] + "-" + pad2(m[1])
	}
	words := strings.Fields(NormalizeKey(t))
	for _, w := range words {
		if mo, ok := months[w]; ok {
			if y := yearRe.FindString(t); y != "" {
				return fmt.Sprintf("%s-%02d", y, mo)
			}
		}
	}
	return NormalizeKey(t)
}

func pad2(s string) string {
	if len(s) == 1 {
		return "0" + s
	}
	return s
}

// SupplierKey is the form in which two spellings of one supplier are compared.
func SupplierKey(s string) string { return supplierKey(s) }

// OverlapSubjects reports whether two duties are about the same thing.
func OverlapSubjects(a, b []string) bool {
	for _, x := range a {
		for _, y := range b {
			if x == y {
				return true
			}
		}
	}
	return false
}

// PeriodOf extracts the period a call posts to, from its period or date fields ("" = none).
func PeriodOf(args map[string]any) string {
	s := scanSubjects(args)
	if len(s.periods) > 0 {
		return strings.TrimPrefix(s.periods[0], "period:")
	}
	return ""
}

// erpWords spells a remote tool name the way the token lists above expect: camelCase and dots become underscores
// ("PostJournalEntry" -> "post_journal_entry").
func erpWords(name string) string {
	var b strings.Builder
	rs := []rune(name)
	for i, r := range rs {
		switch {
		case r == '.' || r == '-' || r == ' ':
			b.WriteRune('_')
		case i > 0 && r >= 'A' && r <= 'Z' && rs[i-1] >= 'a' && rs[i-1] <= 'z':
			b.WriteRune('_')
			b.WriteRune(r + 32)
		case r >= 'A' && r <= 'Z':
			b.WriteRune(r + 32)
		default:
			b.WriteRune(r)
		}
	}
	return b.String()
}

// CanonEmail is the identity of the human behind an e-mail address: the same person registered twice
// («Ana.Lopez@acme.com», «ana+compras@acme.com», «analopez@acme.com») is one. Anything that is not an address is
// returned as it is.
func CanonEmail(email string) string {
	e := strings.ToLower(strings.TrimSpace(email))
	at := strings.LastIndex(e, "@")
	if at <= 0 {
		return e
	}
	local, domain := e[:at], e[at+1:]
	if i := strings.Index(local, "+"); i > 0 {
		local = local[:i]
	}
	local = strings.ReplaceAll(local, ".", "")
	return "person:" + local + "@" + domain
}
