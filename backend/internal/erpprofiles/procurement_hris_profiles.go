package erpprofiles

// Procurement suites (SAP Ariba, Coupa, Jaggaer) and HRIS / ATS systems (Workday, SuccessFactors, BambooHR, Factorial,
// Personio; Greenhouse, Lever, iCIMS) — P7 and H12 of the completeness audit. Like the ERP and CRM profiles they are NOT
// integrations: they say how the company's OWN MCP server or API for that system is used. Reads are reads; every write
// is a PROPOSED action that goes through mcp.act and waits for a person to approve it. A tool that writes can never be
// marked read-only on a connection that uses one of these profiles (classify.go).
//
// Procurement: the sensitive writes (supplier master, bank data, payments) carry their duty to the segregation-of-duties
// ledger like in the ERPs. Orders, requisitions, sourcing events and invoices are ordinary writes.
//
// HRIS / ATS: nothing here reads or writes compensation, bank or identity numbers of employees; a tool the server exposes
// for that is not in the profile, so it classifies by its verb and, when it writes, as a write (fail closed). The
// permissions of each person are applied by the connection, as everywhere: the agent reads only what that person may.

func procCommon(extra ...Tool) []Tool {
	return common(extra...)
}

func init() {
	registry = append(registry,
		Profile{
			ID: "sap_ariba", Name: "SAP Ariba", Vendor: "SAP",
			Tools: procCommon(
				rd("requisition.read", "requisition", []string{"get_requisition", "list_requisitions", "search_requisitions"}),
				rd("purchase_order.read", "purchase_order", []string{"get_purchase_order", "list_purchase_orders", "search_purchase_orders"}),
				rd("sourcing_event.read", "sourcing_event", []string{"get_sourcing_event", "list_sourcing_events", "get_sourcing_project", "list_sourcing_projects"}),
				rd("contract.read", "contract", []string{"get_contract_workspace", "list_contract_workspaces", "get_contract", "list_contracts"}),
				rd("supplier.read", "supplier_master", []string{"get_supplier", "list_suppliers", "search_suppliers", "get_supplier_profile"}),
				rd("invoice.read", "invoice", []string{"get_invoice", "list_invoices", "search_invoices"}),
				wr("requisition.write", "requisition", []string{"create_requisition", "submit_requisition", "approve_requisition"}),
				wr("purchase_order.write", "purchase_order", []string{"create_purchase_order", "update_purchase_order", "approve_purchase_order"}),
				wr("sourcing_event.write", "sourcing_event", []string{"create_sourcing_event", "update_sourcing_event", "close_sourcing_event"}),
				wr("invoice.write", "invoice", []string{"create_invoice", "approve_invoice", "reject_invoice"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"create_supplier", "update_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_bank_details", "create_bank_account"}),
			),
			Fields: []Field{
				{"supplier_id", "SystemID / ANID"}, {"supplier_tax_id", "TaxID"}, {"bank_account", "BankAccount"}, {"requisition_id", "RequisitionId"},
				{"purchase_order_id", "OrderId"}, {"amount", "TotalCost"}, {"currency", "Currency"}, {"cost_center", "CostCenter"},
				{"commodity", "CommodityCode"}, {"contract_id", "ContractId"}, {"expiry_date", "ExpirationDate"},
			},
			Events: []Event{{"requisition.approved", "requisition"}, {"purchase_order.created", "purchase_order"}, {"contract.expiring", "contract"}, {"supplier.changed", "supplier_master"}},
		},
		Profile{
			ID: "coupa", Name: "Coupa", Vendor: "Coupa",
			Tools: procCommon(
				rd("requisition.read", "requisition", []string{"get_requisition", "list_requisitions", "search_requisitions"}),
				rd("purchase_order.read", "purchase_order", []string{"get_purchase_order", "list_purchase_orders", "search_purchase_orders"}),
				rd("contract.read", "contract", []string{"get_contract", "list_contracts", "search_contracts"}),
				rd("supplier.read", "supplier_master", []string{"get_supplier", "list_suppliers", "search_suppliers"}),
				rd("invoice.read", "invoice", []string{"get_invoice", "list_invoices", "search_invoices"}),
				rd("budget.read", "budget", []string{"get_budget_line", "list_budget_lines", "list_budgets"}),
				rd("expense.read", "expense", []string{"get_expense_report", "list_expense_reports"}),
				wr("requisition.write", "requisition", []string{"create_requisition", "submit_requisition", "approve_requisition"}),
				wr("purchase_order.write", "purchase_order", []string{"create_purchase_order", "update_purchase_order", "approve_purchase_order"}),
				wr("invoice.write", "invoice", []string{"create_invoice", "approve_invoice", "reject_invoice"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"create_supplier", "update_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_bank_details", "create_bank_account"}),
				crit("payment.create", "payment", DutyPayment, "payment_approval", []string{"create_payment", "run_payment_proposal"}),
			),
			Fields: []Field{
				{"supplier_id", "supplier.id"}, {"supplier_tax_id", "supplier.tax-id"}, {"bank_account", "remit-to-address / bank-account"}, {"requisition_id", "requisition-header.id"},
				{"purchase_order_id", "order-header.id"}, {"amount", "total"}, {"currency", "currency.code"}, {"cost_center", "account.segment"},
				{"contract_id", "contract.id"}, {"expiry_date", "end-date"},
			},
			Events: []Event{{"requisition.approved", "requisition"}, {"purchase_order.issued", "purchase_order"}, {"invoice.approved", "invoice"}, {"contract.expiring", "contract"}},
		},
		Profile{
			ID: "jaggaer", Name: "JAGGAER", Vendor: "JAGGAER",
			Tools: procCommon(
				rd("sourcing_event.read", "sourcing_event", []string{"get_rfx", "list_rfx", "get_auction", "list_auctions"}),
				rd("requisition.read", "requisition", []string{"get_requisition", "list_requisitions"}),
				rd("purchase_order.read", "purchase_order", []string{"get_purchase_order", "list_purchase_orders"}),
				rd("contract.read", "contract", []string{"get_contract", "list_contracts", "search_contracts"}),
				rd("supplier.read", "supplier_master", []string{"get_supplier", "list_suppliers", "search_suppliers", "get_supplier_scorecard"}),
				rd("invoice.read", "invoice", []string{"get_invoice", "list_invoices"}),
				wr("sourcing_event.write", "sourcing_event", []string{"create_rfx", "update_rfx", "close_rfx"}),
				wr("requisition.write", "requisition", []string{"create_requisition", "submit_requisition", "approve_requisition"}),
				wr("purchase_order.write", "purchase_order", []string{"create_purchase_order", "update_purchase_order", "approve_purchase_order"}),
				wr("contract.write", "contract", []string{"create_contract", "update_contract"}),
				crit("supplier.write", "supplier_master", DutySupplierMaster, "", []string{"create_supplier", "update_supplier"}),
				crit("bank_account.write", "bank_account", DutyBankData, "bank_approval", []string{"update_bank_details", "create_bank_account"}),
			),
			Fields: []Field{
				{"supplier_id", "SupplierId"}, {"supplier_tax_id", "TaxId"}, {"bank_account", "BankAccount"}, {"requisition_id", "RequisitionId"},
				{"purchase_order_id", "PurchaseOrderId"}, {"amount", "TotalAmount"}, {"currency", "CurrencyCode"}, {"contract_id", "ContractId"},
				{"expiry_date", "EndDate"}, {"sourcing_event_id", "RfxId"},
			},
			Events: []Event{{"rfx.closed", "sourcing_event"}, {"purchase_order.created", "purchase_order"}, {"contract.expiring", "contract"}, {"supplier.changed", "supplier_master"}},
		},
	)
	registry = append(registry, hrisProfiles()...)
}

// hrisCommon is what every HRIS profile expects. The compensation, bank and identity numbers of employees are deliberately
// not tools of the profile.
func hrisCommon(extra ...Tool) []Tool {
	base := []Tool{
		rd("employee.read", "employee", nil, "get", "employee"),
		rd("position.read", "position", nil, "list", "position"),
		rd("time_off.read", "time_off", nil, "list", "leave"),
		wr("employee.write", "employee", nil, "update", "employee"),
		wr("time_off.write", "time_off", nil, "create", "leave"),
		wr("record.delete", "record", nil, "delete", "record"),
	}
	return append(extra, base...)
}

func hrisFields(id, manager, dept, start, status string) []Field {
	return []Field{{"employee_id", id}, {"manager", manager}, {"department", dept}, {"start_date", start}, {"status", status}}
}

func hrisProfiles() []Profile {
	return []Profile{
		{
			ID: "workday", Name: "Workday HCM", Vendor: "Workday",
			Tools: hrisCommon(
				rd("employee.read", "employee", []string{"get_worker", "list_workers", "search_workers"}),
				rd("organization.read", "organization", []string{"get_organization", "list_organizations", "list_supervisory_organizations"}),
				rd("position.read", "position", []string{"get_position", "list_positions", "get_job_requisition", "list_job_requisitions"}),
				rd("time_off.read", "time_off", []string{"list_absence_requests", "get_absence_balance", "list_time_off"}),
				wr("employee.write", "employee", []string{"update_worker", "update_contact_information"}),
				wr("time_off.write", "time_off", []string{"create_absence_request", "approve_absence_request"}),
				wr("position.write", "position", []string{"create_job_requisition", "update_job_requisition"}),
			),
			Fields: hrisFields("Employee_ID / Worker_ID", "Manager_Reference", "Supervisory_Organization", "Hire_Date", "Worker_Status"),
			Events: []Event{{"worker.hired", "employee"}, {"worker.terminated", "employee"}, {"absence_request.approved", "time_off"}},
		},
		{
			ID: "successfactors", Name: "SAP SuccessFactors", Vendor: "SAP",
			Tools: hrisCommon(
				rd("employee.read", "employee", []string{"get_employee", "list_employees", "search_employees"}),
				rd("position.read", "position", []string{"get_position", "list_positions", "list_job_requisitions", "get_job_requisition"}),
				rd("time_off.read", "time_off", []string{"get_time_off_request", "list_time_off_requests", "get_time_account"}),
				wr("employee.write", "employee", []string{"update_employee", "update_personal_information"}),
				wr("time_off.write", "time_off", []string{"create_time_off_request", "approve_time_off_request"}),
				wr("position.write", "position", []string{"create_position", "update_position"}),
			),
			Fields: hrisFields("userId / personIdExternal", "managerId", "department", "startDate", "emplStatus"),
			Events: []Event{{"employee.hired", "employee"}, {"employee.terminated", "employee"}, {"time_off.approved", "time_off"}},
		},
		{
			ID: "bamboohr", Name: "BambooHR", Vendor: "BambooHR",
			Tools: hrisCommon(
				rd("employee.read", "employee", []string{"get_employee", "list_employees", "get_employee_directory"}),
				rd("time_off.read", "time_off", []string{"get_time_off_requests", "list_time_off_types", "get_whos_out"}),
				wr("employee.write", "employee", []string{"update_employee", "create_employee"}),
				wr("time_off.write", "time_off", []string{"create_time_off_request", "approve_time_off_request"}),
			),
			Fields: hrisFields("id", "supervisorId", "department", "hireDate", "status"),
			Events: []Event{{"employee.created", "employee"}, {"employee.updated", "employee"}, {"time_off.requested", "time_off"}},
		},
		{
			ID: "factorial", Name: "Factorial", Vendor: "Factorial",
			Tools: hrisCommon(
				rd("employee.read", "employee", []string{"get_employee", "list_employees", "list_teams"}),
				rd("time_off.read", "time_off", []string{"list_leaves", "get_leave", "list_leave_types"}),
				wr("employee.write", "employee", []string{"update_employee", "create_employee"}),
				wr("time_off.write", "time_off", []string{"create_leave", "approve_leave"}),
			),
			Fields: hrisFields("id", "manager_id", "team_ids", "start_date", "status"),
			Events: []Event{{"employee.created", "employee"}, {"leave.approved", "time_off"}},
		},
		{
			ID: "personio", Name: "Personio", Vendor: "Personio",
			Tools: hrisCommon(
				rd("employee.read", "employee", []string{"get_employee", "list_employees", "search_employees"}),
				rd("time_off.read", "time_off", []string{"list_absences", "get_absence", "list_absence_types"}),
				rd("attendance.read", "attendance", []string{"list_attendances", "get_attendance"}),
				wr("employee.write", "employee", []string{"update_employee", "create_employee"}),
				wr("time_off.write", "time_off", []string{"create_absence"}),
			),
			Fields: hrisFields("id", "supervisor", "department", "hire_date", "status"),
			Events: []Event{{"employee.created", "employee"}, {"absence.approved", "time_off"}},
		},
		// Applicant tracking
		{
			ID: "greenhouse", Name: "Greenhouse", Vendor: "Greenhouse",
			Tools: atsCommon(
				rd("candidate.read", "candidate", []string{"get_candidate", "list_candidates", "search_candidates"}),
				rd("job.read", "job", []string{"get_job", "list_jobs", "get_job_stages"}),
				rd("application.read", "application", []string{"get_application", "list_applications"}),
				rd("offer.read", "offer", []string{"get_offer", "list_offers"}),
				wr("candidate.write", "candidate", []string{"create_candidate", "update_candidate", "add_note"}),
				wr("application.write", "application", []string{"move_application_stage", "reject_application"}),
				wr("offer.write", "offer", []string{"create_offer", "update_offer"}),
			),
			Fields: atsFields("candidate.id", "application.id", "job.id", "current_stage", "offer.starts_at"),
			Events: []Event{{"application.created", "application"}, {"application.stage_changed", "application"}, {"offer.created", "offer"}},
		},
		{
			ID: "lever", Name: "Lever", Vendor: "Lever",
			Tools: atsCommon(
				rd("candidate.read", "candidate", []string{"get_opportunity", "list_opportunities", "search_opportunities"}),
				rd("job.read", "job", []string{"get_posting", "list_postings"}),
				rd("application.read", "application", []string{"list_applications", "get_application"}),
				rd("offer.read", "offer", []string{"list_offers", "get_offer"}),
				wr("candidate.write", "candidate", []string{"create_opportunity", "update_opportunity", "add_note", "archive_opportunity"}),
				wr("application.write", "application", []string{"update_opportunity_stage"}),
				wr("offer.write", "offer", []string{"create_offer"}),
			),
			Fields: atsFields("opportunity.id", "application.id", "posting.id", "stage", "offer.startDate"),
			Events: []Event{{"candidate.hired", "candidate"}, {"candidate.stage_changed", "candidate"}, {"application.created", "application"}},
		},
		{
			ID: "icims", Name: "iCIMS", Vendor: "iCIMS",
			Tools: atsCommon(
				rd("candidate.read", "candidate", []string{"get_person", "list_people", "search_people"}),
				rd("job.read", "job", []string{"get_job", "list_jobs", "search_jobs"}),
				rd("application.read", "application", []string{"get_applicant_workflow", "list_applicant_workflows"}),
				rd("offer.read", "offer", []string{"get_offer", "list_offers"}),
				wr("candidate.write", "candidate", []string{"create_person", "update_person", "add_note"}),
				wr("application.write", "application", []string{"update_applicant_workflow", "reject_applicant"}),
				wr("offer.write", "offer", []string{"create_offer"}),
			),
			Fields: atsFields("person.id", "applicantworkflow.id", "job.id", "status", "offer.startdate"),
			Events: []Event{{"applicantworkflow.created", "application"}, {"applicantworkflow.status_changed", "application"}, {"offer.created", "offer"}},
		},
	}
}

func atsCommon(extra ...Tool) []Tool {
	base := []Tool{
		rd("candidate.read", "candidate", nil, "get", "candidate"),
		rd("job.read", "job", nil, "list", "job"),
		wr("candidate.write", "candidate", nil, "update", "candidate"),
		wr("record.delete", "record", nil, "delete", "record"),
	}
	return append(extra, base...)
}

func atsFields(candidate, application, job, stage, start string) []Field {
	return []Field{{"candidate_id", candidate}, {"application_id", application}, {"job_id", job}, {"stage", stage}, {"start_date", start}}
}
