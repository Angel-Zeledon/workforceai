package tenantdata

import (
	"fmt"
	"regexp"
	"sort"
	"strings"
)

// The person-level view of the same discovery (GDPR articles 15 and 17 for ONE person, person.go).
//
// The organization tables are discovered from the catalog (schema.go) and nobody keeps a list of them; a person is
// referenced from them by soft columns (user_id, created_by, actor...), so those columns are CLASSIFIED here, once, and
// a guard fails when a new migration adds a column that looks like a reference to a person and is in none of the
// four places below:
//
//	PersonOwned            the row IS the person's (their chats, devices, preferences, assignments): it is deleted,
//	                       together with the rows that hang from it through foreign keys.
//	PersonAttribs          work product or record the company keeps (an approval, a quota request, a certificate, a
//	                       version): the reference is replaced by the pseudonym, the content stays.
//	automatic attribution  any text/jsonb column named *_by, author, actor or last_author is an attribution and is
//	                       replaced by the pseudonym (autoAttrib); that way a new created_by is covered at once.
//	NotPersonColumns       looks like a reference but is not one of an employee (an agent id, a customer contact...).
//
// The audit trail is handled apart (person_audit.go): its rows are kept, their personal fields pseudonymized.

// PersonRule selects the rows of a table that are the person's. Where is a predicate on alias t in which $1 is the
// user id, $2 the lower-cased e-mail and $3 the name of the person.
type PersonRule struct {
	Where string
	Why   string
}

// PersonOwned: the rows deleted for the person (and, through foreign keys, their descendants).
var PersonOwned = map[string]PersonRule{
	"academy_exams":             {"t.user_id = $1", "their exam attempts"},
	"academy_progress":          {"t.user_id = $1", "their course progress"},
	"agent_responsible":         {"t.user_id = $1", "the assignment of the person as responsible for an agent (the agent stays; the preview warns)"},
	"approval_absences":         {"t.user_id = $1", "their absence marks"},
	"away_marks":                {"t.user_id = $1", "their away status"},
	"calendar_feeds":            {"t.user_id = $1", "their calendar feed"},
	"chat_reads":                {"t.user_id = $1", "which chats they read"},
	"mcp_pending_confirmations": {"t.user_id = $1", "the destructive calls of their tools that wait for their confirmation (minutes)"},
	"compliance_delegates":      {"t.user_id = $1", "their delegated compliance access"},
	"conversations":             {"t.owner_id = $1", "their private chats"},
	"dept_champions":            {"t.user_id = $1", "their role as department champion"},
	"dept_week_one":             {"t.user_id = $1", "their first-week checkmarks"},
	"delegation_rules":          {"(t.from_type = 'person' AND t.from_id = $1) OR (t.to_type = 'person' AND t.to_id = $1) OR (t.approver_kind = 'person' AND t.approver_id = $1)", "delegation rules that name them"},
	"department_budget_owners":  {"t.user_id = $1", "their role as budget owner"},
	"directory_people":          {"t.user_id = $1", "their entry of the corporate directory"},
	"invitations":               {"lower(t.email) = $2", "pending invitations to their e-mail"},
	"scim_group_members":        {"t.user_id = $1", "their membership in groups of the company's directory"},
	"extdocs_user_conns":        {"t.user_id = $1", "their own Microsoft 365 / Google Drive account tokens"},
	"extdocs_oauth_state":       {"t.user_id = $1", "their in-flight document-account sign-ins"},
	"connection_user_tokens":    {"t.user_id = $1", "their own tokens for MCP and custom API connections"},
	"m365_refs":                 {"t.user_id = $1", "where to reach them in Teams (conversation reference)"},
	"api_oauth_codes":           {"t.user_id = $1", "their pending OAuth codes for an API app"},
	"api_oauth_tokens":          {"t.user_id = $1", "the API tokens an app holds on their behalf"},
	"m365_user_links":           {"t.user_id = $1", "the link between their account and their Microsoft identity"},
	"my_tasks":                  {"t.owner = $1", "their own scheduled tasks (shared copies stop with them)"},
	"member_kinds":              {"t.user_id = $1", "their kind of membership"},
	"member_profiles":           {"t.user_id = $1", "their profile"},
	"memberships":               {"t.user_id = $1", "their access to the organization"},
	"message_feedback":          {"t.user_id = $1", "the ratings they gave to answers"},
	"messages":                  {"t.owner_id = $1", "the messages of their private chats"},
	"notify_outbox":             {"t.recipient = $1 OR lower(t.recipient) = $2", "notifications addressed to them"},
	"oauth_states":              {"t.user_id = $1", "their pending connection handshakes"},
	"office_members":            {"t.user_id = $1", "their place in the offices"},
	"org_people":                {"t.user_id = $1", "their place in the organization chart"},
	"pc_members":                {"t.member_kind = 'user' AND t.member_id = $1", "their membership of people channels"},
	"person_countries":          {"t.user_id = $1", "their country"},
	"person_memory_prefs":       {"t.user_id = $1", "their memory preference"},
	"person_quota_extras":       {"t.person_id = $1", "their extra quota"},
	"person_quotas":             {"t.person_id = $1", "their quota"},
	"project_team_members":      {"t.user_id = $1", "their place in project teams"},
	"push_subscriptions":        {"t.user_id = $1", "their devices for notifications"},
	"refresh_tokens":            {"t.user_id = $1", "their sessions in this organization"},
	"scim_users":                {"t.user_id = $1", "their provisioning record"},
	"secondary_affiliations":    {"t.user_id = $1", "their secondary affiliations"},
	"slack_link_codes":          {"t.user_id = $1", "their pending Slack link codes"},
	"slack_user_links":          {"t.user_id = $1", "their Slack link"},
	"team_notes":                {"t.scope = 'person' AND t.owner_ref = $1", "the notes the assistant keeps about them"},
	// The summary the assistant keeps of a private chat: keyed by the conversation id "agent:<agent>@<user>", with no
	// foreign key, so it is selected by the id itself (independent of the order the tables are deleted in).
	"conversation_contexts": {"left(t.conversation_id, 6) = 'agent:' AND right(t.conversation_id, length($1) + 1) = '@' || $1", "the summaries of their private chats"},
}

// personExportExtra selects, for the access request only, rows that belong to the person through another table (a
// request she made is the company's work and is kept on erasure; she is still entitled to see it).
var personExportExtra = map[string]string{
	"requests": "EXISTS (SELECT 1 FROM request_runs r WHERE r.org_id = t.org_id AND r.request_id = t.id AND r.requested_by = $1)",
}

// AttribRule rewrites Cols (all at once) to the pseudonym on the rows selected by Where ($1 user id, $2 e-mail,
// $3 name, $4 pseudonym). Array: the columns hold a list (text[] or a JSON array) in which the id is replaced.
type AttribRule struct {
	Cols  []string
	Where string
	Array bool
}

// PersonAttribs: records the company keeps, de-attributed.
var PersonAttribs = map[string][]AttribRule{
	// the documents of Operations and IT hang from a person by `ref` (the asker of a ticket, the person an access request is about)
	"opsit_docs": {{Cols: []string{"ref"}, Where: "t.ref = $1"}},
	// who a sealed record is sealed to
	"work_records":             {{Cols: []string{"audience"}, Where: "$1 = ANY(t.audience)", Array: true}},
	"api_apps":                 {{Cols: []string{"on_behalf_users"}, Where: "$1 = ANY(t.on_behalf_users)", Array: true}}, // the app stays; the person leaves its list
	"invitations":              {{Cols: []string{"sponsor_id"}, Where: "t.sponsor_id = $1"}},                             // the invitation stays; who sponsored it is de-attributed
	"academy_certificates":     {{Cols: []string{"user_id", "full_name"}, Where: "t.user_id = $1"}},
	"academy_training_records": {{Cols: []string{"user_id"}, Where: "t.user_id = $1"}},
	"access_review_items": {
		{Cols: []string{"subject_id", "subject_label"}, Where: "t.subject_id = $1"},
		{Cols: []string{"reviewer_id"}, Where: "t.reviewer_id = $1"},
		{Cols: []string{"first_reviewer"}, Where: "t.first_reviewer = $1"},
	},
	"agent_access":          {{Cols: []string{"owner_id"}, Where: "t.owner_kind = 'person' AND t.owner_id = $1"}},
	"agent_change_requests": {{Cols: []string{"person_id"}, Where: "t.person_id = $1"}},
	// the drafts of agents stay (the company's work); who wrote, proposed or decided them is de-attributed
	"agent_builder_drafts": {
		{Cols: []string{"created_by"}, Where: "t.created_by = $1"},
		{Cols: []string{"proposed_by"}, Where: "t.proposed_by = $1"},
		{Cols: []string{"decided_by"}, Where: "t.decided_by = $1"},
	},
	"agent_config_versions": {{Cols: []string{"actor", "actor_name"}, Where: "t.actor = $1"}},
	"agent_jobs": {
		{Cols: []string{"reports_to_id"}, Where: "t.reports_to_kind = 'person' AND t.reports_to_id = $1"},
		{Cols: []string{"escalation_id"}, Where: "t.escalation_kind = 'person' AND t.escalation_id = $1"},
	},
	"approvals":              {{Cols: []string{"approver_ref"}, Where: "t.approver_ref = $1"}},
	"artifact_comments":      {{Cols: []string{"mentions"}, Where: "t.mentions ? $1", Array: true}},
	"chat_read_log":          {{Cols: []string{"owner_id"}, Where: "t.owner_id = $1"}},
	"conversations":          {{Cols: []string{"participants"}, Where: "t.participants ? $1", Array: true}},
	"delegation_rules":       {{Cols: []string{"created_by"}, Where: "t.created_by = $1"}},
	"doc_templates":          {{Cols: []string{"owner_ref"}, Where: "t.scope = 'person' AND t.owner_ref = $1"}}, // a person's own model files: kept, de-attributed
	"desk_questions":         {{Cols: []string{"asker_id", "asker_name"}, Where: "t.asker_id = $1"}, {Cols: []string{"answered_by", "answered_by_name"}, Where: "t.answered_by = $1"}},
	"directory_people":       {{Cols: []string{"manager_user_id"}, Where: "t.manager_user_id = $1"}, {Cols: []string{"manager_ref"}, Where: "t.manager_ref = $1 OR lower(t.manager_ref) = $2"}},
	"entry_channels":         {{Cols: []string{"sponsor_id"}, Where: "t.sponsor_id = $1"}},
	"external_agents":        {{Cols: []string{"owner_id", "owner_name"}, Where: "t.owner_id = $1"}},
	"house_rules_versions":   {{Cols: []string{"author_id", "author_name"}, Where: "t.author_id = $1"}},
	"member_kinds":           {{Cols: []string{"sponsor_id"}, Where: "t.sponsor_id = $1"}},
	"messages":               {{Cols: []string{"author_id", "author_name"}, Where: "t.author_id = $1"}, {Cols: []string{"from_id"}, Where: "t.from_id = $1"}, {Cols: []string{"to_id"}, Where: "t.to_id = $1"}},
	"org_people":             {{Cols: []string{"reports_to_id"}, Where: "t.reports_to_kind = 'person' AND t.reports_to_id = $1"}},
	"pc_messages":            {{Cols: []string{"author_id"}, Where: "t.author_kind = 'user' AND t.author_id = $1"}, {Cols: []string{"mentions"}, Where: "t.mentions ? $1", Array: true}},
	"person_quota_requests":  {{Cols: []string{"person_id"}, Where: "t.person_id = $1"}},
	"pilots":                 {{Cols: []string{"sponsor_id", "sponsor_name"}, Where: "t.sponsor_id = $1"}, {Cols: []string{"participants"}, Where: "t.participants ? $1", Array: true}},
	"project_teams":          {{Cols: []string{"owner_id"}, Where: "t.owner_id = $1"}},
	"team_debates":           {{Cols: []string{"participants"}, Where: "t.participants ? $1", Array: true}},
	"usage_entries":          {{Cols: []string{"user_id"}, Where: "t.user_id = $1"}},
	"xreq_requests":          {{Cols: []string{"requested_by", "requested_by_name"}, Where: "t.requested_by = $1"}},
	"ext_approval_decisions": {{Cols: []string{"person_id"}, Where: "t.person_id = $1"}},
	"legal_holds":            {{Cols: []string{"target", "target_label"}, Where: "t.scope = 'person' AND t.target = $1"}},
	// Proof of consent (migration 1650): the company keeps the evidence that the terms were accepted (version and date),
	// de-attributed on erasure of the person.
	"legal_acceptances": {{Cols: []string{"user_id"}, Where: "t.user_id = $1"}},
}

// NotPersonColumns looks like a reference to a person and is not one of an employee.
var NotPersonColumns = map[string]string{
	"org_saml_configs.email_attr":       "the NAME of the SAML attribute that carries the e-mail (configuration), not an address",
	"scim_groups.display_name":          "the name of a group in the company's directory (e.g. «Finanzas»), not a person",
	"scim_groups.target_id":             "the department or direction function a group is mapped to, not a person",
	"durable_jobs.owner":                "the server instance holding the lease (hostname / WORKFORCE_INSTANCE_ID), never a person",
	"agent_credentials.subject":         "agent:<id> subject of an agent credential",
	"agent_identities.subject":          "agent:<id> subject of an agent identity",
	"artifact_links.from_id":            "artifact ids",
	"artifact_links.to_id":              "artifact ids",
	"connection_holds.recipients":       "external recipients of a held message (not employees)",
	"rehearsal_actions.recipients":      "external recipients of a rehearsed action (not employees)",
	"customers.contact_name":            "contact of a customer: another data subject, covered by the customer's own record",
	"customers.email":                   "e-mail of a customer contact: another data subject",
	"customer_assignments.display_name": "label of the agent assigned to a customer",
	"data_inboxes.email_provider":       "mail provider of a data inbox",
	"data_inboxes.email_sender_allow":   "allow-list of external senders of a data inbox",
	"dlp_rules.target_id":               "department or agent a rule applies to",
	"notify_settings.email_to":          "notification mailbox of the organization",
	"org_contracts.invoice_email":       "billing mailbox of the organization",
	"portal_branding.display_name":      "brand name of the client portal",
	"slack_app_settings.bot_user_id":    "the Slack bot of the organization",
	"slack_user_links.slack_user_id":    "Slack id: part of the link row that is deleted with the person",
	"scim_users.user_name":              "part of the provisioning row that is deleted with the person",
	"audit_logs.actor":                  "pseudonymized by the audit redaction, not by a rule (person_audit.go)",
	"agent_jobs.reports_to_id":          "covered by PersonAttribs (only when reports_to_kind is person)",
	"org_people.reports_to_id":          "covered by PersonAttribs (only when reports_to_kind is person)",
	"agent_responsible.user_id":         "deleted by PersonOwned",
	"rollout_decisions.actor":           "attribution: replaced automatically",
	"refresh_tokens.replaced_by":        "id of the next session token, not a person",
	"push_subscriptions.user_agent":     "browser string of a device that is deleted with the person",
	"refresh_tokens.user_agent":         "browser string of a session that is deleted with the person",
}

// auditTable is the one table with a dedicated handling.
const auditTable = "audit_logs"

// attribName matches the columns that are attributions by their name.
var attribName = regexp.MustCompile(`(?i)(_by|^author|^actor|^last_author)$`)

// personCandidate matches every column that may hold a reference to a person.
var personCandidate = regexp.MustCompile(`(?i)((^|_)(user|person|owner|member|author|reviewer|subject|manager|approver|actor|holder|recipient|requester|sponsor|asker|participants|mentions|assignee)s?(_id|_ref|_label|_name)?$|_by$|(^|_)email(_|$)|^(from|to|target)_id$|full_name|display_name|contact_name|reports_to_id|^lead_user)`)

// personType reports whether a column of this type can hold a person reference.
func personType(t string) bool {
	return t == "text" || t == "text[]" || t == "jsonb" || strings.HasPrefix(t, "character varying")
}

// isAutoAttrib: the column is an attribution (created_by...) replaced by the pseudonym without an explicit rule.
func isAutoAttrib(c Column) bool {
	return attribName.MatchString(c.Name) && (c.Type == "text" || c.Type == "jsonb")
}

// columnsOf returns the set of columns a Where predicate or a rule mentions on alias t.
var tColumn = regexp.MustCompile(`\bt\.([a-z_]+)`)

// PersonColumnState classifies a candidate column.
type PersonColumnState int

const (
	PersonUnclassified PersonColumnState = iota
	PersonStateOwned
	PersonStateAttrib
	PersonStateAuto
	PersonStateNotPerson
)

// PersonColumnClass says how the column "table.col" is handled for a person; PersonUnclassified for a candidate
// column nobody decided about (the guard fails).
func PersonColumnClass(table string, c Column) PersonColumnState {
	key := table + "." + c.Name
	if _, ok := NotPersonColumns[key]; ok {
		return PersonStateNotPerson
	}
	if r, ok := PersonOwned[table]; ok {
		for _, m := range tColumn.FindAllStringSubmatch(r.Where, -1) {
			if m[1] == c.Name {
				return PersonStateOwned
			}
		}
	}
	for _, r := range PersonAttribs[table] {
		for _, col := range r.Cols {
			if col == c.Name {
				return PersonStateAttrib
			}
		}
	}
	if isAutoAttrib(c) {
		return PersonStateAuto
	}
	return PersonUnclassified
}

// UnclassifiedPersonColumns lists the "table.column" that look like a reference to a person, belong to organization
// data and are handled by none of the rules. The guard tests require it to be empty.
func (s *Schema) UnclassifiedPersonColumns() []string {
	var out []string
	for _, n := range s.OfKind(KindOrg, KindChild) {
		t := s.Tables[n]
		for _, c := range t.Columns {
			if !personType(c.Type) || !personCandidate.MatchString(c.Name) {
				continue
			}
			if PersonColumnClass(n, c) == PersonUnclassified {
				out = append(out, n+"."+c.Name)
			}
		}
	}
	return out
}

// StalePersonRules lists the rules that name a table or column that does not exist any more (a renamed column would
// silently stop being erased).
func (s *Schema) StalePersonRules() []string {
	var out []string
	check := func(table string, cols []string, what string) {
		t := s.Tables[table]
		if t == nil {
			out = append(out, what+": table "+table)
			return
		}
		for _, c := range cols {
			if !t.has(c) {
				out = append(out, what+": "+table+"."+c)
			}
		}
	}
	for tbl, r := range PersonOwned {
		var cols []string
		for _, m := range tColumn.FindAllStringSubmatch(r.Where, -1) {
			cols = append(cols, m[1])
		}
		check(tbl, cols, "PersonOwned")
	}
	for tbl, rs := range PersonAttribs {
		for _, r := range rs {
			cols := append([]string{}, r.Cols...)
			for _, m := range tColumn.FindAllStringSubmatch(r.Where, -1) {
				cols = append(cols, m[1])
			}
			check(tbl, cols, "PersonAttribs")
		}
	}
	for k := range NotPersonColumns {
		tbl, col, _ := strings.Cut(k, ".")
		check(tbl, []string{col}, "NotPersonColumns")
	}
	sort.Strings(out)
	return out
}

// UsersReferencedByFK lists the tables with a foreign key to users that are organization data: each of them must have
// a PersonOwned rule (their rows go with the person) or be an account table (deleted with the account).
func (s *Schema) UsersReferencedByFK() []string {
	var out []string
	for _, fk := range s.FKs {
		if fk.Parent != AccountTable {
			continue
		}
		if t := s.Tables[fk.Child]; t != nil && (t.Kind == KindOrg || t.Kind == KindChild) {
			if _, ok := PersonOwned[fk.Child]; !ok {
				out = append(out, fk.Child)
			}
		}
	}
	sort.Strings(out)
	return out
}

// PersonOwnedScope returns the predicate (alias given) of the rows of table that go with the person: the rows the
// rule selects and, for a table that hangs from one of those through foreign keys, the rows whose parent is selected.
// ok is false when the table has nothing to do with the person.
func (s *Schema) PersonOwnedScope(table, alias string) (string, bool) {
	return s.personScope(table, alias, 0)
}

func (s *Schema) personScope(table, alias string, depth int) (string, bool) {
	if r, ok := PersonOwned[table]; ok {
		return "(" + strings.ReplaceAll(r.Where, "t.", alias+".") + ")", true
	}
	t := s.Tables[table]
	if t == nil || t.Kind == KindGlobal || t.Kind == KindAccount {
		return "", false
	}
	var fks []FK
	for _, fk := range s.FKs {
		if fk.Child == table && fk.Parent != table && s.ownedReach(fk.Parent, map[string]bool{table: true}) {
			fks = append(fks, fk)
		}
	}
	return s.via(fks, alias, depth, s.personScope)
}

// ownedReach reports whether table is person-owned or hangs from a person-owned table.
func (s *Schema) ownedReach(table string, seen map[string]bool) bool {
	if _, ok := PersonOwned[table]; ok {
		return true
	}
	if seen[table] {
		return false
	}
	seen[table] = true
	for _, fk := range s.FKs {
		if fk.Child == table && fk.Parent != table && s.ownedReach(fk.Parent, seen) {
			return true
		}
	}
	return false
}

// PersonDeleteOrder lists the tables whose rows are deleted for a person (the owned tables and their descendants), in
// a safe order (children before parents), each with the predicate selecting its rows.
func (s *Schema) PersonDeleteOrder() ([]ScopedTable, error) {
	nodes := map[string]bool{}
	for _, n := range s.OfKind(KindOrg, KindChild) {
		if n == OrgTable {
			continue
		}
		if s.ownedReach(n, map[string]bool{}) {
			nodes[n] = true
		}
	}
	order, err := topo(nodes, s.FKs, MembershipTable)
	if err != nil {
		return nil, err
	}
	out := make([]ScopedTable, 0, len(order))
	for _, n := range order {
		pred, ok := s.personScope(n, "t", 0)
		if !ok {
			return nil, fmt.Errorf("tenantdata: cannot scope %s to a person", n)
		}
		out = append(out, ScopedTable{Name: n, Scope: s.orgBound(n, pred)})
	}
	return out, nil
}

// orgBound adds the organization of the transaction to a predicate on a table that has org_id. Row-level security
// already does it for most tables, but the tables of NoRLSTables (memberships, refresh_tokens...) have none, and a
// person who belongs to two companies must lose only this company's rows: the predicate alone, by user id, would
// delete her membership and sessions in the other company too.
func (s *Schema) orgBound(table, pred string) string {
	if t, ok := s.Tables[table]; ok && t.has("org_id") {
		return "t.org_id = app_current_org() AND (" + pred + ")"
	}
	return pred
}

// AttribStep is one UPDATE that replaces the person by the pseudonym.
type AttribStep struct {
	Table, Column string
	Type          string
	Where         string // predicate on alias t
	Array         bool
	// Siblings are columns rewritten together with Column (a name next to its id), as text.
	Siblings []string
}

// PersonAttribSteps lists every attribution rewrite for a person: explicit rules first, then the automatic *_by,
// author and actor columns of every organization table not already covered. Tables of PersonDeleteOrder are not
// skipped: rows that survive (a shared message the person wrote) are de-attributed.
func (s *Schema) PersonAttribSteps() []AttribStep {
	var out []AttribStep
	for _, n := range s.OfKind(KindOrg, KindChild) {
		if n == auditTable {
			continue
		}
		t := s.Tables[n]
		covered := map[string]bool{}
		for _, r := range PersonAttribs[n] {
			if len(r.Cols) == 0 {
				continue
			}
			ty := ""
			for _, c := range t.Columns {
				if c.Name == r.Cols[0] {
					ty = c.Type
				}
			}
			out = append(out, AttribStep{Table: n, Column: r.Cols[0], Type: ty, Where: r.Where, Array: r.Array, Siblings: r.Cols[1:]})
			for _, c := range r.Cols {
				covered[c] = true
			}
		}
		for _, c := range t.Columns {
			if covered[c.Name] || !isAutoAttrib(c) {
				continue
			}
			if _, np := NotPersonColumns[n+"."+c.Name]; np {
				continue
			}
			w := "t." + ident(c.Name) + " = $1"
			if c.Type == "jsonb" {
				w = "t." + ident(c.Name) + "->>'id' = $1"
			}
			out = append(out, AttribStep{Table: n, Column: c.Name, Type: c.Type, Where: w})
		}
	}
	for i := range out {
		out[i].Where = s.orgBound(out[i].Table, out[i].Where)
	}
	return out
}
