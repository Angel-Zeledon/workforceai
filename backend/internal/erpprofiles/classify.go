// Package erpprofiles holds the ready-made profiles for the ERPs a large company usually runs (SAP S/4HANA, Oracle
// NetSuite, Microsoft Dynamics 365, Odoo). A profile is NOT an integration: it never talks to any ERP. It configures how
// the company's OWN MCP server (or API) for that ERP is used through the existing MCP connection:
//
//   - which tools it is expected to expose, and which of them only read and which write;
//   - which writes are sensitive for the control matrix (posting entries, payments, supplier master data and bank
//     data) so they travel as a duty to the segregation-of-duties ledger (internal/policy/sod.go);
//   - the names the fields have in each ERP (hints for the people who write instructions);
//   - the events the ERP can push (what a trigger can subscribe to).
//
// The rule that matters: a tool that writes can never be marked read-only on a connection that uses a profile.
// Classification never trusts the label the server or the admin gives: the tool name, the profile and the first word
// of the description are read, and the strictest reading wins (a description is third-party text, so it can only make a
// tool MORE restricted, never less). Every write still goes through mcp.act, which always asks a person.
package erpprofiles

import (
	"strings"
	"unicode"
)

// Kind of a tool.
const (
	Read    = "read"
	Write   = "write"
	Unknown = "unknown" // neither a read nor a write verb: treated as a write (fail closed)
)

// Duties a sensitive write carries (the values of policy.Duty; kept as strings so this package imports nothing).
const (
	DutyJournalPrepare = "journal_prepare"
	DutyPayment        = "payment"
	DutySupplierMaster = "supplier_master"
	DutyBankData       = "bank_data"
)

// Tokens splits a tool name into lower-case words: "PostJournalEntry", "post-journal.entry" and "post_journal_entry"
// are the same three words.
func Tokens(name string) []string {
	var out []string
	var cur []rune
	flush := func() {
		if len(cur) > 0 {
			out = append(out, strings.ToLower(string(cur)))
			cur = cur[:0]
		}
	}
	rs := []rune(name)
	for i, r := range rs {
		switch {
		case !unicode.IsLetter(r) && !unicode.IsDigit(r):
			flush()
		case unicode.IsUpper(r) && len(cur) > 0 && (unicode.IsLower(rs[i-1]) || unicode.IsDigit(rs[i-1]) ||
			(i+1 < len(rs) && unicode.IsLower(rs[i+1]) && unicode.IsUpper(rs[i-1]))):
			flush()
			cur = append(cur, r)
		default:
			cur = append(cur, r)
		}
	}
	flush()
	return out
}

// Normalize is the canonical spelling of a tool name (its words joined by "_").
func Normalize(name string) string { return strings.Join(Tokens(name), "_") }

func set(words string) map[string]bool {
	m := map[string]bool{}
	for _, w := range strings.Fields(words) {
		m[w] = true
	}
	return m
}

var writeVerbs = set(`create add insert post book update edit modify write set change patch upsert delete remove unlink
	archive cancel void reverse reject approve release submit pay transfer send import execute run call invoke merge assign
	confirm reconcile close reopen sync register onboard block unblock activate deactivate apply process issue capture refund
	clear writeoff replace rename move copy upload publish revoke grant disable enable reset rollback commit load save store
	push renew extend fix adjust allocate settle
	crear alta baja registrar actualizar modificar eliminar borrar cancelar pagar aprobar autorizar liberar contabilizar emitir timbrar
	generar cargar importar enviar`)

var readVerbs = set(`get list search find read query fetch describe count lookup select show view check summarize summarise
	report browse inspect preview verify export consultar listar buscar obtener leer ver revisar mostrar`)

// writeLead holds the forms a description of a writing tool opens with ("Creates a record", "Posts an entry").
var writeLead = func() map[string]bool {
	m := map[string]bool{}
	for v := range writeVerbs {
		for _, suf := range []string{"", "s", "es", "d", "ed", "ing"} {
			m[v+suf] = true
		}
	}
	for _, v := range strings.Fields(`posts posted posting writes wrote sets adds creates pays paid sends sent runs ran books booked
		removes moves copies applies applied modifies modified approves reverses reversed cancels cancelled canceled transfers
		registers releases closes closed deletes deleted updates updated inserts inserted submits submitted executes executed
		crea crear registra registrar actualiza actualizar elimina eliminar contabiliza contabilizar paga pagar envia enviar
		cancela cancelar aprueba aprobar modifica modificar borra borrar emite emitir genera generar`) {
		m[v] = true
	}
	return m
}()

// DescriptionWrites reports whether a description opens with a verb that writes ("Posts a journal entry"). It is
// third-party text: it is only ever used to restrict, never to allow.
func DescriptionWrites(desc string) bool {
	for _, w := range strings.FieldsFunc(strings.ToLower(desc), func(r rune) bool { return !unicode.IsLetter(r) }) {
		return writeLead[w]
	}
	return false
}

// verbKind reads the words of a name: any write verb makes it a write, otherwise a read verb makes it a read.
func verbKind(tokens []string) string {
	for _, t := range tokens {
		if writeVerbs[t] {
			return Write
		}
	}
	for _, t := range tokens {
		if readVerbs[t] {
			return Read
		}
	}
	return Unknown
}

// Result is what a profile says about one live tool.
type Result struct {
	Kind     string `json:"kind"`     // read | write | unknown
	Known    bool   `json:"known"`    // the profile expects this tool (alias or words)
	ToolID   string `json:"tool_id"`  // canonical id of the expected tool ("" when not known)
	Category string `json:"category"` // what it is about: journal_entry, payment, supplier_master...
	Critical bool   `json:"critical"` // posting, payment, supplier or bank data: the sensitive writes
	Duty     string `json:"duty"`     // what the person who asks does, for the segregation-of-duties ledger ("" = nothing special)
	Approves string `json:"approves"` // what approving it means
	// Reason is a stable code of why the kind is what it is: alias | words | verb | description | unknown_verb.
	Reason string `json:"reason"`
}

// Classify reads one live tool of a server under a profile. An unknown profile id classifies by the words alone.
func Classify(profileID, name, description string) Result {
	toks := Tokens(name)
	norm := strings.Join(toks, "_")
	var res Result
	if p, ok := Get(profileID); ok {
		for _, t := range p.Tools {
			if t.aliasHit(norm) {
				res = Result{Kind: t.Kind, Known: true, ToolID: t.ID, Category: t.Category, Critical: t.Critical, Duty: t.Duty, Approves: t.Approves, Reason: "alias"}
				break
			}
		}
		if res.ToolID == "" {
			for _, t := range p.Tools {
				if t.wordsHit(toks) {
					res = Result{Kind: t.Kind, Known: true, ToolID: t.ID, Category: t.Category, Critical: t.Critical, Duty: t.Duty, Approves: t.Approves, Reason: "words"}
					break
				}
			}
		}
	}
	vk := verbKind(toks)
	if res.ToolID == "" {
		res.Kind, res.Reason = vk, "verb"
		if vk == Unknown {
			res.Reason = "unknown_verb"
		}
	}
	// The strictest reading wins: a tool the profile calls a read whose NAME says it writes, or whose description opens
	// with a writing verb, is a write.
	// (A name the profile lists by alias was vetted when the profile was written: "run_saved_search" reads even though
	// "run" is a verb that usually writes. The description can still override it.)
	nameWrites := vk == Write && res.Reason != "alias"
	if res.Kind == Read && (nameWrites || DescriptionWrites(description)) {
		res.Kind, res.Reason = Write, "description"
		if nameWrites {
			res.Reason = "verb"
		}
		res.Category, res.Critical, res.Duty, res.Approves = "", false, "", ""
	}
	if res.Kind == Unknown && DescriptionWrites(description) {
		res.Kind, res.Reason = Write, "description"
	}
	if res.Kind != Read && res.Category == "" {
		res.Category, res.Critical, res.Duty, res.Approves = generic(toks)
	}
	return res
}

// generic gives the category and the duty of an unknown tool from its words.
func generic(toks []string) (cat string, critical bool, duty, approves string) {
	has := func(ws ...string) bool {
		for _, t := range toks {
			for _, w := range ws {
				if t == w {
					return true
				}
			}
		}
		return false
	}
	switch {
	case has("payment", "payments", "pay", "payout", "transfer", "wire", "remittance", "disburse", "pago", "pagar"):
		return "payment", true, DutyPayment, "payment_approval"
	case has("iban", "clabe", "swift", "bank", "banco", "bancario"):
		return "bank_account", true, DutyBankData, "bank_approval"
	case has("supplier", "vendor", "proveedor", "payee", "beneficiary", "partner"):
		return "supplier_master", true, DutySupplierMaster, ""
	case has("journal", "asiento", "ledger", "gl", "move", "entry", "entries"):
		return "journal_entry", true, DutyJournalPrepare, "journal_review"
	case has("customer", "cliente", "client"):
		return "customer_master", false, "", ""
	case has("receipt", "receiving", "receiver", "grn", "recepcion", "albaran"):
		return "goods_receipt", true, DutyGoodsReceipt, "goods_receipt"
	case has("invoice", "bill", "factura") && !has("customer", "client", "cliente", "sales", "venta", "ventas", "ar"):
		return "invoice", true, DutyInvoiceRegister, "invoice_register"
	case has("invoice", "bill", "factura"):
		return "invoice", false, "", ""
	case has("requisition", "requisicion") || has("po", "oc") || (has("purchase", "compra", "compras") && has("order", "pedido", "orden")):
		if has("approve", "release", "authorize", "aprobar", "liberar", "autorizar", "confirm") {
			return "purchase_order", true, DutyPOApprove, "po_approval"
		}
		return "purchase_order", true, DutyRequisition, "po_approval"
	}
	return "record", false, "", ""
}

// CanBeReadOnly reports whether a tool may be marked read-only on a connection that uses the profile: only a tool the
// profile (or its words) reads.
func CanBeReadOnly(profileID, name, description string) (bool, Result) {
	r := Classify(profileID, name, description)
	return r.Kind == Read, r
}
