package erpprofiles

// ITSM profiles (change 8 of docs/auditoria-negocio/departamentos/operaciones-y-ti.md): ServiceNow, Jira Service Management
// and Freshservice, on the same machinery as the ERP profiles. They are NOT integrations: they say how the company's OWN MCP
// server (or API) for that ITSM is used through the existing connection.
//
//   - reading tickets, changes and knowledge articles is a read (mcp.read);
//   - creating or updating a ticket, adding a note, resolving, creating or approving a change are WRITES: they go through
//     mcp.act, which always asks a person, and a tool that writes can never be marked read-only on a connection that uses
//     the profile (Classify never trusts the label);
//   - none of them is «critical» in the segregation-of-duties sense (no money, no supplier or bank data), so they carry no duty.
//
// The ITSM stays the system of record: our chat hands a ticket over (internal/opsit/itsm.go), it does not replace it.

// itsm builds the tools every ITSM profile expects, with the aliases of each product.
func itsm(a itsmAliases) []Tool {
	return []Tool{
		rd("ticket.read", "ticket", a.get),
		rd("ticket.search", "ticket", a.search),
		rd("change.read", "change", a.getChange),
		rd("kb.read", "knowledge", a.kb),
		wr("ticket.create", "ticket", a.create),
		wr("ticket.update", "ticket", a.update),
		wr("ticket.comment", "ticket", a.comment),
		wr("ticket.resolve", "ticket", a.resolve),
		wr("change.create", "change", a.createChange),
		wr("change.update", "change", a.updateChange),
		wr("change.approve", "change", a.approveChange),
	}
}

type itsmAliases struct {
	get, search, getChange, kb, create, update, comment, resolve, createChange, updateChange, approveChange []string
}

func init() {
	registry = append(registry,
		Profile{
			ID: "servicenow", Name: "ServiceNow", Vendor: "ServiceNow",
			Tools: itsm(itsmAliases{
				get:           []string{"get_incident", "get_record", "get_ticket"},
				search:        []string{"list_incidents", "search_incidents", "query_table", "query_records"},
				getChange:     []string{"get_change_request", "list_change_requests"},
				kb:            []string{"search_knowledge", "get_knowledge_article", "search_kb"},
				create:        []string{"create_incident", "create_request", "create_record"},
				update:        []string{"update_incident", "update_record", "assign_incident"},
				comment:       []string{"add_work_note", "add_comment", "add_additional_comment"},
				resolve:       []string{"resolve_incident", "close_incident"},
				createChange:  []string{"create_change_request"},
				updateChange:  []string{"update_change_request", "schedule_change"},
				approveChange: []string{"approve_change_request", "approve_change", "reject_change_request"},
			}),
			Fields: []Field{
				{"short_description", "short_description"}, {"description", "description"}, {"requester", "caller_id"}, {"category", "category"},
				{"priority", "priority (1 critical .. 5 planning)"}, {"impact", "impact"}, {"urgency", "urgency"}, {"service", "business_service / cmdb_ci"},
				{"assignment_group", "assignment_group"}, {"ticket_id", "number"}, {"status", "state"},
			},
			Events: []Event{{"incident.created", "ticket"}, {"incident.resolved", "ticket"}, {"change.approved", "change"}, {"sla.breached", "ticket"}},
		},
		Profile{
			ID: "jira_service_management", Name: "Jira Service Management", Vendor: "Atlassian",
			Tools: itsm(itsmAliases{
				get:           []string{"get_issue", "get_request", "jira_get_issue", "get_customer_request"},
				search:        []string{"search_issues", "list_requests", "jira_search", "search_requests"},
				getChange:     []string{"get_change", "list_changes"},
				kb:            []string{"search_knowledge_base", "search_articles", "get_article"},
				create:        []string{"create_issue", "create_request", "jira_create_issue", "create_customer_request"},
				update:        []string{"update_issue", "edit_issue", "assign_issue", "jira_update_issue"},
				comment:       []string{"add_comment", "jira_add_comment", "add_internal_note"},
				resolve:       []string{"transition_issue", "resolve_issue", "jira_transition_issue"},
				createChange:  []string{"create_change"},
				updateChange:  []string{"update_change"},
				approveChange: []string{"approve_request", "answer_approval", "approve_change"},
			}),
			Fields: []Field{
				{"short_description", "summary"}, {"description", "description"}, {"requester", "reporter (customer)"}, {"category", "request type (requestTypeId)"},
				{"priority", "priority (Highest .. Lowest)"}, {"impact", "Impact (custom field)"}, {"urgency", "Urgency (custom field)"}, {"service", "Affected services"},
				{"assignment_group", "Assignee / Team"}, {"ticket_id", "key"}, {"status", "status"},
			},
			Events: []Event{{"issue.created", "ticket"}, {"issue.transitioned", "ticket"}, {"approval.completed", "change"}, {"sla.breached", "ticket"}},
		},
		Profile{
			ID: "freshservice", Name: "Freshservice", Vendor: "Freshworks",
			Tools: itsm(itsmAliases{
				get:           []string{"get_ticket", "view_ticket"},
				search:        []string{"list_tickets", "filter_tickets", "search_tickets"},
				getChange:     []string{"get_change", "list_changes"},
				kb:            []string{"list_solution_articles", "search_solution_articles", "get_solution_article"},
				create:        []string{"create_ticket", "create_service_request"},
				update:        []string{"update_ticket", "assign_ticket"},
				comment:       []string{"add_note", "reply_ticket", "add_ticket_note"},
				resolve:       []string{"close_ticket", "resolve_ticket"},
				createChange:  []string{"create_change"},
				updateChange:  []string{"update_change"},
				approveChange: []string{"approve_change", "reject_change"},
			}),
			Fields: []Field{
				{"short_description", "subject"}, {"description", "description"}, {"requester", "email / requester_id"}, {"category", "category"},
				{"priority", "priority (1 low .. 4 urgent)"}, {"impact", "impact (1 low .. 3 high)"}, {"urgency", "urgency (1 low .. 3 high)"}, {"service", "department_id / assets"},
				{"assignment_group", "group_id"}, {"ticket_id", "id"}, {"status", "status (2 open .. 5 closed)"},
			},
			Events: []Event{{"ticket.created", "ticket"}, {"ticket.resolved", "ticket"}, {"change.approved", "change"}, {"sla.breached", "ticket"}},
		},
	)
}

// NativeFields maps canonical field names to what the profile's ITSM calls them: the keys of the arguments a ticket is
// created with. Only the plain field name is returned (the first word of the hint), never a free text.
func (p Profile) NativeField(canonical string) (string, bool) {
	for _, f := range p.Fields {
		if f.Canonical == canonical {
			return f.Native, true
		}
	}
	return "", false
}

// IsITSM says whether the profile is one of the ITSM profiles.
func IsITSM(id string) bool {
	p, ok := Get(id)
	if !ok {
		return false
	}
	for _, t := range p.Tools {
		if t.ID == "ticket.create" {
			return true
		}
	}
	return false
}
