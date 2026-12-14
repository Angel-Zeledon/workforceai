package erpprofiles

// More ERPs a large company in Latin America and Spain runs: CONTPAQi, Aspel, SAP Business One, Oracle Fusion / E-Business
// Suite, Microsoft Dynamics 365 Business Central, Sage and A3. Same rules as the first four (profiles.go): a profile is
// not an integration, it only says how the company's own MCP tools are read.
//
// Each profile lists what the ERP does in purchase to pay, because the duties of that flow reach the segregation-of-duties
// ledger (policy/sod.go): requisition and order, approving the order, goods receipt, supplier invoice and payment.
// In the risk classes of the gateway (connections/riskclass.go) that means: every read is READ once the admin approves it,
// every write is WRITE (a person approves each call) and a payment or a delete is DESTRUCTIVE (a person approves it every
// time, whatever the autonomy). Nothing here lowers that; a test walks every alias of every profile and checks it.

// Duties of purchase to pay (the values of policy.Duty).
const (
	DutyRequisition     = "requisition"
	DutyPOApprove       = "po_approval"
	DutyGoodsReceipt    = "goods_receipt"
	DutyInvoiceRegister = "invoice_register"
)

// p2p is what every purchase-to-pay ERP is expected to expose: the order, its approval, the receipt and the invoice.
func p2p(order, approve, receipt, invoice []string) []Tool {
	return []Tool{
		crit("purchase_order.write", "purchase_order", DutyRequisition, "po_approval", order),
		crit("purchase_order.approve", "purchase_order", DutyPOApprove, "po_approval", approve),
		crit("goods_receipt.post", "goods_receipt", DutyGoodsReceipt, "goods_receipt", receipt),
		crit("supplier_invoice.write", "invoice", DutyInvoiceRegister, "invoice_register", invoice),
	}
}

func init() {
	registry = append(registry,
		Profile{
			ID: "contpaqi", Name: "CONTPAQi", Vendor: "CONTPAQi",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "crear_orden_compra", "update_purchase_order"},
				[]string{"approve_purchase_order", "aprobar_orden_compra", "release_purchase_order"},
				[]string{"post_goods_receipt", "registrar_recepcion", "create_goods_receipt"},
				[]string{"create_supplier_invoice", "registrar_factura_compra", "post_supplier_invoice"}),
				rd("poliza.read", "journal_entry", []string{"get_poliza", "list_polizas", "get_account_balance", "get_saldo_cuenta"}),
				rd("catalog.read", "record", []string{"list_cuentas", "list_productos", "get_documento", "list_documentos", "get_cfdi", "list_cfdi"}),
				rd("supplier.read", "supplier_master", []string{"get_proveedor", "list_proveedores", "get_supplier", "list_suppliers"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"create_poliza", "crear_poliza", "post_poliza", "contabilizar_poliza"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"register_payment", "registrar_pago", "create_payment", "registrar_pago_proveedor"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"alta_proveedor", "create_proveedor", "update_proveedor", "create_supplier", "update_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_cuenta_bancaria", "alta_cuenta_bancaria", "update_supplier_bank_account"}),
				wr("cfdi.stamp", "invoice", []string{"timbrar_cfdi", "stamp_cfdi", "cancel_cfdi"}),
			)...),
			Fields: []Field{
				{"supplier_id", "Código de proveedor"}, {"supplier_tax_id", "RFC"}, {"bank_account", "Cuenta bancaria / CLABE"},
				{"company_code", "Empresa (base de datos)"}, {"posting_date", "Fecha de la póliza"}, {"amount", "Importe"}, {"currency", "Moneda"},
				{"gl_account", "Cuenta contable"}, {"cost_center", "Segmento de negocio"}, {"fiscal_period", "Ejercicio y periodo"},
			},
			Events: []Event{{"poliza.created", "journal_entry"}, {"cfdi.received", "invoice"}, {"payment.registered", "payment"}, {"proveedor.changed", "supplier_master"}},
		},
		Profile{
			ID: "aspel", Name: "Aspel (SAE, COI, Banco)", Vendor: "Aspel",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "crear_orden_compra", "update_purchase_order"},
				[]string{"approve_purchase_order", "aprobar_orden_compra", "autorizar_orden_compra"},
				[]string{"post_goods_receipt", "registrar_recepcion", "create_receipt"},
				[]string{"create_supplier_invoice", "registrar_factura_compra", "create_vendor_bill"}),
				rd("poliza.read", "journal_entry", []string{"get_poliza", "list_polizas", "get_account_balance"}),
				rd("record.read", "record", []string{"list_cuentas", "get_documento", "list_documentos", "list_movimientos_banco", "get_cfdi"}),
				rd("supplier.read", "supplier_master", []string{"get_proveedor", "list_proveedores"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"create_poliza", "crear_poliza", "contabilizar_poliza"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"registrar_pago", "registrar_pago_proveedor", "create_payment", "create_bank_transfer"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"alta_proveedor", "update_proveedor", "create_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_cuenta_bancaria", "alta_cuenta_bancaria"}),
			)...),
			Fields: []Field{
				{"supplier_id", "Clave de proveedor (SAE)"}, {"supplier_tax_id", "RFC"}, {"bank_account", "Cuenta / CLABE (Banco)"},
				{"company_code", "Empresa"}, {"posting_date", "Fecha de la póliza (COI)"}, {"amount", "Importe"}, {"currency", "Moneda"},
				{"gl_account", "Cuenta contable (COI)"}, {"cost_center", "Departamento / centro de costos"}, {"fiscal_period", "Ejercicio y periodo"},
			},
			Events: []Event{{"poliza.created", "journal_entry"}, {"factura_compra.registrada", "invoice"}, {"pago.registrado", "payment"}, {"proveedor.changed", "supplier_master"}},
		},
		Profile{
			ID: "sap_business_one", Name: "SAP Business One", Vendor: "SAP",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "update_purchase_order", "create_purchase_request"},
				[]string{"approve_purchase_order", "release_purchase_order", "approve_purchase_request"},
				[]string{"create_goods_receipt_po", "post_goods_receipt", "create_purchase_delivery_note"},
				[]string{"create_ap_invoice", "create_supplier_invoice", "post_purchase_invoice"}),
				rd("business_partner.read", "supplier_master", []string{"get_business_partner", "list_business_partners", "search_business_partners"}),
				rd("journal_entry.read", "journal_entry", []string{"list_journal_entries", "get_journal_entry", "get_account_balance"}),
				rd("query.read", "query", []string{"sql_query", "run_query", "service_layer_query", "list_items", "get_item"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"post_journal_entry", "create_journal_entry"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"create_outgoing_payment", "create_vendor_payment", "post_outgoing_payment"}),
				crit("business_partner.write", "supplier_master", DutySupplierMaster, "", []string{"create_business_partner", "update_business_partner", "create_supplier", "update_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_bp_bank_account", "update_bank_details", "create_bank_account"}),
			)...),
			Fields: []Field{
				{"supplier_id", "CardCode"}, {"supplier_tax_id", "FederalTaxID"}, {"bank_account", "BPBankAccounts (IBAN / AccountNo)"},
				{"company_code", "Company database"}, {"posting_date", "TaxDate / DocDate"}, {"amount", "DocTotal"}, {"currency", "DocCurrency"},
				{"gl_account", "AccountCode"}, {"cost_center", "CostingCode (distribution rule)"}, {"fiscal_period", "PostingPeriod"},
			},
			Events: []Event{{"purchase_order.approved", "purchase_order"}, {"ap_invoice.created", "invoice"}, {"payment.posted", "payment"}, {"business_partner.changed", "supplier_master"}},
		},
		Profile{
			ID: "oracle_fusion", Name: "Oracle Fusion Cloud / E-Business Suite", Vendor: "Oracle",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "create_requisition", "update_purchase_order", "create_purchase_requisition"},
				[]string{"approve_purchase_order", "approve_requisition", "release_purchase_order"},
				[]string{"create_receipt", "post_goods_receipt", "create_receiving_transaction"},
				[]string{"create_payables_invoice", "create_ap_invoice"}),
				rd("rest.read", "query", []string{"rest_query", "run_report", "run_bip_report", "get_resource", "list_resources"}),
				rd("supplier.read", "supplier_master", []string{"get_supplier", "list_suppliers", "search_suppliers"}),
				rd("journal_entry.read", "journal_entry", []string{"get_journal_batch", "list_journal_batches", "get_gl_balance"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"create_journal_batch", "post_journal_entry", "create_journal_entry"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"create_payables_payment", "create_payment", "submit_payment_process_request"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"create_supplier", "update_supplier", "create_supplier_site"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_supplier_bank_account", "create_external_bank_account"}),
			)...),
			Fields: []Field{
				{"supplier_id", "SupplierId / VENDOR_ID"}, {"supplier_tax_id", "TaxpayerId"}, {"bank_account", "External Bank Account"},
				{"company_code", "Business Unit / Ledger"}, {"posting_date", "AccountingDate / GL_DATE"}, {"amount", "InvoiceAmount"}, {"currency", "InvoiceCurrency"},
				{"gl_account", "Code Combination"}, {"cost_center", "Cost Center segment"}, {"fiscal_period", "Accounting Period"},
			},
			Events: []Event{{"payables_invoice.created", "invoice"}, {"purchase_order.approved", "purchase_order"}, {"payment.completed", "payment"}, {"supplier.changed", "supplier_master"}},
		},
		Profile{
			ID: "dynamics_business_central", Name: "Microsoft Dynamics 365 Business Central", Vendor: "Microsoft",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "update_purchase_order"},
				[]string{"release_purchase_order", "approve_purchase_order"},
				[]string{"post_purchase_receipt", "create_purchase_receipt", "receive_purchase_order"},
				[]string{"post_purchase_invoice", "create_purchase_invoice", "create_vendor_bill"}),
				rd("record.read", "record", []string{"get_record", "list_records", "odata_query", "list_companies", "get_item", "list_items"}),
				rd("vendor.read", "supplier_master", []string{"get_vendor", "list_vendors", "search_vendors"}),
				rd("journal_entry.read", "journal_entry", []string{"list_g_l_entries", "get_g_l_entry", "list_general_ledger_entries"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"post_general_journal", "create_general_journal_line", "post_journal"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"post_vendor_payment", "create_payment_journal_line", "create_vendor_payment"}),
				crit("vendor.write", "supplier_master", DutySupplierMaster, "", []string{"create_vendor", "update_vendor"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_vendor_bank_account", "create_vendor_bank_account"}),
			)...),
			Fields: []Field{
				{"supplier_id", "Vendor No."}, {"supplier_tax_id", "VAT Registration No."}, {"bank_account", "Vendor Bank Account (IBAN)"},
				{"company_code", "Company"}, {"posting_date", "Posting Date"}, {"amount", "Amount (LCY / Amount)"}, {"currency", "Currency Code"},
				{"gl_account", "G/L Account No."}, {"cost_center", "Dimension (Department)"}, {"fiscal_period", "Accounting Period"},
			},
			Events: []Event{{"purchase_invoice.posted", "invoice"}, {"purchase_order.released", "purchase_order"}, {"vendor_payment.posted", "payment"}, {"vendor.changed", "supplier_master"}},
		},
		Profile{
			ID: "sage", Name: "Sage (Intacct, 200, X3)", Vendor: "Sage",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "update_purchase_order", "create_purchase_requisition"},
				[]string{"approve_purchase_order", "release_purchase_order", "approve_requisition"},
				[]string{"create_receiver", "post_goods_receipt", "create_goods_receipt"},
				[]string{"create_ap_bill", "create_supplier_invoice", "post_purchase_invoice"}),
				rd("object.read", "query", []string{"query_objects", "get_object", "list_objects", "run_report"}),
				rd("vendor.read", "supplier_master", []string{"get_vendor", "list_vendors", "get_supplier", "list_suppliers"}),
				rd("journal_entry.read", "journal_entry", []string{"list_gl_entries", "get_gl_entry", "get_account_balance"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"create_gl_journal_entry", "post_journal_entry", "create_journal_entry"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"create_ap_payment", "create_payment", "post_vendor_payment"}),
				crit("vendor.write", "supplier_master", DutySupplierMaster, "", []string{"create_vendor", "update_vendor", "create_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_vendor_bank_account", "update_bank_details"}),
			)...),
			Fields: []Field{
				{"supplier_id", "VENDORID / BPR"}, {"supplier_tax_id", "TAXID / EUVATNUM"}, {"bank_account", "Vendor bank account (ACHACCOUNT / IBAN)"},
				{"company_code", "Entity / Company"}, {"posting_date", "WHENPOSTED / ACCDAT"}, {"amount", "TRX_TOTALENTERED / AMTATI"}, {"currency", "CURRENCY / CUR"},
				{"gl_account", "ACCOUNTNO / ACC"}, {"cost_center", "DEPARTMENTID / CCE"}, {"fiscal_period", "Period / FIY"},
			},
			Events: []Event{{"ap_bill.created", "invoice"}, {"purchase_order.approved", "purchase_order"}, {"ap_payment.posted", "payment"}, {"vendor.changed", "supplier_master"}},
		},
		Profile{
			ID: "a3", Name: "A3 (A3ERP, A3innuva)", Vendor: "Wolters Kluwer",
			Tools: common(append(p2p(
				[]string{"create_purchase_order", "crear_pedido_compra", "update_purchase_order"},
				[]string{"approve_purchase_order", "aprobar_pedido_compra", "release_purchase_order"},
				[]string{"post_goods_receipt", "registrar_albaran_compra", "create_purchase_delivery_note"},
				[]string{"create_supplier_invoice", "registrar_factura_compra", "create_vendor_bill"}),
				rd("asiento.read", "journal_entry", []string{"get_asiento", "list_asientos", "get_account_balance"}),
				rd("record.read", "record", []string{"list_cuentas", "get_documento", "list_documentos", "list_articulos"}),
				rd("supplier.read", "supplier_master", []string{"get_proveedor", "list_proveedores"}),
				crit("journal_entry.post", "journal_entry", DutyJournalPrepare, "journal_review", []string{"create_asiento", "crear_asiento", "contabilizar_asiento", "post_journal_entry"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"registrar_pago", "registrar_pago_proveedor", "create_payment", "emitir_transferencia"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"alta_proveedor", "update_proveedor", "create_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_cuenta_bancaria", "update_supplier_bank_account"}),
			)...),
			Fields: []Field{
				{"supplier_id", "Código de proveedor"}, {"supplier_tax_id", "NIF / CIF"}, {"bank_account", "IBAN"},
				{"company_code", "Empresa"}, {"posting_date", "Fecha del asiento"}, {"amount", "Importe"}, {"currency", "Divisa"},
				{"gl_account", "Cuenta contable (PGC)"}, {"cost_center", "Centro de coste"}, {"fiscal_period", "Ejercicio y periodo"},
			},
			Events: []Event{{"asiento.created", "journal_entry"}, {"factura_compra.registrada", "invoice"}, {"pago.registrado", "payment"}, {"proveedor.changed", "supplier_master"}},
		},
	)
}
