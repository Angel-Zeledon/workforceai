package postgres

import (
	"context"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/chatread"
	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/domain"
)

// The compliance search against the real database (TEST_DATABASE_URL), with the company's rule on reading personal
// chats (migration 1301): a personal chat (a private thread, agent:<agent>@<person>) is readable only for the people
// whose country has a rule that allows it, the departments left out of the query give nothing back whatever else the
// query names, and every read is logged where the application cannot edit or delete it.
func TestComplianceChatRulesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	ts := time.Now().UTC().Add(-time.Hour).Truncate(time.Microsecond)
	add := func(org, conv, text, author, office string) {
		t.Helper()
		if err := st.CreateConversation(ctx, org, domain.Conversation{ID: conv, Title: conv, Participants: []string{"user"}, LastMessageAt: ts}); err != nil && !strings.Contains(err.Error(), "duplicate") {
			t.Fatal(err)
		}
		if err := st.AddMessage(ctx, org, domain.Message{ID: "m-" + conv + "-" + text, ConversationID: conv, From: "user", To: "assistant", Kind: domain.MsgChat,
			Text: text, TS: ts, AuthorID: author, OfficeID: office}); err != nil {
			t.Fatal(err)
		}
	}
	add("org-a", "agent:sales@ana", "personal-ana contrato", "ana", "")
	add("org-a", "agent:sales@hans", "personal-hans contrato", "hans", "")
	add("org-a", "agent:sales@eva", "personal-eva contrato", "eva", "")
	add("org-a", "c-shared", "compartido contrato", "ana", "")
	add("org-a", "c-soporte", "soporte-privado contrato", "marta", "soporte")
	add("org-b", "agent:sales@bea", "personal-bea de otra empresa", "bea", "")

	cr := &chatread.Service{Store: &chatread.PgStore{DB: st}}
	var audited []chatread.Read
	cr.OnRead = func(_ context.Context, _ string, rs []chatread.Read) { audited = append(audited, rs...) }
	cs := &compliance.Service{Source: &compliance.PgSource{DB: st}, ChatPolicy: cr}
	texts := func(q compliance.Query) string {
		t.Helper()
		sum, err := cs.Search(ctx, "org-a", q)
		if err != nil {
			t.Fatal(err)
		}
		var b strings.Builder
		for _, r := range sum.Preview[compliance.KindConversations] {
			b.WriteString(r["texto"] + "|")
		}
		return b.String()
	}
	q := compliance.Query{Text: "contrato", Reader: "legal", Kinds: []string{compliance.KindConversations}}

	// 1. no rule: no personal chat comes out; the shared ones do
	got := texts(q)
	if strings.Contains(got, "personal-") || !strings.Contains(got, "compartido") || !strings.Contains(got, "soporte-privado") {
		t.Fatalf("with no rule only the shared work is readable: %s", got)
	}
	if len(audited) != 0 {
		t.Fatal("a read was logged when no personal chat was read")
	}
	// the same when naming the person or the chat service is built without a policy at all
	if got = texts(compliance.Query{Person: "ana", Text: "contrato", Reader: "legal"}); strings.Contains(got, "personal-ana") {
		t.Fatalf("naming the person opens her personal chat: %s", got)
	}
	noPolicy := &compliance.Service{Source: &compliance.PgSource{DB: st}}
	if sum, _ := noPolicy.Search(ctx, "org-a", q); sum.Counts[compliance.KindConversations] != 2 {
		t.Fatalf("without a policy a personal chat is never readable: %v", sum.Counts)
	}

	// 2. a rule for everybody else (with basis) and a closed one for DE: ana and eva open, hans does not
	if _, err := cr.Put(ctx, "org-a", chatread.Rule{Country: "*", Mode: chatread.ModeLegalBasis, LegalBasis: "política aceptada al ingresar", NotifyEmployee: true}, "cumpl"); err != nil {
		t.Fatal(err)
	}
	if _, err := cr.Put(ctx, "org-a", chatread.Rule{Country: "DE", Mode: chatread.ModeNone}, "cumpl"); err != nil {
		t.Fatal(err)
	}
	if err := cr.SetCountry(ctx, "org-a", "hans", "DE", "ti"); err != nil {
		t.Fatal(err)
	}
	q.Via = "compliance.search"
	got = texts(q)
	if !strings.Contains(got, "personal-ana") || !strings.Contains(got, "personal-eva") || strings.Contains(got, "personal-hans") {
		t.Fatalf("ana and eva (default rule) open, hans (DE) does not: %s", got)
	}
	if strings.Contains(got, "otra empresa") {
		t.Fatal("a personal chat of another organization was read")
	}
	if len(audited) != 2 {
		t.Fatalf("one read per person whose chat came out: %d", len(audited))
	}
	// the log is where the person sees it, with the basis of that moment, and nobody can edit or delete it
	n, err := cr.NoticeFor(ctx, "org-a", "ana")
	if err != nil || len(n.Reads) != 1 || n.Reads[0].Via != "compliance.search" || n.Reads[0].Basis != "política aceptada al ingresar" || n.Reads[0].ReaderID != "" {
		t.Fatalf("ana's notice: %+v %v", n, err)
	}
	if n, _ = cr.NoticeFor(ctx, "org-a", "hans"); len(n.Reads) != 0 || n.Readable {
		t.Fatalf("hans was never read: %+v", n)
	}
	for _, stmt := range []string{`UPDATE chat_read_log SET basis='x'`, `DELETE FROM chat_read_log`} {
		err := st.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error { _, err := tx.Exec(ctx, stmt); return err })
		if err == nil {
			t.Fatalf("the application role could run %s on the log of reads", stmt)
		}
	}

	// 3. the departments left out give nothing back, whatever else the query names
	q2 := q
	q2.ExcludeIDs = []string{"soporte"}
	if got = texts(q2); strings.Contains(got, "soporte-privado") || !strings.Contains(got, "compartido") {
		t.Fatalf("an excluded department came out: %s", got)
	}
	q2.Person = "marta" // naming the person who works there does not open it either
	if got = texts(q2); strings.Contains(got, "soporte-privado") {
		t.Fatalf("naming the person opened the excluded department: %s", got)
	}
	// the other kinds take the same exclusion without breaking (parameters of every query)
	if _, err := cs.Search(ctx, "org-a", compliance.Query{Text: "x", ExcludeIDs: []string{"soporte", "a-1"}, Reader: "legal"}); err != nil {
		t.Fatalf("the other kinds with an exclusion: %v", err)
	}
	// export takes the same road
	var buf strings.Builder
	m, err := cs.Export(ctx, "org-a", "legal", compliance.Query{Text: "contrato", Reader: "legal", Via: "compliance.export"}, &buf)
	if err != nil {
		t.Fatal(err)
	}
	if m.Counts[compliance.KindConversations] != 4 { // ana, eva, the shared one and the department's: not hans
		t.Fatalf("the export carries %d conversation rows, want 4 (a personal chat the rule closes must not come out)", m.Counts[compliance.KindConversations])
	}

	// 4. a rule removed or changed closes at once: no cache
	if err := cr.Delete(ctx, "org-a", "*"); err != nil {
		t.Fatal(err)
	}
	if got = texts(q); strings.Contains(got, "personal-") {
		t.Fatalf("after removing the rule a personal chat is still readable: %s", got)
	}
	// 5. the database refuses a rule that allows reading without a legal basis
	owner := env.owner(t)
	if _, err := owner.Exec(ctx, `INSERT INTO chat_read_rules (org_id, country, mode, legal_basis) VALUES ('org-a','FR','legal_basis','')`); err == nil {
		t.Fatal("a rule without a legal basis was stored")
	}
	if _, err := owner.Exec(ctx, `INSERT INTO chat_read_rules (org_id, country, mode, legal_basis) VALUES ('org-a','Francia','none','')`); err == nil {
		t.Fatal("a country that is not a code was stored")
	}
	// another organization sees none of it
	if rs, _ := cr.Rules(ctx, "org-b"); len(rs) != 0 {
		t.Fatal("the rules crossed organizations")
	}
}

// Migrations 1301 and 1302 are idempotent and their down scripts run.
func TestChatReadMigrationsIdempotent(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	owner := env.owner(t)
	for _, f := range []string{"migrations/1301_chat_read_policy.sql", "migrations/1302_usage_min_group.sql"} {
		up, err := migrationsFS.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		for i := 0; i < 2; i++ {
			if _, err := owner.Exec(ctx, string(up)); err != nil {
				t.Fatalf("%s: %v", f, err)
			}
		}
	}
	for _, f := range []string{"1302_usage_min_group_down.sql", "1301_chat_read_policy_down.sql"} {
		down, err := os.ReadFile("../../../migrations/down/" + f)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := owner.Exec(ctx, string(down)); err != nil {
			t.Fatalf("%s: %v", f, err)
		}
	}
}
