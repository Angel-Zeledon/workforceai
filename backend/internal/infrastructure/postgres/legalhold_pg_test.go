package postgres

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/compliance"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/governance"
	"aiworkforce/backend/internal/legalhold"
)

// Integration test of migration 880 (TEST_DATABASE_URL, see store_rls_test.go): the holds round trip and stay in
// their organization, retention leaves held people's chats alone, the database refuses deletions under a hold on
// the whole company, and the compliance search finds what it should.
func TestLegalHoldsPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	old := time.Now().UTC().Add(-100 * 24 * time.Hour).Truncate(time.Microsecond)

	for _, c := range []string{"c-ana", "c-luis"} {
		if err := st.CreateConversation(ctx, "org-a", domain.Conversation{ID: c, Title: c, Participants: []string{"user", strings.TrimPrefix(c, "c-")}, LastMessageAt: old}); err != nil {
			t.Fatal(err)
		}
		if err := st.AddMessage(ctx, "org-a", domain.Message{ID: "m-" + c, ConversationID: c, From: "user", To: "assistant", Kind: domain.MsgChat,
			Text: "contrato con Acme " + c, TS: old, AuthorID: strings.TrimPrefix(c, "c-")}); err != nil {
			t.Fatal(err)
		}
	}
	lh := &legalhold.PgStore{DB: st}
	svc := &legalhold.Service{Store: lh, Expand: lh}

	// round trip, isolation, validation of the target
	if _, err := lh.Label(ctx, "org-a", legalhold.ScopePerson, "ana"); err == nil {
		t.Fatal("ana is no member of org-a, but the target was accepted")
	}
	if _, err := lh.Label(ctx, "org-a", legalhold.ScopeDepartment, "nope"); err == nil {
		t.Fatal("an unknown department was accepted")
	}
	_, err := svc.Open(ctx, "org-a", "owner", legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: "ana", Reason: "investigación", Date: old})
	if err != nil {
		t.Fatal(err)
	}
	if got, _ := svc.List(ctx, "org-b", false); len(got) != 0 {
		t.Fatal("org-b sees a hold of org-a")
	}
	if !svc.Covers(ctx, "org-a", "ana") || svc.Covers(ctx, "org-a", "luis") || svc.Covers(ctx, "org-b", "ana") {
		t.Fatal("the hold must cover ana in org-a only")
	}

	// retention: ana's old chat stays, luis's goes
	gs := &governance.PgStore{DB: st}
	keep := []string{"ana"}
	n, convs, err := gs.PurgeChats(ctx, "org-a", time.Now().Add(-30*24*time.Hour), 100, keep)
	if err != nil || n != 1 || convs != 1 {
		t.Fatalf("purge = %d messages %d conversations, %v (only luis's chat may go)", n, convs, err)
	}
	if left, _, _ := gs.CountChats(ctx, "org-a", time.Now().Add(-30*24*time.Hour), keep); left != 0 {
		t.Fatalf("count under the hold = %d", left)
	}
	if held, err := st.ChatTouches(ctx, "org-a", "c-ana", []string{"ana"}); err != nil || !held {
		t.Fatalf("ChatTouches = %v %v", held, err)
	}
	if held, _ := st.ChatTouches(ctx, "org-a", "c-ana", []string{"luis"}); held {
		t.Fatal("ChatTouches matched somebody else")
	}

	// compliance search by person and text
	cs := &compliance.Service{Source: &compliance.PgSource{DB: st}, Expand: lh}
	sum, err := cs.Search(ctx, "org-a", compliance.Query{Person: "ana", Text: "ACME"})
	if err != nil || sum.Counts[compliance.KindConversations] != 1 {
		t.Fatalf("search = %+v %v", sum, err)
	}
	if sum, _ = cs.Search(ctx, "org-a", compliance.Query{Person: "luis"}); sum.Counts[compliance.KindConversations] != 0 {
		t.Fatalf("luis's chat was purged: %+v", sum.Counts)
	}
	if sum, _ = cs.Search(ctx, "org-b", compliance.Query{}); sum.Counts[compliance.KindConversations] != 0 {
		t.Fatal("org-b reads org-a")
	}
	to := time.Now().Add(-110 * 24 * time.Hour)
	if sum, _ = cs.Search(ctx, "org-a", compliance.Query{To: &to}); sum.Counts[compliance.KindConversations] != 0 {
		t.Fatalf("date filter ignored: %+v", sum.Counts)
	}

	// a hold on the whole company: even a plain DELETE of work data is refused by the database
	if _, err := svc.Open(ctx, "org-a", "owner", legalhold.OpenInput{Scope: legalhold.ScopeOrg, Reason: "orden judicial"}); err != nil {
		t.Fatal(err)
	}
	for _, q := range []string{`DELETE FROM messages WHERE org_id='org-a'`, `DELETE FROM conversations WHERE org_id='org-a'`} {
		err := st.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error { _, err := tx.Exec(ctx, q); return err })
		if err == nil || !strings.Contains(err.Error(), "legal_hold") {
			t.Errorf("%s under a company hold: %v", q, err)
		}
	}
	if err := st.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error { _, err := tx.Exec(ctx, `DELETE FROM messages WHERE org_id='org-b'`); return err }); err != nil {
		t.Errorf("another organization must be free: %v", err)
	}
	// the hold is closed by hand and then deletions work again
	hs, _ := svc.List(ctx, "org-a", true)
	for _, x := range hs {
		if err := svc.CloseHold(ctx, "org-a", x.ID, "owner", "fin"); err != nil {
			t.Fatal(err)
		}
	}
	if svc.AnyActive(ctx, "org-a") {
		t.Fatal("still held after closing")
	}
	if err := st.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error { _, err := tx.Exec(ctx, `DELETE FROM messages WHERE org_id='org-a'`); return err }); err != nil {
		t.Errorf("deleting after the close: %v", err)
	}
	// closed holds stay as the record and the application role cannot delete them
	if all, _ := svc.List(ctx, "org-a", false); len(all) != 2 {
		t.Fatalf("records = %d", len(all))
	}
	if err := st.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error { _, err := tx.Exec(ctx, `DELETE FROM legal_holds`); return err }); err == nil {
		t.Error("the application role deleted a legal hold")
	}

	// delegates
	if err := lh.SetDelegates(ctx, "org-a", []string{"ana", "luis"}, "owner"); err != nil {
		t.Fatal(err)
	}
	if ids, _ := lh.Delegates(ctx, "org-a"); len(ids) != 2 {
		t.Fatalf("delegates = %v", ids)
	}
	if ids, _ := lh.Delegates(ctx, "org-b"); len(ids) != 0 {
		t.Fatal("delegates leak across organizations")
	}
}
