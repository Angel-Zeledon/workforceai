package erpprofiles

import (
	"sort"
	"strings"
)

// Tool is one tool a profile expects the company's MCP server to expose.
type Tool struct {
	ID       string   `json:"id"`       // canonical: "journal_entry.post"
	Kind     string   `json:"kind"`     // read | write
	Category string   `json:"category"` // journal_entry, payment, supplier_master, bank_account, purchase_order, invoice...
	Critical bool     `json:"critical"` // sensitive write: carries a duty to the SoD ledger and says so on the approval card
	Duty     string   `json:"duty,omitempty"`
	Approves string   `json:"approves,omitempty"`
	Aliases  []string `json:"aliases"` // typical names (normalized); a server may use others: the words below also match
	// Words are the words a name must contain (all of them) to be this tool when it has none of the aliases.
	Words []string `json:"-"`
}

func (t Tool) aliasHit(norm string) bool {
	for _, a := range t.Aliases {
		if Normalize(a) == norm {
			return true
		}
	}
	return false
}

func (t Tool) wordsHit(toks []string) bool {
	if len(t.Words) == 0 {
		return false
	}
	for _, w := range t.Words {
		found := false
		for _, x := range toks {
			if x == w {
				found = true
				break
			}
		}
		if !found {
			return false
		}
	}
	return true
}

// Field maps what the platform calls a field to what the ERP calls it. Hints for the people who write instructions
// and for the approval card; nothing is rewritten on the way.
type Field struct {
	Canonical string `json:"canonical"` // supplier_tax_id, bank_account, posting_date, amount, currency, company_code...
	Native    string `json:"native"`
}

// Event is something the ERP can push to a trigger (signed webhook): the id is what the trigger filters on.
type Event struct {
	ID       string `json:"id"` // "invoice.overdue"
	Category string `json:"category"`
}

// Profile is the reference configuration for one ERP.
type Profile struct {
	ID     string  `json:"id"`
	Name   string  `json:"name"`
	Vendor string  `json:"vendor"`
	Tools  []Tool  `json:"tools"`
	Fields []Field `json:"fields"`
	Events []Event `json:"events"`
}

func rd(id, cat string, aliases []string, words ...string) Tool {
	return Tool{ID: id, Kind: Read, Category: cat, Aliases: aliases, Words: words}
}

// wr is an ordinary write (it still goes through mcp.act: a person approves each call).
func wr(id, cat string, aliases []string, words ...string) Tool {
	return Tool{ID: id, Kind: Write, Category: cat, Aliases: aliases, Words: words}
}

// crit is a sensitive write: a duty for the SoD ledger.
func crit(id, cat, duty, approves string, aliases []string, words ...string) Tool {
	return Tool{ID: id, Kind: Write, Category: cat, Critical: true, Duty: duty, Approves: approves, Aliases: aliases, Words: words}
}

// common is what every profile expects, whatever the ERP calls it.
func common(extra ...Tool) []Tool {
	base := []Tool{
		crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", nil, "post", "journal"),
		crit("payment.create", "payment", DutyPayment, "payment_approval", nil, "payment", "create"),
		crit("supplier.write", "supplier_master", DutySupplierMaster, "", nil, "vendor", "update"),
		crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", nil, "bank", "update"),
		wr("record.delete", "record", nil, "delete", "record"),
		rd("supplier.read", "supplier_master", nil, "get", "vendor"),
		rd("journal_entry.read", "journal_entry", nil, "list", "journal"),
		rd("invoice.read", "invoice", nil, "get", "invoice"),
		rd("purchase_order.read", "purchase_order", nil, "get", "order"),
	}
	return append(extra, base...)
}

// Hash-free, code-only registry: the profiles are data of the product, not of an organization.
var registry = []Profile{
	{
		ID: "sap_s4hana", Name: "SAP S/4HANA", Vendor: "SAP",
		Tools: common(
			rd("business_partner.read", "supplier_master", []string{"get_business_partner", "list_business_partners", "search_business_partners"}),
			rd("journal_entry.read", "journal_entry", []string{"list_journal_entries", "get_journal_entry", "get_gl_account_balance"}),
			rd("odata.read", "query", []string{"odata_read", "odata_query", "run_odata_query"}),
			rd("purchase_order.read", "purchase_order", []string{"get_purchase_order", "list_purchase_orders"}),
			crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"post_journal_entry", "create_journal_entry"}),
			crit("payment.run", "payment", DutyPayment, "payment_approval", []string{"post_outgoing_payment", "run_payment_proposal", "create_payment"}),
			crit("business_partner.write", "supplier_master", DutySupplierMaster, "", []string{"create_business_partner", "update_business_partner", "create_supplier", "update_supplier"}),
			crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_bank_details", "create_bank_account", "update_house_bank"}),
			wr("purchase_order.write", "purchase_order", []string{"create_purchase_order", "release_purchase_order", "update_purchase_order"}),
			wr("supplier_invoice.write", "invoice", []string{"create_supplier_invoice", "post_supplier_invoice"}),
		),
		Fields: []Field{
			{"supplier_id", "BusinessPartner / Supplier"}, {"supplier_tax_id", "TaxNumber1"}, {"bank_account", "BankAccount (BankDetails)"},
			{"company_code", "CompanyCode"}, {"posting_date", "PostingDate"}, {"document_date", "DocumentDate"}, {"amount", "AmountInTransactionCurrency"},
			{"currency", "TransactionCurrency"}, {"gl_account", "GLAccount"}, {"cost_center", "CostCenter"}, {"fiscal_period", "FiscalPeriod"},
		},
		Events: []Event{{"supplier_invoice.created", "invoice"}, {"payment.cleared", "payment"}, {"purchase_order.released", "purchase_order"}, {"business_partner.changed", "supplier_master"}},
	},
	{
		ID: "oracle_netsuite", Name: "Oracle NetSuite", Vendor: "Oracle",
		Tools: common(
			rd("query.read", "query", []string{"suiteql_query", "run_suiteql", "ns_runCustomSuiteQL", "run_saved_search", "run_report"}),
			rd("record.read", "record", []string{"get_record", "ns_getRecord", "search_records", "list_records", "ns_listRecords"}),
			crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"create_journal_entry", "post_journal_entry"}),
			crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"create_vendor_payment", "pay_vendor_bill", "create_customer_refund"}),
			crit("vendor.write", "supplier_master", DutySupplierMaster, "", []string{"create_vendor", "update_vendor"}),
			crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_vendor_bank_details", "create_entity_bank_details"}),
			wr("record.write", "record", []string{"create_record", "update_record", "delete_record", "ns_createRecord", "ns_updateRecord"}),
			wr("vendor_bill.write", "invoice", []string{"create_vendor_bill", "approve_vendor_bill"}),
		),
		Fields: []Field{
			{"supplier_id", "vendor (internalId)"}, {"supplier_tax_id", "defaultTaxReg / taxRegNumber"}, {"bank_account", "Entity Bank Details"},
			{"company_code", "subsidiary"}, {"posting_date", "tranDate"}, {"amount", "amount / total"}, {"currency", "currency"},
			{"gl_account", "account"}, {"cost_center", "department / class"}, {"fiscal_period", "postingPeriod"},
		},
		Events: []Event{{"vendor_bill.created", "invoice"}, {"vendor_payment.completed", "payment"}, {"vendor.changed", "supplier_master"}, {"invoice.overdue", "invoice"}},
	},
	{
		ID: "microsoft_dynamics365", Name: "Microsoft Dynamics 365", Vendor: "Microsoft",
		Tools: common(
			rd("query.read", "query", []string{"read_query", "list_tables", "describe_table", "search_data"}),
			rd("record.read", "record", []string{"get_record", "list_records", "retrieve_record"}),
			crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"post_journal", "create_ledger_journal", "post_general_journal"}),
			crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"create_vendor_payment_journal", "post_vendor_payment", "create_payment"}),
			crit("vendor.write", "supplier_master", DutySupplierMaster, "", []string{"create_vendor", "update_vendor"}),
			crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_vendor_bank_account", "create_vendor_bank_account"}),
			wr("record.write", "record", []string{"create_record", "update_record", "delete_record"}),
			wr("purchase_order.write", "purchase_order", []string{"create_purchase_order", "confirm_purchase_order"}),
		),
		Fields: []Field{
			{"supplier_id", "VendorAccount"}, {"supplier_tax_id", "TaxRegistrationNumber"}, {"bank_account", "VendorBankAccount"},
			{"company_code", "dataAreaId"}, {"posting_date", "TransDate"}, {"amount", "AmountCurDebit / AmountCurCredit"}, {"currency", "CurrencyCode"},
			{"gl_account", "MainAccount"}, {"cost_center", "Dimension (CostCenter)"}, {"fiscal_period", "LedgerPeriod"},
		},
		Events: []Event{{"vendor_invoice.posted", "invoice"}, {"payment.posted", "payment"}, {"vendor.changed", "supplier_master"}},
	},
	{
		ID: "odoo", Name: "Odoo", Vendor: "Odoo",
		Tools: common(
			rd("record.read", "record", []string{"search_read", "search_records", "read_record", "get_record", "fields_get", "count_records"}),
			crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"post_account_move", "create_account_move", "post_journal_entry"}),
			crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"register_payment", "create_payment", "create_vendor_payment"}),
			crit("partner.write", "supplier_master", DutySupplierMaster, "", []string{"create_partner", "write_partner", "update_partner", "create_vendor"}),
			crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"write_partner_bank", "create_partner_bank", "update_partner_bank"}),
			wr("record.write", "record", []string{"create_record", "write_record", "unlink_record", "execute_method"}),
			wr("vendor_bill.write", "invoice", []string{"create_vendor_bill", "confirm_vendor_bill"}),
		),
		Fields: []Field{
			{"supplier_id", "res.partner (id)"}, {"supplier_tax_id", "vat"}, {"bank_account", "res.partner.bank (acc_number)"},
			{"company_code", "company_id"}, {"posting_date", "date"}, {"amount", "amount_total"}, {"currency", "currency_id"},
			{"gl_account", "account.account (code)"}, {"cost_center", "analytic_distribution"}, {"fiscal_period", "period (date range)"},
		},
		Events: []Event{{"account_move.posted", "journal_entry"}, {"payment.posted", "payment"}, {"partner.changed", "supplier_master"}, {"invoice.overdue", "invoice"}},
	},
}

// List returns the profiles (a copy of the slice; the data is read-only).
func List() []Profile { return append([]Profile(nil), registry...) }

// Get finds a profile by id.
func Get(id string) (Profile, bool) {
	id = strings.ToLower(strings.TrimSpace(id))
	for _, p := range registry {
		if p.ID == id {
			return p, true
		}
	}
	return Profile{}, false
}

// Valid reports whether id names a profile.
func Valid(id string) bool { _, ok := Get(id); return ok }

// HasEvent reports whether the profile can push the event.
func (p Profile) HasEvent(id string) bool {
	for _, e := range p.Events {
		if e.ID == id {
			return true
		}
	}
	return false
}

// LiveTool is what the report needs of a tool the server listed.
type LiveTool struct {
	Name        string
	Description string
	ReadOnly    bool // as the admin marked it
}

// Line is the report of one live tool.
type Line struct {
	Name   string `json:"name"`
	Result        // what the profile says
	Marked string `json:"marked"` // read | write: as the admin has it today
	// Conflict: marked read-only but the profile reads it as a write (or cannot tell it is a read): needs the admin's look.
	Conflict bool `json:"conflict"`
	// SuggestReadOnly: safe to offer as read-only (a read the profile or its words recognise).
	SuggestReadOnly bool `json:"suggest_read_only"`
}

// Report compares what the server lists with what the profile expects.
type Report struct {
	Profile string   `json:"profile"`
	Lines   []Line   `json:"lines"`
	Missing []string `json:"missing"` // expected tool ids no live tool matches
}

// Compare builds the report.
func Compare(profileID string, live []LiveTool) (Report, bool) {
	p, ok := Get(profileID)
	if !ok {
		return Report{}, false
	}
	rep := Report{Profile: p.ID, Lines: []Line{}, Missing: []string{}}
	seen := map[string]bool{}
	for _, t := range live {
		r := Classify(p.ID, t.Name, t.Description)
		l := Line{Name: t.Name, Result: r, Marked: Write, SuggestReadOnly: r.Kind == Read}
		if t.ReadOnly {
			l.Marked = Read
			l.Conflict = r.Kind != Read
		}
		if r.ToolID != "" {
			seen[r.ToolID] = true
		}
		rep.Lines = append(rep.Lines, l)
	}
	for _, t := range p.Tools {
		if !seen[t.ID] && len(t.Aliases) > 0 {
			rep.Missing = append(rep.Missing, t.ID)
		}
	}
	sort.Strings(rep.Missing)
	rep.Missing = dedupe(rep.Missing)
	return rep, true
}

func dedupe(s []string) []string {
	out := s[:0]
	for i, v := range s {
		if i == 0 || v != s[i-1] {
			out = append(out, v)
		}
	}
	return out
}
