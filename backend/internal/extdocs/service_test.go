package extdocs

import (
	"bytes"
	"context"
	"errors"
	"log/slog"
	"strings"
	"testing"
	"time"
)

type world struct {
	t      *testing.T
	f      *fakeGraph
	st     *MemStore
	svc    *Service
	now    time.Time
	emails map[string]string
}

// newWorld connects a company to a fake Microsoft 365 with three documents:
//
//	plan    (Finanzas group)         "presupuesto anual de finanzas"
//	secreto (only Beto)              "salario del director confidencial"
//	manual  (the whole organization) "manual de vacaciones"
func newWorld(t *testing.T) *world {
	f := newFakeGraph(t)
	f.content["plan"] = "El presupuesto anual de finanzas se aprueba en enero.\n"
	f.content["secreto"] = "El salario del director es confidencial.\n"
	f.content["manual"] = "El manual de vacaciones explica los dias libres.\n"
	f.setDelta("", `{"value":[`+gItem("plan", "c1")+`],"@odata.nextLink":"BASE/drives/d1/root/delta?token=&page=1"}`,
		`{"value":[`+gItem("secreto", "c1")+`,`+gItem("manual", "c1")+`],"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r2"}`)
	f.setPerms("plan", list(gGroup("G-fin")))
	f.setPerms("secreto", list(gUser("beto@contoso.com")))
	f.setPerms("manual", list(gOrgLink))
	f.users["ana@contoso.com"] = `{"id":"U1","mail":"ana@contoso.com","userPrincipalName":"ana@contoso.com","userType":"Member"}`
	f.groups["U1"] = `[{"id":"G-fin"}]`
	f.users["beto@contoso.com"] = `{"id":"U2","mail":"beto@contoso.com","userPrincipalName":"beto@contoso.com","userType":"Member"}`
	f.groups["U2"] = `[]`

	w := &world{t: t, f: f, st: NewMemStore(), now: time.Date(2026, 12, 8, 9, 0, 0, 0, time.UTC),
		emails: map[string]string{"u-ana": "ana@contoso.com", "u-beto": "beto@contoso.com", "u-ghost": "ghost@contoso.com", "u-none": ""}}
	w.svc = New(ServiceConfig{
		Store: w.st,
		Factory: func(_ Connection, sec Secret) (Connector, error) {
			g := f.connector()
			g.ClientSecret = sec.ClientSecret // the secret that was saved, not the fake's current one
			return g, nil
		},
		Seal: func(_ context.Context, org, p string, plain []byte) ([]byte, error) {
			return append([]byte("sealed:"+org+p+":"), plain...), nil
		},
		Unseal: func(_ context.Context, org, p string, sealed []byte) ([]byte, error) {
			return bytes.TrimPrefix(sealed, []byte("sealed:"+org+p+":")), nil
		},
		PersonEmail: func(_ context.Context, _, id string) (string, error) { return w.emails[id], nil },
		Now:         func() time.Time { return w.now },
		Log:         slog.New(slog.NewTextHandler(&bytes.Buffer{}, nil)),
	})
	return w
}

func (w *world) connect() {
	w.t.Helper()
	err := w.svc.Connect(context.Background(), "org1", "admin", M365, Config{TenantID: "tenant", ClientID: "app"}, Secret{ClientSecret: "s3cret"})
	if err != nil {
		w.t.Fatal(err)
	}
	w.svc.Wait() // the first round runs in the background
}

func (w *world) names(person, query string) []string {
	w.t.Helper()
	hits, err := w.svc.Search(context.Background(), "org1", SearchQuery{Person: person, Query: query, Limit: 10})
	if err != nil {
		w.t.Fatal(err)
	}
	var out []string
	for _, h := range hits {
		out = append(out, h.Name)
	}
	return out
}

func has(list []string, name string) bool {
	for _, n := range list {
		if n == name {
			return true
		}
	}
	return false
}

func TestConnectChecksTheCredentialsBeforeSavingAnything(t *testing.T) {
	w := newWorld(t)
	if err := w.svc.Connect(context.Background(), "org1", "admin", M365, Config{TenantID: "tenant", ClientID: "app"}, Secret{ClientSecret: "wrong"}); !errors.Is(err, ErrAuth) {
		t.Fatalf("a wrong secret is refused: %v", err)
	}
	if _, err := w.st.Connection(context.Background(), "org1", M365); !errors.Is(err, ErrNotFound) {
		t.Fatalf("nothing is saved when the credentials fail")
	}
	if err := w.svc.Connect(context.Background(), "org1", "admin", M365, Config{ClientID: "app"}, Secret{ClientSecret: "x"}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a missing tenant is invalid: %v", err)
	}
	if err := w.svc.Connect(context.Background(), "org1", "admin", M365, Config{TenantID: "tenant", ClientID: "app"}, Secret{}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("with nothing saved yet, a secret is needed: %v", err)
	}
}

func TestTheSecretIsSealedAndNeverInTheStatus(t *testing.T) {
	w := newWorld(t)
	w.connect()
	c, err := w.st.Connection(context.Background(), "org1", M365)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.HasPrefix(c.Sealed, []byte("sealed:")) {
		t.Fatalf("the secret goes through the vault: %q", c.Sealed)
	}
	sts, _ := w.svc.Statuses(context.Background(), "org1")
	if len(sts) != 2 || !sts[0].Connected || sts[1].Connected || sts[0].Provider != M365 {
		t.Fatalf("statuses: %+v", sts)
	}
	if sts[0].Indexed != 3 || sts[0].LastSync == nil || sts[0].LastError != "" {
		t.Fatalf("after the first round: %+v", sts[0])
	}
}

func TestFirstRoundPagesThroughTheDelta(t *testing.T) {
	w := newWorld(t)
	w.connect()
	st, _ := w.st.Stats(context.Background(), "org1", M365)
	if st.Indexed != 3 {
		t.Fatalf("three documents on two pages: %+v", st)
	}
	cur, _ := w.st.Cursor(context.Background(), "org1", M365, "d1")
	if !strings.Contains(cur, "token=r2") {
		t.Fatalf("the cursor to resume from is kept: %q", cur)
	}
}

func TestAPersonFindsOnlyWhatTheyCanReadAtTheSource(t *testing.T) {
	w := newWorld(t)
	w.connect()
	ana := w.names("u-ana", "presupuesto salario vacaciones")
	if !has(ana, "plan.txt") || !has(ana, "manual.txt") || has(ana, "secreto.txt") {
		t.Fatalf("Ana reads the plan (her group) and the manual (organization), not Beto's: %v", ana)
	}
	beto := w.names("u-beto", "presupuesto salario vacaciones")
	if has(beto, "plan.txt") || !has(beto, "secreto.txt") || !has(beto, "manual.txt") {
		t.Fatalf("Beto: %v", beto)
	}
	// the passage of a document nobody lets Ana read is never even a candidate: searching for its exact words finds nothing
	if got := w.names("u-ana", "salario director confidencial"); has(got, "secreto.txt") {
		t.Fatalf("leak: %v", got)
	}
	hits, _ := w.svc.Search(context.Background(), "org1", SearchQuery{Person: "u-ana", Query: "presupuesto", Limit: 3})
	if len(hits) == 0 || hits[0].Link != "https://contoso.sharepoint.com/plan" || !strings.Contains(hits[0].Snippet, "«") {
		t.Fatalf("a result carries the link to the original and a snippet: %+v", hits)
	}
}

func TestFailsClosedWithoutAnIdentity(t *testing.T) {
	w := newWorld(t)
	w.connect()
	for _, p := range []string{"u-ghost", "u-none", "u-unknown"} { // not in the directory, no address, not a person we know
		if got := w.names(p, "presupuesto vacaciones"); len(got) != 0 {
			t.Fatalf("%s must get nothing: %v", p, got)
		}
	}
	w.f.mu.Lock()
	delete(w.f.users, "ana@contoso.com")
	w.f.mu.Unlock()
	w.svc.idents = map[string]cachedIdentity{}
	if got := w.names("u-ana", "vacaciones"); len(got) != 0 {
		t.Fatalf("when the source cannot say who Ana is, nothing is shown: %v", got)
	}
}

func TestGroupsAreFetchedLiveNotFromTheIndex(t *testing.T) {
	w := newWorld(t)
	w.connect()
	if !has(w.names("u-ana", "presupuesto"), "plan.txt") {
		t.Fatal("setup")
	}
	// Ana leaves the Finanzas group: after the identity memory expires she loses the document with no new sync
	w.f.mu.Lock()
	w.f.groups["U1"] = `[]`
	w.f.mu.Unlock()
	w.now = w.now.Add(2 * time.Minute)
	if got := w.names("u-ana", "presupuesto"); has(got, "plan.txt") {
		t.Fatalf("her groups are read from the source on every search (memory of 60 s): %v", got)
	}
}

func TestLiveRecheckDropsADocumentUnsharedSinceTheLastSync(t *testing.T) {
	w := newWorld(t)
	w.connect()
	if !has(w.names("u-ana", "presupuesto"), "plan.txt") {
		t.Fatal("setup")
	}
	w.f.setPerms("plan", list(gGroup("G-legal"))) // unshared at the source; the index does not know yet
	if got := w.names("u-ana", "presupuesto"); has(got, "plan.txt") {
		t.Fatalf("the best results are asked about again at the source: %v", got)
	}
	d, _ := w.st.Doc(context.Background(), "org1", M365, "d1:plan")
	if !Overlaps(d.Readers, []string{"group:g-legal"}) {
		t.Fatalf("and the index learns the new readers: %v", d.Readers)
	}
}

func TestLiveRecheckTidiesADocumentDeletedAtTheSource(t *testing.T) {
	w := newWorld(t)
	w.connect()
	w.f.remove("plan")
	if got := w.names("u-ana", "presupuesto"); has(got, "plan.txt") {
		t.Fatalf("a deleted document is not shown: %v", got)
	}
	if _, err := w.st.Doc(context.Background(), "org1", M365, "d1:plan"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("and it leaves the index")
	}
}

func TestPermissionChangeInTheDeltaTakesEffectWithoutReadingTheTextAgain(t *testing.T) {
	w := newWorld(t)
	w.connect()
	before := w.f.ContentCalls["plan"]
	// round 2: Graph reports the plan again (its sharing changed, same cTag): now only Beto may read it
	w.f.setPerms("plan", list(gUser("beto@contoso.com")))
	w.f.setDelta("r2", `{"value":[`+gItem("plan", "c1")+`],"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r3"}`)
	if err := w.svc.SyncOnce(context.Background(), "org1", M365); err != nil {
		t.Fatal(err)
	}
	if got := w.names("u-ana", "presupuesto"); has(got, "plan.txt") {
		t.Fatalf("Ana lost it: %v", got)
	}
	if got := w.names("u-beto", "presupuesto"); !has(got, "plan.txt") {
		t.Fatalf("Beto gained it: %v", got)
	}
	if w.f.ContentCalls["plan"] != before {
		t.Fatalf("only the permissions were read again, not the text (%d -> %d)", before, w.f.ContentCalls["plan"])
	}
}

func TestContentChangeIsIndexedAgain(t *testing.T) {
	w := newWorld(t)
	w.connect()
	w.f.mu.Lock()
	w.f.content["plan"] = "Ahora habla de la auditoria externa trimestral.\n"
	w.f.mu.Unlock()
	w.f.setDelta("r2", `{"value":[`+gItem("plan", "c2")+`],"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r3"}`)
	if err := w.svc.SyncOnce(context.Background(), "org1", M365); err != nil {
		t.Fatal(err)
	}
	if got := w.names("u-ana", "auditoria"); !has(got, "plan.txt") {
		t.Fatalf("new text is found: %v", got)
	}
	if got := w.names("u-ana", "enero"); has(got, "plan.txt") {
		t.Fatalf("old text is gone: %v", got)
	}
}

func TestDeletionsPropagateAndAFolderTakesItsChildren(t *testing.T) {
	w := newWorld(t)
	w.f.content["hijo"] = "Un documento hijo sobre contratos.\n"
	w.f.setDelta("", `{"value":[`+gItem("plan", "c1")+`,`+strings.Replace(gItem("hijo", "c1"), `"parentReference":{"id":"root"}`, `"parentReference":{"id":"carpeta"}`, 1)+`],`+
		`"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r2"}`)
	w.f.setPerms("hijo", list(gOrgLink))
	w.connect()
	if got := w.names("u-ana", "contratos"); !has(got, "hijo.txt") {
		t.Fatalf("setup: %v", got)
	}
	// a file is deleted, and a folder is deleted (Graph reports only the folder)
	w.f.setDelta("r2", `{"value":[{"id":"plan","deleted":{"state":"deleted"},"parentReference":{"id":"root"}},{"id":"carpeta","deleted":{"state":"deleted"},"parentReference":{"id":"root"}}],`+
		`"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r3"}`)
	if err := w.svc.SyncOnce(context.Background(), "org1", M365); err != nil {
		t.Fatal(err)
	}
	st, _ := w.st.Stats(context.Background(), "org1", M365)
	if st.Indexed != 0 {
		t.Fatalf("both are gone from the index: %+v", st)
	}
}

func TestSensitivityLabelKeepsADocumentOutWithNoTextUntilAllowed(t *testing.T) {
	w := newWorld(t)
	w.f.mu.Lock()
	w.f.labels["secreto"] = `[{"sensitivityLabelId":"LBL-HR"}]`
	w.f.perms["secreto"] = list(gOrgLink) // everybody could open it: only the label keeps it out
	w.f.mu.Unlock()
	w.connect()
	ctx := context.Background()
	d, err := w.st.Doc(ctx, "org1", M365, "d1:secreto")
	if err != nil || d.Status != StatusLabel {
		t.Fatalf("excluded: %+v %v", d, err)
	}
	if _, _, err := w.st.Passage(ctx, "org1", M365, "d1:secreto", 0); !errors.Is(err, ErrNotFound) {
		t.Fatalf("no text is indexed for a labelled document")
	}
	if w.f.ContentCalls["secreto"] != 0 {
		t.Fatalf("its content was never even downloaded")
	}
	if got := w.names("u-ana", "salario"); has(got, "secreto.txt") {
		t.Fatalf("excluded: %v", got)
	}
	sts, _ := w.svc.Statuses(ctx, "org1")
	if sts[0].Excluded != 1 || len(sts[0].Labels) != 1 || sts[0].Labels[0].ID != "lbl-hr" || sts[0].Labels[0].Allowed {
		t.Fatalf("the screen can say what was left out and why: %+v", sts[0])
	}

	if err := w.svc.SetAllowedLabels(ctx, "org1", "admin", M365, []string{"LBL-HR"}); err != nil {
		t.Fatal(err)
	}
	w.svc.Wait()
	if got := w.names("u-ana", "salario"); !has(got, "secreto.txt") {
		t.Fatalf("allowed: the label's documents are indexed: %v", got)
	}
	// and taking the permission away purges the text at once
	if err := w.svc.SetAllowedLabels(ctx, "org1", "admin", M365, nil); err != nil {
		t.Fatal(err)
	}
	w.svc.Wait()
	if _, _, err := w.st.Passage(ctx, "org1", M365, "d1:secreto", 0); !errors.Is(err, ErrNotFound) {
		t.Fatalf("the text is dropped again")
	}
	if got := w.names("u-ana", "salario"); has(got, "secreto.txt") {
		t.Fatalf("out again: %v", got)
	}
}

func TestAScheduledRunSeesOnlyTheDepartmentGroupAndTheWholeOrganization(t *testing.T) {
	w := newWorld(t)
	w.connect()
	ctx := context.Background()
	hits, _ := w.svc.Search(ctx, "org1", SearchQuery{Query: "presupuesto salario vacaciones", Limit: 10})
	if len(hits) != 1 || hits[0].Name != "manual.txt" {
		t.Fatalf("with nobody to work for: only what the whole organization may read: %+v", hits)
	}
	if err := w.svc.SetOfficeGroups(ctx, "org1", "admin", M365, "finanzas", []string{"G-FIN"}); err != nil {
		t.Fatal(err)
	}
	hits, _ = w.svc.Search(ctx, "org1", SearchQuery{Office: "finanzas", Query: "presupuesto salario vacaciones", Limit: 10})
	names := []string{}
	for _, h := range hits {
		names = append(names, h.Name)
	}
	if !has(names, "plan.txt") || !has(names, "manual.txt") || has(names, "secreto.txt") {
		t.Fatalf("the department's group opens the plan, never Beto's private file: %v", names)
	}
	hits, _ = w.svc.Search(ctx, "org1", SearchQuery{Office: "ventas", Query: "presupuesto", Limit: 10})
	if len(hits) != 0 {
		t.Fatalf("another department has no group: %+v", hits)
	}
}

func TestStaleReadersAreRefreshedFromTheSource(t *testing.T) {
	w := newWorld(t)
	w.connect()
	w.f.setPerms("plan", list(gGroup("G-legal"))) // changed without any delta
	w.now = w.now.Add(7 * time.Hour)              // beyond PermsMaxAge
	w.f.setDelta("r2", `{"value":[],"@odata.deltaLink":"BASE/drives/d1/root/delta?token=r3"}`)
	if err := w.svc.SyncOnce(context.Background(), "org1", M365); err != nil {
		t.Fatal(err)
	}
	d, _ := w.st.Doc(context.Background(), "org1", M365, "d1:plan")
	if !Overlaps(d.Readers, []string{"group:g-legal"}) || Overlaps(d.Readers, []string{"group:g-fin"}) {
		t.Fatalf("readers refreshed: %v", d.Readers)
	}
}

func TestAnExpiredDeltaStartsTheRoundOver(t *testing.T) {
	w := newWorld(t)
	w.connect()
	w.f.setDelta("r2") // the source no longer knows token r2: 410 Gone
	delete(w.f.deltas, "r2")
	if err := w.svc.SyncOnce(context.Background(), "org1", M365); err != nil {
		t.Fatalf("a forgotten cursor is not an error, the round restarts: %v", err)
	}
	if st, _ := w.st.Stats(context.Background(), "org1", M365); st.Indexed != 3 {
		t.Fatalf("%+v", st)
	}
}

func TestADeadSourceIsReportedAsACodeNotAsProviderText(t *testing.T) {
	w := newWorld(t)
	w.connect()
	w.f.Secret = "rotated" // the administrator rotated the secret: ours no longer works
	w.svc.forget("org1", M365)
	if err := w.svc.SyncOnce(context.Background(), "org1", M365); !errors.Is(err, ErrAuth) {
		t.Fatalf("%v", err)
	}
	c, _ := w.st.Connection(context.Background(), "org1", M365)
	if c.LastError != "auth_failed" {
		t.Fatalf("a stable code for the screen: %q", c.LastError)
	}
}

func TestDisconnectErasesTheIndex(t *testing.T) {
	w := newWorld(t)
	w.connect()
	if err := w.svc.Disconnect(context.Background(), "org1", "admin", M365); err != nil {
		t.Fatal(err)
	}
	if got := w.names("u-ana", "vacaciones"); len(got) != 0 {
		t.Fatalf("%v", got)
	}
	if st, _ := w.st.Stats(context.Background(), "org1", M365); st.Indexed != 0 {
		t.Fatalf("%+v", st)
	}
}

func TestOneCompanyNeverSeesAnothers(t *testing.T) {
	w := newWorld(t)
	w.connect()
	hits, _ := w.svc.Search(context.Background(), "org2", SearchQuery{Person: "u-ana", Query: "vacaciones", Limit: 5})
	if len(hits) != 0 {
		t.Fatalf("%+v", hits)
	}
}

func TestListForShowsWhatThePersonCanOpen(t *testing.T) {
	w := newWorld(t)
	w.connect()
	hits, err := w.svc.ListFor(context.Background(), "org1", "u-ana", "", 10)
	if err != nil || len(hits) != 2 {
		t.Fatalf("Ana opens two of the three: %+v %v", hits, err)
	}
	if hits, _ := w.svc.ListFor(context.Background(), "org1", "", "", 10); len(hits) != 0 {
		t.Fatalf("no person, no list")
	}
}
