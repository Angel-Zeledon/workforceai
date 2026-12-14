package tenantdata

import (
	"context"
	"crypto/aes"
	"crypto/cipher"
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/legalhold"
)

// Right of access and erasure for one person (GDPR articles 15 and 17). The organization-wide export and purge
// (export.go, purge.go) answer "everything of the company"; this answers "everything about Ana": her account, her
// memberships, her chats, the notes kept about her, the records that name her and the audit entries about her.
//
// Access (ExportPerson) runs on the RLS-bound application pool, read only. Erasure (ErasePerson) runs on the owner
// connection inside ONE transaction bound to the organization (RLS stays on), like the purge:
//
//   - the rows that are hers are deleted (PersonOwned, with whatever hangs from them);
//   - the records the company keeps (an approval, a certificate, a version of a house rule...) lose her name: the
//     reference becomes the pseudonym of this erasure (PersonAttribs and the automatic *_by columns);
//   - the audit trail is NOT deleted and its hash chain is not touched: only actor, entity_id and details of the
//     entries about her are pseudonymized, each one recorded in audit_redactions with the digest of the redacted
//     entry, so audit.Verify still checks every link and every redacted entry (migration 1330);
//   - her name, e-mail and id are removed from the free text of the work records (memory, notes, requests...);
//   - her account is deleted when no other organization has her as a member;
//   - the pseudonym is HMAC-SHA256(erase_key, id): the key is the mapping, and it is destroyed (crypto-shredded)
//     at the end of the erasure, or after ShredGrace when the company wants a window to prove the erasure.
//
// A legal hold on the person, on her department or on the whole company stops the erasure before anything changes,
// and is checked again inside the transaction. Nothing here takes the demo organization or another company's person.

// Errors of the person-level rights, mapped to plain messages by the API.
var (
	// ErrPersonHeld: the person (or her department, or the company) is under a legal hold.
	ErrPersonHeld = fmt.Errorf("%w: the person is under a legal hold", legalhold.ErrHeld)
	// ErrPersonNotFound: nobody with that id has data in this organization.
	ErrPersonNotFound = fmt.Errorf("%w: person", domain.ErrNotFound)
	// ErrConfirmMismatch: the confirmation is not the name (or e-mail) of the person.
	ErrConfirmMismatch = errors.New("tenantdata: the confirmation does not match the person")
	// ErrEraseSelf: nobody erases themselves through this door (another compliance person does it).
	ErrEraseSelf = errors.New("tenantdata: a person cannot erase themselves")
	// ErrLastOwner: the only owner of the organization cannot be erased.
	ErrLastOwner = errors.New("tenantdata: the only owner of the organization cannot be erased")
	// ErrNoOwnerConnection: erasure needs the owner connection (not configured).
	ErrNoOwnerConnection = errors.New("tenantdata: erasing a person is not available on this installation")
	// ErrErasureIncomplete: a check after the erasure still found the person: nothing was committed.
	ErrErasureIncomplete = errors.New("tenantdata: the person still appears after the erasure")
)

// PersonHolds answers whether a hold covers the given ids (legalhold.Service fits).
type PersonHolds interface {
	Covers(ctx context.Context, org string, ids ...string) bool
}

// PersonRef is the person a request is about.
type PersonRef struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Email string `json:"email"`
	// Role is the role in this organization ("" for somebody who is not a member any more).
	Role   string `json:"role"`
	Member bool   `json:"member"`
	// OtherOrgs: the account also belongs to other organizations, so it is kept (only this organization's data goes).
	OtherOrgs bool `json:"other_orgs"`
}

// PlanLine is one table with the rows an erasure would touch.
type PlanLine struct {
	Table  string `json:"-"`
	Column string `json:"-"`
	Rows   int64  `json:"rows"`
}

// PersonPlan is the preview of the access and erasure of one person: counts only, never content.
type PersonPlan struct {
	Person PersonRef `json:"person"`
	// Counters shown on screen (no table names reach the interface).
	Chats          int64 `json:"chats"`
	Messages       int64 `json:"messages"`
	Notes          int64 `json:"notes"`
	Deleted        int64 `json:"deleted_rows"`
	Deattributed   int64 `json:"deattributed_rows"`
	Mentions       int64 `json:"mention_rows"`
	AuditEntries   int64 `json:"audit_entries"`
	Sessions       int64 `json:"sessions"`
	AgentsLeftOver int64 `json:"agents_without_responsible"`
	KeepsAccount   bool  `json:"keeps_account"`
	// Held: a legal hold stops the erasure; HeldReason is a plain sentence for the person who asked.
	Held       bool   `json:"held"`
	HeldReason string `json:"held_reason,omitempty"`

	// Detail per table, for the record of the erasure (never shown on screen).
	Delete    []PlanLine `json:"-"`
	Attribute []PlanLine `json:"-"`
	Mention   []PlanLine `json:"-"`
}

// Total is the number of rows an erasure touches (without the audit entries, which are kept).
func (p PersonPlan) Total() int64 { return p.Deleted + p.Deattributed + p.Mentions }

// MentionColumn is a free-text column of the work records in which the name, e-mail or id of the person is replaced
// by the pseudonym (JSON columns are replaced in their text form).
type MentionColumn struct {
	Table, Column string
	JSON          bool
	// NoExport: scrubbed on erasure, but its rows are not copied into the access export: they belong to other people's
	// confidential records (an investigation, a payroll review) and are given, if at all, through the company's legal
	// route (internal/hrlegal), not by a download.
	NoExport bool
}

// PersonMentionColumns are the places where other people's work may quote the person.
var PersonMentionColumns = []MentionColumn{
	{Table: "memory_docs", Column: "title"}, {Table: "memory_docs", Column: "body"},
	{Table: "memories", Column: "value"},
	{Table: "team_notes", Column: "text"},
	{Table: "requests", Column: "text"},
	{Table: "tasks", Column: "title"}, {Table: "tasks", Column: "description"}, {Table: "tasks", Column: "output", JSON: true},
	{Table: "reports", Column: "title"}, {Table: "reports", Column: "summary"}, {Table: "reports", Column: "sections", JSON: true},
	{Table: "activity", Column: "text"},
	{Table: "approvals", Column: "title"}, {Table: "approvals", Column: "details"},
	{Table: "conversation_contexts", Column: "summary"},
	// RR. HH. and Legal (internal/hrlegal): contracts, rights requests and certificates quote the person (exported and
	// scrubbed); confidential cases and payroll reviews are scrubbed on erasure but never put in a download. A legal hold
	// on the person (opened with every case) stops the erasure while a case is open.
	{Table: "hl_docs", Column: "data", JSON: true},
	{Table: "hl_private", Column: "data", JSON: true, NoExport: true},
	// Operations and IT (internal/opsit): access requests and grants, tickets, captures, procedures, hand-offs hold person
	// ids inside their JSON. Everything there is operational and the person may see what names her.
	{Table: "opsit_docs", Column: "data", JSON: true},
	// Treasury, compliance and quality records (work_records, internal/treasuryops, grcops, qehsops): signatories, incident
	// reports, competence records, controls. Audit work (plans, fieldwork, findings) is the confidential part: scrubbed on
	// erasure, never put in a download (the company's audit route gives it, if at all).
	{Table: "work_records", Column: "data", JSON: true},
}

// ExportRowSkip: for a table that holds both open and confidential kinds of record, the predicate (alias t) of the rows
// that are scrubbed on erasure but never put in a download: neither as rows that are hers nor as a quote of her.
var ExportRowSkip = map[string]string{
	"work_records": "t.kind IN ('grc_audit', 'grc_finding')", // audit plans, fieldwork and findings
}

// personTerms are the strings that identify the person in free text and in JSON.
type personTerms struct {
	id, email, name string
}

func termsOf(p PersonRef) personTerms {
	t := personTerms{id: p.ID, email: strings.ToLower(strings.TrimSpace(p.Email))}
	n := strings.TrimSpace(p.Name)
	// A name is searched only when it is long enough to be about one person (three letters "Ana" would match "analysis"
	// were it not word-bounded, but it also matches every other Ana).
	if utf8.RuneCountInString(n) >= 6 && strings.ContainsRune(n, ' ') && !strings.ContainsAny(n, `"\`) {
		t.name = n
	}
	return t
}

// pg returns the Postgres regular expression (ARE) that finds the terms.
func (t personTerms) pg() string {
	var alts []string
	if t.id != "" {
		alts = append(alts, regexp.QuoteMeta(t.id))
	}
	if t.email != "" {
		alts = append(alts, regexp.QuoteMeta(t.email))
	}
	if t.name != "" {
		alts = append(alts, `\m`+regexp.QuoteMeta(t.name)+`\M`)
	}
	return "(?:" + strings.Join(alts, "|") + ")"
}

// re returns the Go regular expression that finds the terms (case-insensitive).
func (t personTerms) re() *regexp.Regexp {
	var alts []string
	if t.id != "" {
		alts = append(alts, regexp.QuoteMeta(t.id))
	}
	if t.email != "" {
		alts = append(alts, regexp.QuoteMeta(t.email))
	}
	if t.name != "" {
		alts = append(alts, `\b`+regexp.QuoteMeta(t.name)+`\b`)
	}
	return regexp.MustCompile(`(?i)(?:` + strings.Join(alts, "|") + `)`)
}

// padParams makes a predicate use all four parameters of the person queries ($1 id, $2 e-mail, $3 name, $4 pseudonym
// or the pattern): a statement must reference every argument it is given.
const padParams = ` AND ROW($1::text, $2::text, $3::text, $4::text) IS NOT NULL`

type rowQueryer interface {
	Query(ctx context.Context, sql string, args ...any) (pgx.Rows, error)
	QueryRow(ctx context.Context, sql string, args ...any) pgx.Row
}

// lookupPerson reads the person. A stranger (not a member and without data here) is ErrPersonNotFound and nothing
// about her account is returned.
func lookupPerson(ctx context.Context, tx pgx.Tx, orgID, userID string) (PersonRef, error) {
	p := PersonRef{ID: userID}
	if strings.TrimSpace(userID) == "" {
		return p, ErrPersonNotFound
	}
	var role *string
	var name, email *string
	err := tx.QueryRow(ctx, `
		SELECT u.name, u.email, (SELECT m.role FROM memberships m WHERE m.org_id = $1 AND m.user_id = u.id)
		FROM users u WHERE u.id = $2`, orgID, userID).Scan(&name, &email, &role)
	switch {
	case errors.Is(err, pgx.ErrNoRows):
		// Account already gone: data may still carry the id (attributions). Allowed only when something here names it.
	case err != nil:
		return p, err
	default:
		if name != nil {
			p.Name = *name
		}
		if email != nil {
			p.Email = *email
		}
		if role != nil {
			p.Role, p.Member = *role, true
		}
	}
	if !p.Member {
		// Not a member here: only somebody who left (or whose account is gone) but is still named by this company's data
		// can be exported or erased. A person of another company, or a stranger, is "not found" and nothing about her
		// account (name, e-mail) is reported: the account table is not tenant-scoped, so this check is what keeps it private.
		var named bool
		if err := tx.QueryRow(ctx, `
			SELECT EXISTS (SELECT 1 FROM audit_logs WHERE org_id = $1 AND (actor = $2 OR entity_id = $2))
			    OR EXISTS (SELECT 1 FROM messages WHERE org_id = $1 AND author_id = $2)
			    OR EXISTS (SELECT 1 FROM person_quotas WHERE org_id = $1 AND person_id = $2)
			    OR EXISTS (SELECT 1 FROM push_subscriptions WHERE org_id = $1 AND user_id = $2)
			    OR EXISTS (SELECT 1 FROM request_runs WHERE org_id = $1 AND requested_by = $2)
			    OR EXISTS (SELECT 1 FROM invitations WHERE org_id = $1 AND accepted_by = $2)`, orgID, userID).Scan(&named); err != nil {
			return PersonRef{ID: userID}, err
		}
		if !named {
			return PersonRef{ID: userID}, ErrPersonNotFound
		}
	}
	var other bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM memberships WHERE user_id = $2 AND org_id <> $1)`, orgID, userID).Scan(&other); err != nil {
		return p, err
	}
	p.OtherOrgs = other
	return p, nil
}

// personHeld reports (inside the transaction) whether a legal hold stops the erasure of the person: a hold on the
// whole company, on the person, or on a department she belongs to.
func personHeld(ctx context.Context, tx pgx.Tx, orgID, userID string) (bool, error) {
	var held bool
	// A writing transaction (the erasure) locks the hold rows it relied on, so a hold opened meanwhile waits for it;
	// the read-only snapshot of an access request cannot lock and does not need to.
	lock := ""
	var ro string
	if err := tx.QueryRow(ctx, `SHOW transaction_read_only`).Scan(&ro); err != nil {
		return false, err
	}
	if ro != "on" {
		lock = " FOR SHARE"
	}
	err := tx.QueryRow(ctx, `
		SELECT EXISTS (
			SELECT 1 FROM legal_holds h
			WHERE h.org_id = $1 AND h.closed_at IS NULL AND (
				h.scope = 'org'
				OR (h.scope = 'person' AND h.target = $2)
				OR (h.scope = 'department' AND h.target IN (
					SELECT office_id FROM office_members WHERE org_id = $1 AND user_id = $2
					UNION SELECT department_id FROM member_profiles WHERE org_id = $1 AND user_id = $2
					UNION SELECT department_id FROM org_people WHERE org_id = $1 AND user_id = $2
					UNION SELECT office_id FROM directory_people WHERE org_id = $1 AND user_id = $2
					UNION SELECT office_id FROM secondary_affiliations WHERE org_id = $1 AND user_id = $2)))
			`+lock+`)`, orgID, userID).Scan(&held)
	return held, err
}

func count(ctx context.Context, q rowQueryer, sql string, args ...any) (int64, error) {
	var n int64
	err := q.QueryRow(ctx, sql, args...).Scan(&n)
	return n, err
}

// buildPlan counts what an access or an erasure of the person touches. q must be bound to the organization.
func buildPlan(ctx context.Context, q rowQueryer, s *Schema, orgID string, p PersonRef) (PersonPlan, error) {
	plan := PersonPlan{Person: p, KeepsAccount: p.OtherOrgs}
	terms := termsOf(p)
	args := []any{p.ID, strings.ToLower(p.Email), p.Name, ""}
	del, err := s.PersonDeleteOrder()
	if err != nil {
		return plan, err
	}
	for _, st := range del {
		n, err := count(ctx, q, `SELECT count(*) FROM `+ident(st.Name)+` t WHERE `+st.Scope+padParams, args...)
		if err != nil {
			return plan, fmt.Errorf("tenantdata: person plan %s: %w", st.Name, err)
		}
		if n == 0 {
			continue
		}
		plan.Delete = append(plan.Delete, PlanLine{Table: st.Name, Rows: n})
		plan.Deleted += n
		switch st.Name {
		case "conversations":
			plan.Chats += n
		case "messages":
			plan.Messages += n
		case "team_notes":
			plan.Notes += n
		case "refresh_tokens":
			plan.Sessions += n
		}
	}
	for _, st := range s.PersonAttribSteps() {
		n, err := count(ctx, q, `SELECT count(*) FROM `+ident(st.Table)+` t WHERE (`+st.Where+`)`+padParams, args...)
		if err != nil {
			return plan, fmt.Errorf("tenantdata: person plan %s.%s: %w", st.Table, st.Column, err)
		}
		if n > 0 {
			plan.Attribute = append(plan.Attribute, PlanLine{Table: st.Table, Column: st.Column, Rows: n})
			plan.Deattributed += n
		}
	}
	pat := terms.pg()
	for _, m := range PersonMentionColumns {
		if !s.mentionColumnExists(m) {
			continue
		}
		n, err := count(ctx, q, `SELECT count(*) FROM `+ident(m.Table)+` t WHERE `+mentionExpr(m)+` ~* $4`+
			` AND ROW($1::text, $2::text, $3::text) IS NOT NULL`, p.ID, strings.ToLower(p.Email), p.Name, pat)
		if err != nil {
			return plan, fmt.Errorf("tenantdata: person plan %s.%s: %w", m.Table, m.Column, err)
		}
		if n > 0 {
			plan.Mention = append(plan.Mention, PlanLine{Table: m.Table, Column: m.Column, Rows: n})
			plan.Mentions += n
		}
	}
	if plan.AuditEntries, err = count(ctx, q, `SELECT count(*) FROM audit_logs WHERE org_id = $1 AND `+auditMatch, orgID, p.ID, pat); err != nil {
		return plan, fmt.Errorf("tenantdata: person plan audit: %w", err)
	}
	if plan.AgentsLeftOver, err = count(ctx, q, `SELECT count(*) FROM (SELECT agent_id FROM agent_responsible WHERE org_id = $1 GROUP BY agent_id
		HAVING count(*) FILTER (WHERE user_id <> $2) = 0 AND count(*) FILTER (WHERE user_id = $2) > 0) x`, orgID, p.ID); err != nil {
		return plan, fmt.Errorf("tenantdata: person plan agents: %w", err)
	}
	return plan, nil
}

// auditMatch selects the audit entries about the person: the actor, the entity, or her id / e-mail / name inside the
// details. $1 org, $2 user id, $3 the pattern.
const auditMatch = `(actor = $2 OR entity_id = $2 OR details::text ~* $3)`

func mentionExpr(m MentionColumn) string {
	if m.JSON {
		return `t.` + ident(m.Column) + `::text`
	}
	return `t.` + ident(m.Column)
}

func (s *Schema) mentionColumnExists(m MentionColumn) bool {
	t := s.Tables[m.Table]
	if t == nil {
		return false
	}
	for _, c := range t.Columns {
		if c.Name == m.Column {
			return true
		}
	}
	return false
}

// StaleMentionColumns lists the mention columns that do not exist (a rename would silently stop scrubbing).
func (s *Schema) StaleMentionColumns() []string {
	var out []string
	for _, m := range PersonMentionColumns {
		if !s.mentionColumnExists(m) {
			out = append(out, m.Table+"."+m.Column)
		}
	}
	return out
}

// PersonPlan previews the access and erasure of one person (the compliance function sees it before it confirms).
func (s *Service) PersonPlan(ctx context.Context, orgID, userID string) (PersonPlan, error) {
	var plan PersonPlan
	err := auth.WithOrgTx(ctx, s.App, orgID, func(tx pgx.Tx) error {
		var err error
		plan, err = s.planTx(ctx, tx, orgID, userID)
		return err
	})
	if err != nil {
		return PersonPlan{}, err
	}
	s.markHeld(ctx, orgID, &plan)
	return plan, nil
}

func (s *Service) planTx(ctx context.Context, tx pgx.Tx, orgID, userID string) (PersonPlan, error) {
	ref, err := lookupPerson(ctx, tx, orgID, userID)
	if err != nil {
		return PersonPlan{}, err
	}
	sc, err := Discover(ctx, tx)
	if err != nil {
		return PersonPlan{}, err
	}
	plan, err := buildPlan(ctx, tx, sc, orgID, ref)
	if err != nil {
		return PersonPlan{}, err
	}
	if !ref.Member && plan.Total()+plan.AuditEntries == 0 {
		return PersonPlan{}, ErrPersonNotFound // a stranger: nothing is said about her, not even that she exists
	}
	held, err := personHeld(ctx, tx, orgID, userID)
	if err != nil {
		return PersonPlan{}, err
	}
	if held {
		plan.Held = true
	}
	return plan, nil
}

// markHeld also asks the legal-hold service (agents the person owns, the department tree...). It fails closed.
func (s *Service) markHeld(ctx context.Context, orgID string, plan *PersonPlan) {
	if s.Holds != nil && s.Holds.Covers(ctx, orgID, plan.Person.ID) {
		plan.Held = true
	}
	if plan.Held {
		plan.HeldReason = "heldReason"
	}
}

// ErasureResult is what ErasePerson reports (counts and the pseudonym; never personal data).
type ErasureResult struct {
	ID           string    `json:"id"`
	Pseudonym    string    `json:"pseudonym"`
	At           time.Time `json:"at"`
	Deleted      int64     `json:"deleted_rows"`
	Deattributed int64     `json:"deattributed_rows"`
	Mentions     int64     `json:"mention_rows"`
	AuditEntries int64     `json:"audit_entries"`
	AccountGone  bool      `json:"account_deleted"`
	Shredded     bool      `json:"mapping_shredded"`
}

// ErasureOptions of one erasure.
type ErasureOptions struct {
	// By is the compliance person who asked; Role their role (an owner is erased by an owner only).
	By, ByRole string
	// Confirm must be the exact name (or e-mail) of the person, from the preview.
	Confirm string
	Reason  string
}

// ErasePerson erases one person from one organization (see the package comment of person.go). It is all-or-nothing.
func (s *Service) ErasePerson(ctx context.Context, orgID, userID string, o ErasureOptions) (ErasureResult, error) {
	var res ErasureResult
	if orgID == domain.DemoOrgID {
		return res, ErrProtected
	}
	if s.Owner == nil {
		return res, ErrNoOwnerConnection
	}
	if o.By != "" && o.By == userID {
		return res, ErrEraseSelf
	}
	if s.Holds != nil && s.Holds.Covers(ctx, orgID, userID) {
		return res, ErrPersonHeld
	}
	tx, err := s.Owner.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return res, err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if _, err := tx.Exec(ctx, `SELECT set_config('statement_timeout', '600000', true), set_config('lock_timeout', '30000', true),
		set_config('app.org_id', $1, true), set_config('app.erase_org', $1, true)`, orgID); err != nil {
		return res, err
	}
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended('person-erasure:' || $1 || ':' || $2, 0))`, orgID, userID); err != nil {
		return res, err
	}
	var orgExists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM organizations WHERE id = $1)`, orgID).Scan(&orgExists); err != nil || !orgExists {
		if err == nil {
			err = domain.ErrNotFound
		}
		return res, err
	}
	ref, err := lookupPerson(ctx, tx, orgID, userID)
	if err != nil {
		return res, err
	}
	// The legal hold first, inside the transaction, before anything is read of her data.
	if held, err := personHeld(ctx, tx, orgID, userID); err != nil {
		return res, err
	} else if held {
		return res, ErrPersonHeld
	}
	sc, err := Discover(ctx, tx)
	if err != nil {
		return res, err
	}
	plan, err := buildPlan(ctx, tx, sc, orgID, ref)
	if err != nil {
		return res, err
	}
	if !ref.Member && plan.Total()+plan.AuditEntries == 0 {
		return res, ErrPersonNotFound
	}
	if !confirmed(o.Confirm, ref) {
		return res, ErrConfirmMismatch
	}
	if ref.Role == string(auth.RoleOwner) {
		if o.ByRole != string(auth.RoleOwner) {
			return res, ErrLastOwner
		}
		var owners int
		if err := tx.QueryRow(ctx, `SELECT count(*) FROM memberships WHERE org_id = $1 AND role = $2 AND user_id <> $3`, orgID, string(auth.RoleOwner), userID).Scan(&owners); err != nil {
			return res, err
		}
		if owners == 0 {
			return res, ErrLastOwner
		}
	}
	key := make([]byte, 32)
	if _, err := rand.Read(key); err != nil {
		return res, err
	}
	pseudo := pseudonymOf(key, userID)
	erasureID := newErasureID()
	terms := termsOf(ref)
	if err := redactAudit(ctx, tx, orgID, erasureID, ref, terms, pseudo, &res); err != nil {
		return res, err
	}
	args := []any{userID, strings.ToLower(ref.Email), ref.Name, pseudo}
	del, err := sc.PersonDeleteOrder()
	if err != nil {
		return res, err
	}
	for _, st := range del {
		tag, err := tx.Exec(ctx, `DELETE FROM `+ident(st.Name)+` t WHERE `+st.Scope+padParams, args...)
		if err != nil {
			return res, fmt.Errorf("tenantdata: erase person from %s: %w", st.Name, err)
		}
		res.Deleted += tag.RowsAffected()
	}
	for _, st := range sc.PersonAttribSteps() {
		n, err := runAttrib(ctx, tx, st, args)
		if err != nil {
			return res, fmt.Errorf("tenantdata: de-attribute %s.%s: %w", st.Table, st.Column, err)
		}
		res.Deattributed += n
	}
	pat := terms.pg()
	for _, m := range PersonMentionColumns {
		if !sc.mentionColumnExists(m) {
			continue
		}
		n, err := scrubMention(ctx, tx, sc, m, pat, pseudo, args)
		if err != nil {
			return res, fmt.Errorf("tenantdata: scrub %s.%s: %w", m.Table, m.Column, err)
		}
		res.Mentions += n
	}
	// The account: gone when no other organization has the person as a member.
	if tag, err := tx.Exec(ctx, `DELETE FROM users u WHERE u.id = $1 AND NOT EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = u.id)`, userID); err != nil {
		return res, fmt.Errorf("tenantdata: erase account: %w", err)
	} else {
		res.AccountGone = tag.RowsAffected() > 0
	}
	// Nothing of her must be left: the same checks as the plan, run again, must all say zero.
	left, err := buildPlan(ctx, tx, sc, orgID, ref)
	if err != nil {
		return res, err
	}
	if left.Total() > 0 || left.AuditEntries > 0 {
		return res, fmt.Errorf("%w (%d rows, %d audit entries)", ErrErasureIncomplete, left.Total(), left.AuditEntries)
	}
	shredNow := s.ShredGrace <= 0
	if err := recordErasure(ctx, tx, orgID, erasureID, pseudo, key, userID, o, plan, res, shredNow, s.ShredGrace); err != nil {
		return res, err
	}
	if err := tx.Commit(ctx); err != nil {
		return res, err
	}
	res.ID, res.Pseudonym, res.At, res.Shredded = erasureID, pseudo, time.Now().UTC(), shredNow
	return res, nil
}

func confirmed(confirm string, p PersonRef) bool {
	c := strings.ToLower(strings.TrimSpace(confirm))
	if c == "" {
		return false
	}
	return (p.Name != "" && c == strings.ToLower(strings.TrimSpace(p.Name))) || (p.Email != "" && c == strings.ToLower(strings.TrimSpace(p.Email)))
}

func newErasureID() string {
	b := make([]byte, 12)
	_, _ = rand.Read(b)
	return "per_" + hex.EncodeToString(b)
}

// pseudonymOf is the pseudonym of a person under an erasure key: stable inside the erasure, unlinkable after the key
// is destroyed.
func pseudonymOf(key []byte, userID string) string {
	m := hmac.New(sha256.New, key)
	m.Write([]byte(userID))
	return "erased-" + hex.EncodeToString(m.Sum(nil))[:16]
}

// runAttrib applies one de-attribution step and returns the rows changed.
func runAttrib(ctx context.Context, tx pgx.Tx, st AttribStep, args []any) (int64, error) {
	var set []string
	cols := append([]string{st.Column}, st.Siblings...)
	for i, c := range cols {
		col := ident(c)
		switch {
		case i == 0 && st.Array && st.Type == "jsonb":
			set = append(set, col+` = (SELECT COALESCE(jsonb_agg(CASE WHEN e = to_jsonb($1::text) THEN to_jsonb($4::text) ELSE e END), '[]'::jsonb) FROM jsonb_array_elements(t.`+col+`) e)`)
		case i == 0 && st.Array:
			set = append(set, col+` = array_replace(t.`+col+`, $1::text, $4::text)`)
		case i == 0 && st.Type == "jsonb":
			set = append(set, col+` = jsonb_set(t.`+col+` - 'name' - 'email', '{id}', to_jsonb($4::text))`)
		default:
			set = append(set, col+` = $4::text`)
		}
	}
	tag, err := tx.Exec(ctx, `UPDATE `+ident(st.Table)+` t SET `+strings.Join(set, ", ")+` WHERE (`+st.Where+`)`+padParams, args...)
	return tag.RowsAffected(), err
}

// scrubMention replaces the person by the pseudonym in one free-text column. A document whose text changes loses its
// embedding: it was computed from the old text and would let the name be found by meaning.
func scrubMention(ctx context.Context, tx pgx.Tx, sc *Schema, m MentionColumn, pat, pseudo string, args []any) (int64, error) {
	col := ident(m.Column)
	var set string
	if m.JSON {
		set = col + ` = regexp_replace(t.` + col + `::text, $4, $5, 'gi')::jsonb`
	} else {
		set = col + ` = regexp_replace(t.` + col + `, $4, $5, 'gi')`
	}
	if m.Table == "memory_docs" {
		// embedding is nullable; the model and hash are NOT NULL and empty means "not embedded yet" (migration 786)
		for c, empty := range map[string]string{"embedding": "NULL", "embed_model": "''", "embed_hash": "''"} {
			if sc.Tables[m.Table].has(c) {
				set += `, ` + ident(c) + ` = ` + empty
			}
		}
	}
	tag, err := tx.Exec(ctx, `UPDATE `+ident(m.Table)+` t SET `+set+` WHERE `+mentionExpr(m)+` ~* $4 AND ROW($1::text, $2::text, $3::text) IS NOT NULL`,
		args[0], args[1], args[2], pat, pseudo)
	return tag.RowsAffected(), err
}

// recordErasure writes the row that proves the erasure happened (counts only) and, when it is due, shreds the mapping.
func recordErasure(ctx context.Context, tx pgx.Tx, orgID, id, pseudo string, key []byte, userID string, o ErasureOptions, plan PersonPlan, res ErasureResult, shredNow bool, grace time.Duration) error {
	summary := fmt.Sprintf(`{"deleted_rows":%d,"deattributed_rows":%d,"mention_rows":%d,"audit_entries":%d,"account_deleted":%t,"reason_given":%t}`,
		res.Deleted, res.Deattributed, res.Mentions, res.AuditEntries, res.AccountGone, strings.TrimSpace(o.Reason) != "")
	var keyArg, sealed any
	if !shredNow {
		sealedBytes, err := sealSubject(key, userID)
		if err != nil {
			return err
		}
		keyArg, sealed = key, sealedBytes
	}
	shredAfter := time.Now().UTC()
	if !shredNow {
		shredAfter = shredAfter.Add(grace)
	}
	var shreddedAt any
	if shredNow {
		shreddedAt = time.Now().UTC()
	}
	_, err := tx.Exec(ctx, `INSERT INTO person_erasures (org_id, id, pseudonym, requested_by, erase_key, subject_sealed, shred_after, shredded_at, summary)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb)`, orgID, id, pseudo, o.By, keyArg, sealed, shredAfter, shreddedAt, summary)
	return err
}

func sealSubject(key []byte, userID string) ([]byte, error) {
	blk, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	gcm, err := cipher.NewGCM(blk)
	if err != nil {
		return nil, err
	}
	nonce := make([]byte, gcm.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return nil, err
	}
	return gcm.Seal(nonce, nonce, []byte(userID), nil), nil
}

// OpenSubject answers "which person is behind this pseudonym?" while the mapping has not been shredded; after that it
// is impossible by construction (the key no longer exists anywhere). Used by the compliance function to prove an
// erasure to the person within the grace window.
func (s *Service) OpenSubject(ctx context.Context, orgID, pseudonym string) (string, error) {
	if s.Owner == nil {
		return "", ErrNoOwnerConnection
	}
	tx, err := s.Owner.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		return "", err
	}
	defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
	if err := auth.SetOrgID(ctx, tx, orgID); err != nil {
		return "", err
	}
	var key, sealed []byte
	if err := tx.QueryRow(ctx, `SELECT erase_key, subject_sealed FROM person_erasures WHERE org_id = $1 AND pseudonym = $2`, orgID, pseudonym).Scan(&key, &sealed); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return "", ErrPersonNotFound
		}
		return "", err
	}
	if key == nil || sealed == nil {
		return "", fmt.Errorf("%w: the mapping was shredded", domain.ErrNotFound)
	}
	blk, err := aes.NewCipher(key)
	if err != nil {
		return "", err
	}
	gcm, err := cipher.NewGCM(blk)
	if err != nil {
		return "", err
	}
	if len(sealed) < gcm.NonceSize() {
		return "", errors.New("tenantdata: corrupt sealed subject")
	}
	plain, err := gcm.Open(nil, sealed[:gcm.NonceSize()], sealed[gcm.NonceSize():], nil)
	return string(plain), err
}

// ShredDue crypto-shreds the mapping of every erasure whose grace is over, in every organization it can see
// (the owner connection). It returns how many mappings were destroyed.
func (s *Service) ShredDue(ctx context.Context) (int64, error) {
	if s.Owner == nil {
		return 0, nil
	}
	var total int64
	orgs, err := func() ([]string, error) {
		tx, err := s.Owner.BeginTx(ctx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
		if err != nil {
			return nil, err
		}
		defer func() { _ = tx.Rollback(context.WithoutCancel(ctx)) }()
		return strings1(ctx, tx, `SELECT DISTINCT org_id FROM memberships`)
	}()
	if err != nil {
		return 0, err
	}
	for _, org := range orgs {
		err := auth.WithOrgTx(ctx, s.Owner, org, func(tx pgx.Tx) error {
			tag, err := tx.Exec(ctx, `UPDATE person_erasures SET erase_key = NULL, subject_sealed = NULL, shredded_at = now()
				WHERE org_id = $1 AND shredded_at IS NULL AND shred_after <= now()`, org)
			total += tag.RowsAffected()
			return err
		})
		if err != nil {
			return total, err
		}
	}
	return total, nil
}
