package erpprofiles

// CRM profiles (ventas-y-servicio.md, C3): Salesforce, HubSpot, Dynamics 365 Sales, Zoho CRM and Pipedrive. Like the ERP
// ones they are not integrations: they say how the company's OWN MCP server or API for that CRM is used. Reads are
// reads; every write is only ever a PROPOSED CHANGE that the owner of the record approves (internal/crmsync), so none
// of these writes is "critical" for the segregation-of-duties ledger, but none can be marked read-only either.

func crmCommon(extra ...Tool) []Tool {
	base := []Tool{
		rd("account.read", "account", nil, "get", "account"),
		rd("contact.read", "contact", nil, "get", "contact"),
		rd("opportunity.read", "opportunity", nil, "get", "opportunity"),
		rd("activity.read", "activity", nil, "list", "activity"),
		wr("opportunity.write", "opportunity", nil, "update", "opportunity"),
		wr("account.write", "account", nil, "update", "account"),
		wr("contact.write", "contact", nil, "update", "contact"),
		wr("activity.write", "activity", nil, "create", "task"),
		wr("record.delete", "record", nil, "delete", "record"),
	}
	return append(extra, base...)
}

func crmFields(owner, stage, amount, closeDate, nextStep string) []Field {
	return []Field{
		{"opportunity_owner", owner}, {"stage", stage}, {"amount", amount}, {"close_date", closeDate},
		{"next_step", nextStep}, {"currency", "currency"},
	}
}

func init() {
	registry = append(registry,
		Profile{
			ID: "salesforce", Name: "Salesforce", Vendor: "Salesforce",
			Tools: crmCommon(
				rd("query.read", "query", []string{"soql_query", "run_soql", "sosl_search", "query_records"}),
				rd("opportunity.read", "opportunity", []string{"get_opportunity", "list_opportunities", "search_opportunities"}),
				rd("account.read", "account", []string{"get_account", "list_accounts", "search_accounts"}),
				rd("contact.read", "contact", []string{"get_contact", "list_contacts", "search_contacts"}),
				rd("activity.read", "activity", []string{"list_activities", "get_task", "list_tasks", "list_events"}),
				wr("opportunity.write", "opportunity", []string{"update_opportunity", "create_opportunity"}),
				wr("account.write", "account", []string{"update_account", "create_account"}),
				wr("contact.write", "contact", []string{"update_contact", "create_contact"}),
				wr("activity.write", "activity", []string{"create_task", "log_call", "create_event", "log_activity"}),
			),
			Fields: crmFields("Opportunity.OwnerId", "StageName", "Amount", "CloseDate", "NextStep"),
			Events: []Event{{"opportunity.updated", "opportunity"}, {"opportunity.stage_changed", "opportunity"}, {"account.changed", "account"}},
		},
		Profile{
			ID: "hubspot", Name: "HubSpot CRM", Vendor: "HubSpot",
			Tools: crmCommon(
				rd("query.read", "query", []string{"search_crm_objects", "crm_search"}),
				rd("opportunity.read", "opportunity", []string{"get_deal", "list_deals", "search_deals"}),
				rd("account.read", "account", []string{"get_company", "list_companies", "search_companies"}),
				rd("contact.read", "contact", []string{"get_contact", "list_contacts", "search_contacts"}),
				rd("activity.read", "activity", []string{"list_engagements", "list_tasks", "get_engagement"}),
				wr("opportunity.write", "opportunity", []string{"update_deal", "create_deal"}),
				wr("account.write", "account", []string{"update_company", "create_company"}),
				wr("contact.write", "contact", []string{"update_contact", "create_contact"}),
				wr("activity.write", "activity", []string{"create_task", "create_note", "log_engagement"}),
			),
			Fields: crmFields("hubspot_owner_id", "dealstage", "amount", "closedate", "hs_next_step"),
			Events: []Event{{"deal.propertyChange", "opportunity"}, {"deal.creation", "opportunity"}, {"company.propertyChange", "account"}},
		},
		Profile{
			ID: "dynamics365_sales", Name: "Microsoft Dynamics 365 Sales", Vendor: "Microsoft",
			Tools: crmCommon(
				rd("query.read", "query", []string{"read_query", "list_tables", "describe_table", "search_data"}),
				rd("opportunity.read", "opportunity", []string{"get_opportunity", "list_opportunities"}),
				rd("account.read", "account", []string{"get_account", "list_accounts"}),
				rd("contact.read", "contact", []string{"get_contact", "list_contacts"}),
				rd("activity.read", "activity", []string{"list_activities", "list_appointments", "list_phonecalls"}),
				wr("opportunity.write", "opportunity", []string{"update_opportunity", "create_opportunity"}),
				wr("account.write", "account", []string{"update_account", "create_account"}),
				wr("contact.write", "contact", []string{"update_contact", "create_contact"}),
				wr("activity.write", "activity", []string{"create_task", "create_phonecall", "create_appointment"}),
			),
			Fields: crmFields("ownerid", "stepname", "estimatedvalue", "estimatedclosedate", "description"),
			Events: []Event{{"opportunity.updated", "opportunity"}, {"account.updated", "account"}},
		},
		Profile{
			ID: "zoho_crm", Name: "Zoho CRM", Vendor: "Zoho",
			Tools: crmCommon(
				rd("query.read", "query", []string{"coql_query", "search_records_coql"}),
				rd("opportunity.read", "opportunity", []string{"get_deals", "list_deals", "search_deals"}),
				rd("account.read", "account", []string{"get_accounts", "list_accounts", "search_accounts"}),
				rd("contact.read", "contact", []string{"get_contacts", "list_contacts", "search_contacts"}),
				rd("activity.read", "activity", []string{"list_activities", "get_tasks", "list_calls"}),
				wr("opportunity.write", "opportunity", []string{"update_deal", "create_deal"}),
				wr("account.write", "account", []string{"update_account", "create_account"}),
				wr("contact.write", "contact", []string{"update_contact", "create_contact"}),
				wr("activity.write", "activity", []string{"create_task", "create_call", "create_note"}),
			),
			Fields: crmFields("Owner", "Stage", "Amount", "Closing_Date", "Next_Step"),
			Events: []Event{{"deal.updated", "opportunity"}, {"account.updated", "account"}},
		},
		Profile{
			ID: "pipedrive", Name: "Pipedrive", Vendor: "Pipedrive",
			Tools: crmCommon(
				rd("opportunity.read", "opportunity", []string{"get_deal", "list_deals", "search_deals"}),
				rd("account.read", "account", []string{"get_organization", "list_organizations", "search_organizations"}),
				rd("contact.read", "contact", []string{"get_person", "list_persons", "search_persons"}),
				rd("activity.read", "activity", []string{"list_activities", "get_activity"}),
				wr("opportunity.write", "opportunity", []string{"update_deal", "create_deal"}),
				wr("account.write", "account", []string{"update_organization", "create_organization"}),
				wr("contact.write", "contact", []string{"update_person", "create_person"}),
				wr("activity.write", "activity", []string{"create_activity", "create_note"}),
			),
			Fields: crmFields("user_id", "stage_id", "value", "expected_close_date", "next_activity_subject"),
			Events: []Event{{"deal.updated", "opportunity"}, {"deal.added", "opportunity"}},
		},
	)
}
