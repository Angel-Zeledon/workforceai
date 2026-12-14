package tenantdata_test

import (
	"archive/zip"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/artifacts"
	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/tenantdata"
)

const (
	elenaName  = "Elena Ramírez Soto"
	elenaEmail = "elena.ramirez@acme-uno.test"
)

// join adds a person to the organization of owner through the real invitation flow (a new account, or an existing one
// that proves its password).
func (e *env) join(t *testing.T, owner tenant, email, name string, existing bool) tenant {
	t.Helper()
	ctx := context.Background()
	inv, err := e.auth.CreateInvitation(ctx, principal(owner), email, auth.RoleMember)
	must(t, err)
	in := auth.AcceptInput{Token: inv.Token, Password: password}
	if !existing {
		in.Name = name
	}
	s, err := e.auth.AcceptInvitation(ctx, in, auth.ClientMeta{})
	must(t, err)
	if s.OrgID != owner.org {
		t.Fatalf("joined %s, want %s", s.OrgID, owner.org)
	}
	return tenant{sess: s, org: s.OrgID, user: s.User.ID, email: email}
}

func (e *env) exec(t *testing.T, org, sql string, args ...any) {
	t.Helper()
	must(t, e.ownerExec(t, org, sql, args...))
}

// populatePerson writes things about one person into many kinds of tables, through the real stores where there is one.
func (e *env) populatePerson(t *testing.T, owner, p tenant) {
	t.Helper()
	ctx := context.Background()
	org, st := owner.org, e.st
	octx := application.WithOrg(ctx, org)
	now := time.Now().UTC()
	// private chat (owned), a shared chat she wrote in (kept, de-attributed)
	conv := domain.ChatPrivateConv("sales", p.user)
	must(t, st.CreateConversation(ctx, org, domain.Conversation{ID: conv, Title: "Chat de " + elenaName, Participants: []string{p.user}, LastMessageAt: now}))
	must(t, st.AddMessage(ctx, org, domain.Message{ID: "pm1-" + org, ConversationID: conv, From: p.user, To: "sales", Kind: "chat", Text: "mi correo es " + elenaEmail, AuthorID: p.user, AuthorName: elenaName, TS: now}))
	must(t, st.AddMessage(ctx, org, domain.Message{ID: "pm2-" + org, ConversationID: conv, From: "sales", To: p.user, Kind: "chat", Text: "Hola " + elenaName, TS: now.Add(time.Second)}))
	must(t, st.CreateConversation(ctx, org, domain.Conversation{ID: "shared-" + org, Title: "Equipo", Participants: []string{p.user, "sales"}, LastMessageAt: now}))
	must(t, st.AddMessage(ctx, org, domain.Message{ID: "pm3-" + org, ConversationID: "shared-" + org, From: "user", To: "all", Kind: "chat", Text: "informe listo", AuthorID: p.user, AuthorName: elenaName, TS: now}))
	e.exec(t, org, `INSERT INTO conversation_contexts (org_id, conversation_id, summary) VALUES ($1, $2, $3)`, conv, "Resumen: "+elenaName+" pidió una propuesta")
	// devices, quota, notes the assistant keeps about her, a memory document and a request that quote her
	if _, err := (&postgres.PushStore{S: st}).SavePushSubscription(ctx, push.Subscription{ID: "ps-" + p.user, OrgID: org, UserID: p.user, Endpoint: "https://push.example/E-" + p.user,
		P256dh: "P-" + p.user, Auth: "A-" + p.user, UserAgent: "ua", CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	e.exec(t, org, `INSERT INTO person_quotas (org_id, person_id, monthly_usd, set_by) VALUES ($1, $2, 5, $3)`, p.user, owner.user)
	e.exec(t, org, `INSERT INTO team_notes (id, org_id, scope, owner_ref, text, created_by, created_at) VALUES ('tn-p', $1, 'person', $2, $3, 'agent', now())`, p.user, "A "+elenaName+" le gusta el café")
	e.exec(t, org, `INSERT INTO memory_docs (org_id, id, kind, ref, title, body, agent_id, scope, embedding, embed_model, embed_hash)
		VALUES ($1, 'md-p', 'note', 'memory:p', 'Preferencias', $2, 'sales', 'agent', ARRAY[0.1,0.2]::real[], 'm', 'h')`, elenaName+" prefiere reuniones por la mañana en Ramírez")
	e.exec(t, org, `UPDATE requests SET text = $2 WHERE org_id = $1 AND id = $3`, "Preparar propuesta para "+elenaName, "rq-"+org)
	e.exec(t, org, `INSERT INTO request_runs (org_id, request_id, requested_by) VALUES ($1, $3, $2)`, p.user, "rq-"+org)
	e.exec(t, org, `UPDATE approvals SET requested_by = $2, details = $3 WHERE org_id = $1 AND id = $4`, p.user, "Pedido de "+elenaName, "ap-"+org)
	// records the company keeps: an artifact, a skill, versions, a promotion, a file, house rules
	as := &postgres.ArtifactStore{S: st}
	content := []byte(`{"schema":"aiw.doc/1","doc":{"type":"doc","content":[]}}`)
	ref := artifacts.ActorRef{Kind: "user", ID: p.user}
	m := artifacts.Meta{ID: "art-p-" + org, Kind: artifacts.KindDoc, Title: "Propuesta", Status: "draft", HeadVersion: 1, CreatedBy: ref, LastAuthor: ref, Progress: 100, BuildState: "done", Locale: "es", CreatedAt: now, UpdatedAt: now, SizeBytes: len(content)}
	must(t, as.Create(ctx, org, artifacts.Stored{Meta: m, Content: content}, artifacts.Version{VersionInfo: artifacts.VersionInfo{ArtifactID: m.ID, Version: 1, Author: ref, Source: "create", CreatedAt: now}, Content: content}))
	e.exec(t, org, `INSERT INTO skills (org_id, id, name, description, status, source, current_version, created_by) VALUES ($1, 'sk-p', 'skill-p', 'd', 'active', 'created', 1, $2)`, p.user)
	e.exec(t, org, `INSERT INTO skill_versions (org_id, skill_id, version, author, description) VALUES ($1, 'sk-p', 1, $2, 'd')`, p.user)
	e.exec(t, org, `INSERT INTO agent_profile_versions (org_id, agent_id, version, author, diff, snapshot) VALUES ($1, 'sales', 1, $2, '[]', '{}')`, p.user)
	e.exec(t, org, `INSERT INTO agent_promotions (org_id, id, agent_id, kind, from_env, to_env, version, config_hash, status, requested_by, author) VALUES ($1, 'pr-p', 'sales', 'promote', 'test', 'production', 1, 'h', 'pending', $2, $2)`, p.user)
	e.exec(t, org, `INSERT INTO house_rules_versions (org_id, scope, ref, version, id, body, author_id, author_name) VALUES ($1, 'company', '', 1, 'hr-p', 'regla', $2, $3)`, p.user, elenaName)
	dsvc := drive.New(drive.Config{Store: &postgres.DriveStore{S: st}, Objects: &postgres.ObjectStore{S: st}, OrgID: org})
	if _, err := dsvc.Write(octx, drive.Human(p.user), drive.WriteInput{Path: "/Shared/de-elena.txt", Data: []byte("contenido de la empresa")}); err != nil {
		t.Fatal(err)
	}
	// RR. HH. and Legal (internal/hrlegal): a contract she owns, a rights request of hers, a confidential case in which she is
	// the subject and a payroll review that lists her
	e.exec(t, org, `INSERT INTO hl_docs (org_id, kind, id, dept_id, data, created_by) VALUES ($1, 'contract', 'hlc-p', 'dep-legal', $2::jsonb, $3)`,
		`{"title":"Proveedor Norte","owner":"`+p.user+`","parties":["`+elenaName+`"]}`, p.user)
	e.exec(t, org, `INSERT INTO hl_private (org_id, kind, id, case_id, data, created_by) VALUES ($1, 'case', 'hlcase-p', 'hlcase-p', $2::jsonb, $3)`,
		`{"title":"Investigación interna","subject":"`+p.user+`","note":"entrevista a `+elenaName+` (`+elenaEmail+`)"}`, owner.user)
	e.exec(t, org, `INSERT INTO hl_private (org_id, kind, id, case_id, data, created_by) VALUES ($1, 'payroll_snapshot', 'hlpay-p', '', $2::jsonb, $3)`,
		`{"period":"2026-11","rows":[{"employee":"`+p.user+`","gross":1000}]}`, owner.user)
	// Operations and IT (opsit_docs) and the treasury / compliance / quality records (work_records) hold person ids inside
	// their JSON: an access request about her (by ref), a ticket she asked for, a signatory, an incident she reported, a
	// record sealed to her, and audit fieldwork that names her (confidential: scrubbed, never exported)
	e.exec(t, org, `INSERT INTO opsit_docs (org_id, kind, id, dept_id, ref, data, created_by) VALUES ($1, 'access_request', 'oa-p', 'dep-ti', $2, $3::jsonb, $4)`,
		p.user, `{"person":"`+p.user+`","name":"`+elenaName+`","kind":"joiner","systems":["ERP"]}`, owner.user)
	e.exec(t, org, `INSERT INTO opsit_docs (org_id, kind, id, dept_id, ref, data, created_by) VALUES ($1, 'ticket', 'ot-p', 'dep-ti', $2, $3::jsonb, $2)`,
		p.user, `{"title":"VPN de OPSIT-TICKET","requester":"`+p.user+`","requester_name":"`+elenaName+`"}`)
	e.exec(t, org, `INSERT INTO work_records (org_id, id, kind, office_id, status, data, created_by) VALUES ($1, 'wr-tre', 'tre_account', 'dep-tre', 'active', $2::jsonb, $3)`,
		`{"alias":"WR-ACCOUNT","signatories":[{"person_id":"`+p.user+`","name":"`+elenaName+`","class":"A"}]}`, owner.user)
	e.exec(t, org, `INSERT INTO work_records (org_id, id, kind, office_id, status, data, created_by) VALUES ($1, 'wr-inc', 'qe_incident', 'dep-qua', 'reported', $2::jsonb, $3)`,
		`{"description":"WR-INCIDENT resbalón","reported_by":"`+p.user+`"}`, p.user)
	e.exec(t, org, `INSERT INTO work_records (org_id, id, kind, office_id, status, audience, data, created_by) VALUES ($1, 'wr-sealed', 'grc_risk', 'dep-cum', 'open', ARRAY[$2,'u-other']::text[], $3::jsonb, $4)`,
		p.user, `{"title":"WR-SEALED riesgo"}`, owner.user)
	e.exec(t, org, `INSERT INTO work_records (org_id, id, kind, office_id, status, data, created_by) VALUES ($1, 'wr-aud', 'grc_audit', 'dep-cum', 'fieldwork', $2::jsonb, $3)`,
		`{"title":"WR-AUDIT","fieldwork":["se entrevistó a `+elenaName+` (`+elenaEmail+`)"],"auditee":"`+p.user+`"}`, owner.user)
	// the audit trail: she acts, she is the subject, someone else's entry quotes her
	must(t, st.AddAudit(ctx, org, domain.AuditLog{Actor: p.user, Action: "login", Entity: "user", EntityID: p.user, Details: map[string]any{"email": elenaEmail, "n": 1}}))
	must(t, st.AddAudit(ctx, org, domain.AuditLog{Actor: owner.user, Action: "member.role_changed", Entity: "user", EntityID: p.user, Details: map[string]any{"who": elenaName, "to": "member"}}))
	must(t, st.AddAudit(ctx, org, domain.AuditLog{Actor: owner.user, Action: "note", Entity: "x", EntityID: "x1", Details: map[string]any{"text": "unrelated entry about nobody"}}))
}

// strangers: everything in the schema that mentions the person after an erasure.
func (e *env) mentions(t *testing.T, needle string) []string {
	t.Helper()
	ctx := context.Background()
	rows, err := e.owner.Query(ctx, `SELECT c.relname FROM pg_class c WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema()) AND c.relkind IN ('r','p') ORDER BY 1`)
	must(t, err)
	tables, err := pgx.CollectRows(rows, pgx.RowTo[string])
	must(t, err)
	var out []string
	for _, tbl := range tables {
		if n := e.count(t, `SELECT count(*) FROM `+pgx.Identifier{tbl}.Sanitize()+` t WHERE t::text ~* $1`, needle); n > 0 {
			out = append(out, tbl)
		}
	}
	return out
}

func unzipAll(t *testing.T, b []byte) map[string]string {
	t.Helper()
	zr, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	must(t, err)
	out := map[string]string{}
	for _, f := range zr.File {
		rc, err := f.Open()
		must(t, err)
		data, err := io.ReadAll(rc)
		rc.Close()
		must(t, err)
		out[f.Name] = string(data)
	}
	return out
}

func (e *env) openHold(t *testing.T, org, scope, target string) string {
	t.Helper()
	id := "h-" + scope
	e.exec(t, org, `INSERT INTO legal_holds (org_id, id, scope, target, reason, opened_by) VALUES ($1, $2, $3, $4, 'litigio de prueba', 'x')`, id, scope, target)
	return id
}

func (e *env) closeHold(t *testing.T, org, id string) {
	t.Helper()
	e.exec(t, org, `UPDATE legal_holds SET closed_at = now(), closed_by = 'x' WHERE org_id = $1 AND id = $2`, id)
}

func (e *env) personEnv() {
	lh := &legalhold.PgStore{DB: e.st}
	e.td.Owner = e.owner
	e.td.Holds = &legalhold.Service{Store: lh, Expand: lh, Resolver: lh}
}

// TestPGPersonAccessAndErasure is the whole story: one person of a company with two companies in the database. Her
// data is exported, a legal hold stops the erasure and changes nothing, then the erasure removes her everywhere
// (memory and search included), keeps the work and the audit trail with a valid hash chain, and never touches the
// other company or the account she keeps there.
func TestPGPersonAccessAndErasure(t *testing.T) {
	e := setup(t)
	e.personEnv()
	ctx := context.Background()
	a := e.register(t, "owner@acme-uno.test", "Acme Uno")
	b := e.register(t, "owner@acme-dos.test", "Acme Dos")
	e.populate(t, a)
	e.populate(t, b)
	elena := e.join(t, a, elenaEmail, elenaName, false)
	e.populatePerson(t, a, elena)
	// a second person who belongs to BOTH companies: only company A's data of hers may go
	e.join(t, b, "bea@multi.test", "Bea Multi", false)
	bea := e.join(t, a, "bea@multi.test", "", true)
	bea.email = "bea@multi.test"
	marta := e.join(t, b, "marta@acme-dos.test", "Marta Dos", false) // a person of company B only
	e.exec(t, a.org, `INSERT INTO person_quotas (org_id, person_id, monthly_usd, set_by) VALUES ($1, $2, 3, $3)`, bea.user, a.user)
	e.exec(t, b.org, `INSERT INTO person_quotas (org_id, person_id, monthly_usd, set_by) VALUES ($1, $2, 4, $3)`, bea.user, b.user)

	before, err := verifyChain(e, a.org)
	must(t, err)
	if !before.OK || before.Redacted != 0 {
		t.Fatalf("chain before: %+v", before)
	}
	if got := e.mentions(t, elenaEmail+"|"+elenaName+"|"+elena.user); len(got) < 15 {
		t.Fatalf("the fixture must mention her in many tables, only: %v", got)
	}
	chainBefore := e.chainRows(t, a.org)
	snapB := e.snapshot(t, b.org)

	// ---- access (art. 15) ----
	plan, err := e.td.PersonPlan(ctx, a.org, elena.user)
	must(t, err)
	if plan.Person.Name != elenaName || plan.Chats != 1 || plan.Messages != 2 || plan.Notes != 1 || plan.Sessions < 1 || plan.AuditEntries < 2 || plan.Mentions < 4 || plan.Deattributed < 8 || plan.Held {
		t.Fatalf("plan: %+v", plan)
	}
	var zipBuf bytes.Buffer
	if _, err := e.td.ExportPerson(ctx, a.org, elena.user, a.user, &zipBuf); err != nil {
		t.Fatal(err)
	}
	files := unzipAll(t, zipBuf.Bytes())
	for _, want := range []struct{ file, text string }{
		{"account.json", elenaEmail}, {"conversations.jsonl", "Chat de " + elenaName}, {"messages.jsonl", "mi correo es " + elenaEmail},
		{"team_notes.jsonl", "le gusta el café"}, {"artifacts.jsonl", elena.user}, {"requests.jsonl", "Preparar propuesta"},
		{"audit_logs.jsonl", "member.role_changed"}, {"memberships.jsonl", elena.user}, {"agent_promotions.jsonl", "pr-p"},
		{"mentions_memory_docs_body.jsonl", "prefiere reuniones"}, {"MANIFEST.json", "format_version"}, {"README.txt", "mentions_*"},
	} {
		if !strings.Contains(files[want.file], want.text) {
			t.Errorf("export: %s lacks %q (files: %v)", want.file, want.text, keys(files))
		}
	}
	// her contract is hers to see; the confidential case and the payroll review are other people's records and never go in a download
	if !strings.Contains(files["mentions_hl_docs_data.jsonl"], "Proveedor Norte") {
		t.Errorf("export lacks her HR/Legal record (files: %v)", keys(files))
	}
	for name, body := range files {
		if strings.Contains(name, "hl_private") || strings.Contains(body, "Investigación interna") || strings.Contains(body, "hlpay-p") {
			t.Errorf("the export of a person holds confidential HR/Legal material: %s", name)
		}
	}
	// the operational records that name her are hers to see; the audit work that names her is not given in a download
	for file, text := range map[string]string{"mentions_opsit_docs_data.jsonl": "OPSIT-TICKET", "opsit_docs.jsonl": "joiner", "mentions_work_records_data.jsonl": "WR-ACCOUNT", "work_records.jsonl": "WR-SEALED"} {
		if !strings.Contains(files[file], text) {
			t.Errorf("export: %s lacks %q (files: %v)", file, text, keys(files))
		}
	}
	for name, body := range files {
		if strings.Contains(body, "WR-AUDIT") || strings.Contains(body, "se entrevistó a") {
			t.Errorf("the export of a person holds confidential audit work: %s", name)
		}
	}
	all := strings.Join(values(files), "\n")
	for _, secret := range []string{"password_hash", "argon2", "P-" + elena.user, "A-" + elena.user, "E-" + elena.user} {
		if strings.Contains(all, secret) && secret != "password_hash" {
			t.Errorf("the export of a person leaks a secret: %s", secret)
		}
	}
	if strings.Contains(all, "password_hash\":\"$") || strings.Contains(all, "$argon2") {
		t.Error("the export holds a password hash")
	}
	for _, other := range []string{b.org, marta.user, "marta@acme-dos.test", "Marta Dos", "secret of " + b.org, "owner@acme-dos.test"} {
		if strings.Contains(all, other) {
			t.Errorf("the export of a person of A holds data of B: %q", other)
		}
	}
	if strings.Contains(all, a.email) && !strings.Contains(files["audit_logs.jsonl"], a.user) {
		t.Log("owner e-mail appears only where the owner acted on her")
	}

	// ---- another company's person, a stranger, an empty id ----
	for _, who := range []string{marta.user, "no-such-user", ""} {
		if _, err := e.td.PersonPlan(ctx, a.org, who); !errors.Is(err, tenantdata.ErrPersonNotFound) {
			t.Errorf("plan of %q in company A: %v, want not found", who, err)
		}
		var sink bytes.Buffer
		if _, err := e.td.ExportPerson(ctx, a.org, who, a.user, &sink); !errors.Is(err, tenantdata.ErrPersonNotFound) || sink.Len() != 0 {
			t.Errorf("export of %q in company A: %v (%d bytes written)", who, err, sink.Len())
		}
		if _, err := e.td.ErasePerson(ctx, a.org, who, tenantdata.ErasureOptions{By: a.user, ByRole: "owner", Confirm: "marta@acme-dos.test"}); !errors.Is(err, tenantdata.ErrPersonNotFound) {
			t.Errorf("erase of %q in company A: %v, want not found", who, err)
		}
	}

	// ---- guards that change nothing ----
	officeID := "dep-legal"
	e.exec(t, a.org, `INSERT INTO office_members (org_id, office_id, user_id, role, added_by) VALUES ($1, $2, $3, 'member', 'x')`, officeID, elena.user)
	frozen := e.snapshot(t, a.org)
	same := func(why string) {
		t.Helper()
		now := e.snapshot(t, a.org)
		for tbl, v := range frozen {
			if tbl != "legal_holds" && now[tbl] != v {
				t.Errorf("%s: table %s changed", why, tbl)
			}
		}
	}
	opts := tenantdata.ErasureOptions{By: a.user, ByRole: "owner", Confirm: elenaName}
	if _, err := e.td.ErasePerson(ctx, a.org, elena.user, tenantdata.ErasureOptions{By: a.user, ByRole: "owner", Confirm: "otra persona"}); !errors.Is(err, tenantdata.ErrConfirmMismatch) {
		t.Fatalf("wrong confirmation: %v", err)
	}
	same("wrong confirmation")
	if _, err := e.td.ErasePerson(ctx, a.org, elena.user, tenantdata.ErasureOptions{By: elena.user, ByRole: "member", Confirm: elenaName}); !errors.Is(err, tenantdata.ErrEraseSelf) {
		t.Fatalf("erase self: %v", err)
	}
	if _, err := e.td.ErasePerson(ctx, a.org, a.user, tenantdata.ErasureOptions{By: elena.user, ByRole: "admin", Confirm: a.email}); !errors.Is(err, tenantdata.ErrLastOwner) {
		t.Fatalf("an administrator erasing the owner: %v", err)
	}
	if _, err := e.td.ErasePerson(ctx, a.org, a.user, tenantdata.ErasureOptions{By: "x", ByRole: "owner", Confirm: a.email}); !errors.Is(err, tenantdata.ErrLastOwner) {
		t.Fatalf("erasing the only owner: %v", err)
	}
	same("guards")

	// ---- legal hold: on her, on the whole company, on her department: nothing changes ----
	for _, h := range [][2]string{{"person", elena.user}, {"org", ""}, {"department", officeID}} {
		id := e.openHold(t, a.org, h[0], h[1])
		if p, err := e.td.PersonPlan(ctx, a.org, elena.user); err != nil || !p.Held || p.HeldReason == "" {
			t.Errorf("hold %v: plan held = %v %v", h, p.Held, err)
		}
		if _, err := e.td.ErasePerson(ctx, a.org, elena.user, opts); !errors.Is(err, tenantdata.ErrPersonHeld) || !errors.Is(err, legalhold.ErrHeld) {
			t.Errorf("hold %v: erase = %v, want ErrPersonHeld", h, err)
		}
		same("legal hold " + h[0])
		// the export (right of access) is never blocked by a hold
		var sink bytes.Buffer
		if _, err := e.td.ExportPerson(ctx, a.org, elena.user, a.user, &sink); err != nil || sink.Len() == 0 {
			t.Errorf("hold %v: export %v", h, err)
		}
		e.closeHold(t, a.org, id)
	}

	// ---- the erasure, with the mapping kept sealed for a while (grace) ----
	e.td.ShredGrace = time.Hour
	res, err := e.td.ErasePerson(ctx, a.org, elena.user, opts)
	if err != nil {
		t.Fatalf("erase: %v", err)
	}
	if res.Deleted < 8 || res.Deattributed < 8 || res.Mentions < 3 || res.AuditEntries < 2 || !res.AccountGone || res.Shredded || !strings.HasPrefix(res.Pseudonym, "erased-") {
		t.Fatalf("result: %+v", res)
	}
	// while the mapping is sealed, compliance can prove who the pseudonym was; the id is nowhere else
	who, err := e.td.OpenSubject(ctx, a.org, res.Pseudonym)
	if err != nil || who != elena.user {
		t.Fatalf("OpenSubject = %q %v", who, err)
	}
	if got := e.mentions(t, "erased-"); len(got) < 5 {
		t.Errorf("the pseudonym is in too few tables: %v", got)
	}
	// ... and shredded on time: nobody can open it again
	e.exec(t, a.org, `UPDATE person_erasures SET shred_after = now() - interval '1 minute' WHERE org_id = $1`)
	if n, err := e.td.ShredDue(ctx); err != nil || n != 1 {
		t.Fatalf("ShredDue = %d %v", n, err)
	}
	if _, err := e.td.OpenSubject(ctx, a.org, res.Pseudonym); err == nil {
		t.Fatal("the mapping can be opened after it was shredded")
	}
	var keyLeft, sealedLeft int
	must(t, e.owner.QueryRow(ctx, `SELECT count(*) FILTER (WHERE erase_key IS NOT NULL), count(*) FILTER (WHERE subject_sealed IS NOT NULL) FROM person_erasures`).Scan(&keyLeft, &sealedLeft))
	if keyLeft != 0 || sealedLeft != 0 {
		t.Fatalf("shredded mapping still has key=%d sealed=%d", keyLeft, sealedLeft)
	}

	// nothing of her is left anywhere in the database, not in memory, not in the search vectors
	if got := e.mentions(t, strings.NewReplacer(".", `\.`).Replace(elenaEmail)+"|"+elenaName+"|"+elena.user); len(got) != 0 {
		t.Errorf("after the erasure she is still named in: %v", got)
		for _, tbl := range got {
			rows, _ := e.owner.Query(ctx, `SELECT left(t::text, 700) FROM `+pgx.Identifier{tbl}.Sanitize()+` t WHERE t::text ~* $1 LIMIT 2`, strings.NewReplacer(".", `\.`).Replace(elenaEmail)+"|"+elenaName+"|"+elena.user)
			for rows.Next() {
				var x string
				_ = rows.Scan(&x)
				t.Logf("LEFT %s: %s", tbl, x)
			}
			rows.Close()
		}
	}
	if n := e.count(t, `SELECT count(*) FROM memory_docs WHERE tsv @@ plainto_tsquery('spanish', 'Elena')`); n != 0 {
		t.Errorf("her first name is still findable in the memory search: %d", n)
	}
	if n := e.count(t, `SELECT count(*) FROM memory_docs WHERE tsv @@ plainto_tsquery('spanish', 'elena.ramirez')`); n != 0 {
		t.Errorf("her e-mail is still findable in the memory search: %d", n)
	}
	var emb *string
	must(t, e.owner.QueryRow(ctx, `SELECT embedding::text FROM memory_docs WHERE org_id = $1 AND kind = 'note' AND ref LIKE 'memory:%' AND body LIKE '%reuniones por la mañana%'`, a.org).Scan(&emb))
	if emb != nil {
		t.Errorf("the embedding of a scrubbed memory document must be dropped (it encodes the old text): %v", *emb)
	}
	// what the company owns stays, without her
	for q, want := range map[string]int64{
		`SELECT count(*) FROM artifacts WHERE org_id = $1 AND id = 'art-p-` + a.org + `'`:                                           1,
		`SELECT count(*) FROM artifacts WHERE org_id = $1 AND created_by->>'id' LIKE 'erased-%'`:                                    1,
		`SELECT count(*) FROM artifact_versions WHERE org_id = $1 AND author->>'id' LIKE 'erased-%'`:                                1,
		`SELECT count(*) FROM skills WHERE org_id = $1 AND created_by LIKE 'erased-%'`:                                              1,
		`SELECT count(*) FROM skill_versions WHERE org_id = $1 AND author LIKE 'erased-%'`:                                          1,
		`SELECT count(*) FROM agent_profile_versions WHERE org_id = $1 AND author LIKE 'erased-%'`:                                  1,
		`SELECT count(*) FROM agent_promotions WHERE org_id = $1 AND requested_by LIKE 'erased-%' AND status = 'pending'`:           1,
		`SELECT count(*) FROM house_rules_versions WHERE org_id = $1 AND author_id LIKE 'erased-%' AND author_name LIKE 'erased-%'`: 1,
		`SELECT count(*) FROM drive_files WHERE org_id = $1 AND created_by->>'id' LIKE 'erased-%'`:                                  1,
		`SELECT count(*) FROM drive_versions WHERE org_id = $1 AND author->>'id' LIKE 'erased-%'`:                                   1,
		`SELECT count(*) FROM requests WHERE org_id = $1 AND id = 'rq-` + a.org + `'`:                                               1,
		`SELECT count(*) FROM approvals WHERE org_id = $1 AND requested_by LIKE 'erased-%'`:                                         1,
		`SELECT count(*) FROM messages WHERE org_id = $1 AND id = 'pm3-` + a.org + `' AND author_id LIKE 'erased-%'`:                1,
		`SELECT count(*) FROM conversations WHERE org_id = $1 AND owner_id <> '' AND id LIKE '%` + elena.user + `'`:                 0,
		`SELECT count(*) FROM messages WHERE org_id = $1 AND owner_id = '` + elena.user + `'`:                                       0,
		`SELECT count(*) FROM team_notes WHERE org_id = $1 AND scope = 'person'`:                                                    0,
		`SELECT count(*) FROM push_subscriptions WHERE org_id = $1 AND user_id = '` + elena.user + `'`:                              0,
		`SELECT count(*) FROM memberships WHERE org_id = $1 AND user_id = '` + elena.user + `'`:                                     0,
		`SELECT count(*) FROM users WHERE id = '` + elena.user + `' AND $1 <> ''`:                                                   0,
		`SELECT count(*) FROM requests WHERE org_id = $1 AND text LIKE '%erased-%'`:                                                 1,
	} {
		if got := e.count(t, q, a.org); got != want {
			t.Errorf("%s = %d, want %d", q, got, want)
		}
	}
	// the operational and work records stay, with the pseudonym where she was; the sealed record keeps its other reader
	for q, want := range map[string]int64{
		`SELECT count(*) FROM opsit_docs WHERE org_id = $1 AND id IN ('oa-p','ot-p') AND ref LIKE 'erased-%' AND data::text LIKE '%erased-%'`:      2,
		`SELECT count(*) FROM opsit_docs WHERE org_id = $1 AND id = 'oa-p' AND data->'systems' = '["ERP"]'::jsonb`:                                 1,
		`SELECT count(*) FROM work_records WHERE org_id = $1 AND id = 'wr-tre' AND data::text LIKE '%erased-%' AND data::text LIKE '%WR-ACCOUNT%'`: 1,
		`SELECT count(*) FROM work_records WHERE org_id = $1 AND id = 'wr-inc' AND created_by LIKE 'erased-%' AND data::text LIKE '%erased-%'`:     1,
		`SELECT count(*) FROM work_records WHERE org_id = $1 AND id = 'wr-sealed' AND audience[1] LIKE 'erased-%' AND audience[2] = 'u-other'`:     1,
		`SELECT count(*) FROM work_records WHERE org_id = $1 AND id = 'wr-aud' AND data::text LIKE '%erased-%'`:                                    1,
	} {
		if got := e.count(t, q, a.org); got != want {
			t.Errorf("%s = %d, want %d", q, got, want)
		}
	}
	// the owner and every other person are intact
	for _, q := range []string{
		`SELECT count(*) FROM memberships WHERE org_id = $1 AND user_id = '` + a.user + `'`,
		`SELECT count(*) FROM requests WHERE org_id = $1`, `SELECT count(*) FROM drive_files WHERE org_id = $1`,
		`SELECT count(*) FROM conversations WHERE org_id = $1 AND id = 'cv-` + a.org + `'`,
	} {
		if e.count(t, q, a.org) < 1 {
			t.Errorf("the company lost data it owns: %s", q)
		}
	}

	// ---- the audit trail: kept, chain valid, personal fields pseudonymized ----
	after, err := verifyChain(e, a.org)
	must(t, err)
	if !after.OK || after.Redacted < 2 {
		t.Fatalf("chain after the erasure: %+v", after)
	}
	chainAfter := e.chainRows(t, a.org)
	if len(chainAfter) != len(chainBefore) {
		t.Fatalf("audit entries before %d, after %d: none may be deleted", len(chainBefore), len(chainAfter))
	}
	redacted := 0
	for seq, b4 := range chainBefore {
		a4 := chainAfter[seq]
		if a4.hash != b4.hash || a4.prev != b4.prev || a4.action != b4.action || a4.ts != b4.ts {
			t.Errorf("seq %d: hash, link, action or time changed", seq)
		}
		if a4.actor != b4.actor || a4.entityID != b4.entityID || a4.details != b4.details {
			redacted++
		}
	}
	if redacted < 2 || int64(redacted) != after.Redacted {
		t.Errorf("redacted entries = %d, verify reports %d", redacted, after.Redacted)
	}
	if n := e.count(t, `SELECT count(*) FROM audit_logs WHERE org_id = $1 AND actor LIKE 'erased-%' AND entity_id LIKE 'erased-%'`, a.org); n < 1 {
		t.Errorf("her own entries should name the pseudonym as actor and entity: %d", n)
	}
	// the ledger is append-only, and the audit trail refuses any edit outside an erasure
	for _, stmt := range []string{`UPDATE audit_redactions SET digest = repeat('0', 64) WHERE org_id = $1`, `DELETE FROM audit_redactions WHERE org_id = $1`,
		`UPDATE audit_logs SET actor = 'x' WHERE org_id = $1`, `UPDATE audit_logs SET hash = 'x' WHERE org_id = $1`, `DELETE FROM audit_logs WHERE org_id = $1`} {
		if err := e.ownerTx(t, a.org, stmt); err == nil || !strings.Contains(err.Error(), "append-only") {
			t.Errorf("%s: %v", stmt, err)
		}
	}
	// the erasure door of ANOTHER organization does not open this one; and not even the erasure of this one lets hash/seq change
	tx, err := e.owner.Begin(ctx)
	must(t, err)
	_, _ = tx.Exec(ctx, `SELECT set_config('app.org_id', $1, true), set_config('app.erase_org', $2, true)`, a.org, b.org)
	if _, err := tx.Exec(ctx, `UPDATE audit_logs SET actor = 'x' WHERE org_id = $1 AND seq = 1`, a.org); err == nil {
		t.Error("the erasure of company B rewrote an audit entry of company A")
	}
	_ = tx.Rollback(ctx)
	tx, err = e.owner.Begin(ctx)
	must(t, err)
	_, _ = tx.Exec(ctx, `SELECT set_config('app.org_id', $1, true), set_config('app.erase_org', $1, true)`, a.org)
	for _, stmt := range []string{`UPDATE audit_logs SET hash = repeat('0', 64) WHERE org_id = $1 AND seq = 1`, `UPDATE audit_logs SET actor = 'x' WHERE org_id = $1 AND seq = 1` /* no ledger row */} {
		if _, err := tx.Exec(ctx, stmt, a.org); err == nil {
			t.Errorf("inside an erasure %q went through", stmt)
		}
		_ = tx.Rollback(ctx)
		tx, _ = e.owner.Begin(ctx)
		_, _ = tx.Exec(ctx, `SELECT set_config('app.org_id', $1, true), set_config('app.erase_org', $1, true)`, a.org)
	}
	_ = tx.Rollback(ctx)
	// somebody who edits a redacted entry behind the trigger's back is caught by the digest of the ledger
	_, err = e.owner.Exec(ctx, `ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_no_change`)
	must(t, err)
	e.exec(t, a.org, `UPDATE audit_logs SET details = '{"who":"another"}' WHERE org_id = $1 AND actor LIKE 'erased-%' AND action = 'login'`)
	tampered, err := verifyChain(e, a.org)
	must(t, err)
	if tampered.OK || tampered.Reason != "hash_mismatch" {
		t.Errorf("a redacted entry edited afterwards must break the chain: %+v", tampered)
	}
	_, err = e.owner.Exec(ctx, `ALTER TABLE audit_logs ENABLE TRIGGER audit_logs_no_change`)
	must(t, err)

	// ---- company B and the account she keeps there ----
	if now := e.snapshot(t, b.org); !equalMaps(snapB, now) {
		t.Error("the erasure in company A changed company B")
	}

	// ---- erasing a member of two companies: only this company's data, the account stays ----
	if _, err := e.td.ErasePerson(ctx, a.org, bea.user, tenantdata.ErasureOptions{By: a.user, ByRole: "owner", Confirm: "nadie@nope"}); !errors.Is(err, tenantdata.ErrConfirmMismatch) {
		t.Fatalf("confirmation by e-mail of somebody else: %v", err)
	}
	e.td.ShredGrace = 0 // no grace: the mapping is destroyed in the same transaction
	if res, err := e.td.ErasePerson(ctx, a.org, bea.user, tenantdata.ErasureOptions{By: a.user, ByRole: "owner", Confirm: strings.ToUpper(bea.email)}); err != nil || res.AccountGone || !res.Shredded {
		t.Fatalf("erase a person of two companies: %+v %v", res, err)
	}
	if e.count(t, `SELECT count(*) FROM users WHERE id = $1`, bea.user) != 1 || e.count(t, `SELECT count(*) FROM memberships WHERE user_id = $1 AND org_id = $2`, bea.user, b.org) != 1 {
		t.Error("the account (and her membership of company B) must survive the erasure from company A")
	}
	if e.count(t, `SELECT count(*) FROM memberships WHERE user_id = $1 AND org_id = $2`, bea.user, a.org) != 0 ||
		e.count(t, `SELECT count(*) FROM person_quotas WHERE person_id = $1 AND org_id = $2`, bea.user, a.org) != 0 ||
		e.count(t, `SELECT count(*) FROM person_quotas WHERE person_id = $1 AND org_id = $2`, bea.user, b.org) != 1 {
		t.Error("her data of A must go and her data of B must stay")
	}
	if now := e.snapshot(t, b.org); !equalMaps(snapB, now) {
		t.Error("erasing a person shared with company B changed company B")
	}
	// and the record of erasures names nobody
	list, err := e.td.Erasures(ctx, a.org)
	must(t, err)
	raw, _ := json.Marshal(list)
	if len(list) != 2 || strings.Contains(string(raw), elena.user) || strings.Contains(string(raw), "Elena") || strings.Contains(string(raw), bea.user) {
		t.Errorf("record of erasures: %s", raw)
	}
	// the application role reads its own company's record and nothing of another one, and writes none
	var seenB int
	must(t, e.st.WithOrgTx(ctx, b.org, func(tx pgx.Tx) error {
		return tx.QueryRow(ctx, `SELECT (SELECT count(*) FROM person_erasures) + (SELECT count(*) FROM audit_redactions)`).Scan(&seenB)
	}))
	if seenB != 0 {
		t.Errorf("company B sees %d rows of A's erasure ledgers", seenB)
	}
	if err := e.st.WithOrgTx(ctx, a.org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO person_erasures (org_id, id, pseudonym, shredded_at) VALUES ($1, 'x', 'erased-0123456789abcdef', now())`, a.org)
		return err
	}); err == nil {
		t.Error("the application role wrote the erasure ledger")
	}
	if err := e.st.WithOrgTx(ctx, a.org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `SELECT set_config('app.erase_org', $1, true)`, a.org)
		if err != nil {
			return err
		}
		_, err = tx.Exec(ctx, `UPDATE audit_logs SET actor = 'x' WHERE org_id = $1`, a.org)
		return err
	}); err == nil {
		t.Error("the application role rewrote the audit trail by setting the erasure flag itself")
	}
	_ = http.StatusOK
}

type auditRow struct{ actor, entityID, details, hash, prev, action, ts string }

func (e *env) chainRows(t *testing.T, org string) map[int64]auditRow {
	t.Helper()
	rows, err := e.owner.Query(context.Background(), `SELECT seq, actor, entity_id, details::text, hash, prev_hash, action, ts::text FROM audit_logs WHERE org_id = $1 AND seq IS NOT NULL ORDER BY seq`, org)
	must(t, err)
	defer rows.Close()
	out := map[int64]auditRow{}
	for rows.Next() {
		var seq int64
		var r auditRow
		must(t, rows.Scan(&seq, &r.actor, &r.entityID, &r.details, &r.hash, &r.prev, &r.action, &r.ts))
		out[seq] = r
	}
	return out
}

// chainOf is the chain source of one organization on the application store, as the verify endpoint uses it.
func verifyChain(e *env, org string) (audit.Report, error) {
	return application.VerifyChain(context.Background(), e.st, org, nil)
}

func equalMaps(a, b map[string]string) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

func keys(m map[string]string) []string {
	var out []string
	for k := range m {
		out = append(out, k)
	}
	return out
}

func values(m map[string]string) []string {
	var out []string
	for _, v := range m {
		out = append(out, v)
	}
	return out
}
