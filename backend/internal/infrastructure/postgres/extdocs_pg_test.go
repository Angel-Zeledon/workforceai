package postgres

import (
	"context"
	"errors"
	"os"
	"slices"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/extdocs"
)

// Migration 1070 and the Postgres store of the documents read from Microsoft 365 and Google Drive: the migration can
// run twice, a search never returns a passage of a document none of whose readers is the asker, a document left out
// by a label keeps no text, a company never sees another's rows, and disconnecting erases everything (needs TEST_DATABASE_URL).
func TestExtDocsStore(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")

	admin, err := pgx.Connect(ctx, env.rawURL)
	if err != nil {
		t.Fatal(err)
	}
	defer admin.Close(ctx)
	sql, err := os.ReadFile("migrations/1070_extdocs.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, string(sql)); err != nil { // already applied by Open: running it again changes nothing
		t.Fatalf("second run: %v", err)
	}

	st := &extdocs.PgStore{DB: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)

	if _, err := st.Connection(ctx, "org-a", extdocs.M365); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("no connection yet: %v", err)
	}
	c := extdocs.Connection{Org: "org-a", Provider: extdocs.M365, Config: extdocs.Config{TenantID: "t1", ClientID: "app", SiteIDs: []string{"s1"}},
		Sealed: []byte("sealed-bytes"), AllowedLabels: []string{"lbl-a"}, ConnectedBy: "admin"}
	if err := st.SaveConnection(ctx, c); err != nil {
		t.Fatal(err)
	}
	got, err := st.Connection(ctx, "org-a", extdocs.M365)
	if err != nil || got.Config.TenantID != "t1" || !slices.Equal(got.Config.SiteIDs, []string{"s1"}) || string(got.Sealed) != "sealed-bytes" || !slices.Equal(got.AllowedLabels, []string{"lbl-a"}) {
		t.Fatalf("connection round trip: %+v %v", got, err)
	}
	if err := st.SetSyncResult(ctx, "org-a", extdocs.M365, now, "auth_failed"); err != nil {
		t.Fatal(err)
	}
	if got, _ = st.Connection(ctx, "org-a", extdocs.M365); got.LastError != "auth_failed" || !got.LastSync.IsZero() {
		t.Fatalf("a failed round leaves the last good time: %+v", got)
	}
	if err := st.SetSyncResult(ctx, "org-a", extdocs.M365, now, ""); err != nil {
		t.Fatal(err)
	}
	if got, _ = st.Connection(ctx, "org-a", extdocs.M365); got.LastError != "" || !got.LastSync.Equal(now) {
		t.Fatalf("a good round: %+v", got)
	}
	if cs, _ := st.Connections(ctx, "org-b"); len(cs) != 0 {
		t.Fatalf("another company sees nothing: %+v", cs)
	}

	if err := st.SetCursor(ctx, "org-a", extdocs.M365, "d1", "https://graph/delta?token=1"); err != nil {
		t.Fatal(err)
	}
	if err := st.SetCursor(ctx, "org-a", extdocs.M365, "d1", "https://graph/delta?token=2"); err != nil {
		t.Fatal(err)
	}
	if cur, _ := st.Cursor(ctx, "org-a", extdocs.M365, "d1"); cur != "https://graph/delta?token=2" {
		t.Fatalf("cursor: %q", cur)
	}

	mk := func(id, name string, readers []string, labels []string, status string) extdocs.Document {
		return extdocs.Document{Org: "org-a", Provider: extdocs.M365, ID: id, Scope: "d1", ParentID: "root", Name: name, Link: "https://x/" + id, Modified: now,
			Status: status, Labels: labels, Readers: readers, PermsCheckedAt: now, IndexedAt: now}
	}
	plan := mk("d1:plan", "plan.txt", []string{"group:g-fin"}, nil, extdocs.StatusIndexed)
	pass := []extdocs.Passage{{Idx: 0, Text: "El presupuesto anual se aprueba en enero.", Vec: []float32{1, 0}, Model: "m"}, {Idx: 1, Text: "Otra parte sin relacion.", Model: "m", Vec: []float32{0, 1}}}
	if err := st.PutDoc(ctx, plan, pass); err != nil {
		t.Fatal(err)
	}
	secret := mk("d1:sec", "salarios.txt", []string{"user:beto@x.com"}, nil, extdocs.StatusIndexed)
	if err := st.PutDoc(ctx, secret, []extdocs.Passage{{Idx: 0, Text: "El presupuesto de salarios es confidencial."}}); err != nil {
		t.Fatal(err)
	}
	labelled := mk("d1:lbl", "etiquetado.txt", []string{"org"}, []string{"lbl-hr"}, extdocs.StatusLabel)
	if err := st.PutDoc(ctx, labelled, []extdocs.Passage{}); err != nil {
		t.Fatal(err)
	}

	ana := []string{"user:ana@x.com", "group:g-fin", "org"}
	found, err := st.Keyword(ctx, "org-a", extdocs.M365, ana, "presupuesto Enero", 10)
	if err != nil || len(found) != 1 || found[0].DocID != "d1:plan" || found[0].Idx != 0 {
		t.Fatalf("Ana finds the plan (accents and case do not matter) and not Beto's file: %+v %v", found, err)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, []string{"user:beto@x.com"}, "presupuesto", 10); len(found) != 1 || found[0].DocID != "d1:sec" {
		t.Fatalf("Beto: %+v", found)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, nil, "presupuesto", 10); len(found) != 0 {
		t.Fatalf("nobody, nothing: %+v", found)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, ana, "etiquetado", 10); len(found) != 0 {
		t.Fatalf("a labelled document is never found: %+v", found)
	}
	if found, _ = st.Keyword(ctx, "org-b", extdocs.M365, ana, "presupuesto", 10); len(found) != 0 {
		t.Fatalf("another company: %+v", found)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, ana, "de la el", 10); len(found) != 0 {
		t.Fatalf("a question of stop words matches nothing: %+v", found)
	}
	cands, err := st.Candidates(ctx, "org-a", extdocs.M365, ana, "m", 100)
	if err != nil || len(cands) != 2 || cands[0].Vec[0] != 1 {
		t.Fatalf("candidates with their vectors, only readable ones: %+v %v", cands, err)
	}
	if cands, _ = st.Candidates(ctx, "org-a", extdocs.M365, ana, "other-model", 100); len(cands) != 0 {
		t.Fatalf("only the current model: %+v", cands)
	}
	if _, _, err := st.Passage(ctx, "org-a", extdocs.M365, "d1:lbl", 0); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("a labelled document keeps no text: %v", err)
	}
	if d, p, err := st.Passage(ctx, "org-a", extdocs.M365, "d1:plan", 0); err != nil || d.Name != "plan.txt" || p.Text == "" {
		t.Fatalf("passage: %+v %+v %v", d, p, err)
	}
	if docs, _ := st.List(ctx, "org-a", extdocs.M365, ana, 10); len(docs) != 1 || docs[0].ID != "d1:plan" {
		t.Fatalf("the list holds what Ana can open that is indexed: %+v", docs)
	}
	stats, _ := st.Stats(ctx, "org-a", extdocs.M365)
	if stats.Indexed != 2 || stats.Excluded != 1 || stats.Labels["lbl-hr"] != 1 {
		t.Fatalf("stats: %+v", stats)
	}

	// permissions change without touching the text
	if err := st.SetReaders(ctx, "org-a", extdocs.M365, "d1:plan", []string{"group:g-legal"}, now.Add(time.Hour)); err != nil {
		t.Fatal(err)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, ana, "enero", 10); len(found) != 0 {
		t.Fatalf("Ana lost it: %+v", found)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, []string{"group:g-legal"}, "enero", 10); len(found) != 1 {
		t.Fatalf("and the text was kept: %+v", found)
	}
	// a document written again with nil passages keeps its text; an empty slice drops it
	plan.Readers = []string{"group:g-fin"}
	if err := st.PutDoc(ctx, plan, nil); err != nil {
		t.Fatal(err)
	}
	if found, _ = st.Keyword(ctx, "org-a", extdocs.M365, ana, "enero", 10); len(found) != 1 {
		t.Fatalf("nil keeps the passages: %+v", found)
	}
	stale, _ := st.StaleReaders(ctx, "org-a", extdocs.M365, now.Add(30*time.Minute), 10)
	if len(stale) != 3 {
		t.Fatalf("documents whose readers were read before the cutoff: %+v", stale)
	}
	if wl, _ := st.WithLabels(ctx, "org-a", extdocs.M365); len(wl) != 1 || wl[0].ID != "d1:lbl" {
		t.Fatalf("labelled: %+v", wl)
	}

	// folder tree
	child := mk("d1:kid", "hijo.txt", []string{"org"}, nil, extdocs.StatusIndexed)
	child.ParentID = "d1:folder"
	if err := st.PutDoc(ctx, child, []extdocs.Passage{{Idx: 0, Text: "hijo"}}); err != nil {
		t.Fatal(err)
	}
	if kids, _ := st.Children(ctx, "org-a", extdocs.M365, "d1:folder"); !slices.Equal(kids, []string{"d1:kid"}) {
		t.Fatalf("children: %v", kids)
	}
	if err := st.DeleteDoc(ctx, "org-a", extdocs.M365, "d1:kid"); err != nil {
		t.Fatal(err)
	}
	if _, err := st.Doc(ctx, "org-a", extdocs.M365, "d1:kid"); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatalf("deleted: %v", err)
	}

	if err := st.SetOfficeGroups(ctx, "org-a", extdocs.M365, "finanzas", []string{"g-fin", "g-conta"}); err != nil {
		t.Fatal(err)
	}
	if gs, _ := st.OfficeGroups(ctx, "org-a", extdocs.M365, "finanzas"); !slices.Equal(gs, []string{"g-conta", "g-fin"}) {
		t.Fatalf("office groups: %v", gs)
	}
	if gs, _ := st.OfficeGroups(ctx, "org-b", extdocs.M365, "finanzas"); len(gs) != 0 {
		t.Fatalf("another company: %v", gs)
	}

	// the real guard against another company: a raw read inside org-b's transaction sees none of org-a's rows
	if err := env.Store.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error {
		var n int
		if err := tx.QueryRow(ctx, `SELECT (SELECT count(*) FROM extdocs_documents) + (SELECT count(*) FROM extdocs_passages) + (SELECT count(*) FROM extdocs_connections)`).Scan(&n); err != nil {
			return err
		}
		if n != 0 {
			t.Errorf("row level security lets org-b read %d rows of org-a", n)
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}

	if err := st.DeleteConnection(ctx, "org-a", extdocs.M365); err != nil {
		t.Fatal(err)
	}
	if _, err := st.Connection(ctx, "org-a", extdocs.M365); !errors.Is(err, extdocs.ErrNotFound) {
		t.Fatal("connection erased")
	}
	if err := env.Store.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error {
		var n int
		if err := tx.QueryRow(ctx, `SELECT (SELECT count(*) FROM extdocs_documents) + (SELECT count(*) FROM extdocs_passages) + (SELECT count(*) FROM extdocs_cursors) + (SELECT count(*) FROM extdocs_office_groups)`).Scan(&n); err != nil {
			return err
		}
		if n != 0 {
			t.Errorf("disconnecting leaves %d rows", n)
		}
		return nil
	}); err != nil {
		t.Fatal(err)
	}

	// the rollback removes every table and the migration can be applied again
	down, err := os.ReadFile("../../../migrations/down/1070_extdocs_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
	var left int
	if err := admin.QueryRow(ctx, `SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'extdocs_%' AND table_name NOT IN ('extdocs_user_conns', 'extdocs_oauth_state') AND table_schema=current_schema()`).Scan(&left); err != nil || left != 0 {
		t.Fatalf("down leaves %d tables (%v)", left, err)
	}
	if _, err := admin.Exec(ctx, string(sql)); err != nil {
		t.Fatalf("up again: %v", err)
	}
}
