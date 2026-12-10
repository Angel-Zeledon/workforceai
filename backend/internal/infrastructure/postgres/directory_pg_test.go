package postgres

import (
	"context"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/accessreview"
	"aiworkforce/backend/internal/directory"
)

// Integration tests of migrations 1230 and 1231 (TEST_DATABASE_URL, see store_rls_test.go).

func TestDirectoryPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.Directory()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	if s, err := st.GetSettings(ctx, "org-a"); err != nil || s.DepartmentClaim != "" {
		t.Fatalf("empty settings = %+v %v", s, err)
	}
	if err := st.PutSettings(ctx, "org-a", directory.Settings{DepartmentClaim: "department", ManagerClaim: "manager", UpdatedBy: "u1", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if s, _ := st.GetSettings(ctx, "org-a"); s.DepartmentClaim != "department" || s.ManagerClaim != "manager" || !s.UpdatedAt.Equal(now) {
		t.Fatalf("settings = %+v", s)
	}
	if s, _ := st.GetSettings(ctx, "org-b"); s.DepartmentClaim != "" {
		t.Fatal("another organization saw the settings")
	}

	mp := directory.Mapping{Key: "cuentas por pagar", Label: "Cuentas por Pagar", OfficeID: "d-cxp", UpdatedBy: "u1", UpdatedAt: now}
	if err := st.PutMapping(ctx, "org-a", mp); err != nil {
		t.Fatal(err)
	}
	if got, ok, err := st.GetMapping(ctx, "org-a", mp.Key); err != nil || !ok || got.OfficeID != "d-cxp" || got.Ignored {
		t.Fatalf("mapping = %+v %v %v", got, ok, err)
	}
	if _, ok, _ := st.GetMapping(ctx, "org-b", mp.Key); ok {
		t.Fatal("another organization saw the mapping")
	}
	// the database refuses a mapping that neither points anywhere nor is ignored
	if err := st.PutMapping(ctx, "org-a", directory.Mapping{Key: "x", Label: "x", UpdatedAt: now}); err == nil {
		t.Fatal("an empty mapping was accepted")
	}
	if err := st.PutMapping(ctx, "org-a", directory.Mapping{Key: "legal", Label: "Legal", Ignored: true, UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if ms, _ := st.ListMappings(ctx, "org-a"); len(ms) != 2 || ms[0].Key != "cuentas por pagar" {
		t.Fatalf("mappings = %+v", ms)
	}
	if err := st.DeleteMapping(ctx, "org-a", "legal"); err != nil {
		t.Fatal(err)
	}

	p := directory.Person{UserID: "u-eva", Source: "scim", Department: "Cuentas por Pagar", DeptKey: "cuentas por pagar", OfficeID: "d-cxp", ManagerRef: "ext-1", UpdatedAt: now}
	if err := st.PutPerson(ctx, "org-a", p); err != nil {
		t.Fatal(err)
	}
	if err := st.PutPerson(ctx, "org-a", directory.Person{UserID: "u-max", Source: "sso", DeptKey: "x", Review: true, ManagerUserID: "u-eva", ManagerRef: "u-eva", UpdatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if w, _ := st.Waiting(ctx, "org-a"); len(w) != 1 || w[0].UserID != "u-eva" {
		t.Fatalf("waiting = %+v", w)
	}
	if got, ok, _ := st.GetPerson(ctx, "org-a", "u-eva"); !ok || got.Department != "Cuentas por Pagar" || got.OfficeID != "d-cxp" {
		t.Fatalf("person = %+v", got)
	}
	if ps, _ := st.ListPeople(ctx, "org-b"); len(ps) != 0 {
		t.Fatal("another organization saw the people")
	}
	if err := st.PutPerson(ctx, "org-a", directory.Person{UserID: "u-bad", Source: "ldap", UpdatedAt: now}); err == nil {
		t.Fatal("an unknown source was accepted")
	}
	// row-level security: a row for another organization cannot be written under this one's tenant
	if err := env.Store.WithOrgTx(ctx, "org-b", func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO directory_people (org_id, user_id, updated_at) VALUES ('org-a','u-x', now())`)
		return err
	}); err == nil {
		t.Fatal("row-level security let org-b write into org-a")
	}
}

func TestAccessReviewsPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.AccessReviews()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	c := accessreview.Campaign{ID: "c1", Name: "Q4", ScopeOffice: "d-fin", ScopeLabel: "Finanzas", Kinds: []string{"member", "agent"}, Deadline: now.Add(48 * time.Hour),
		OnExpire: "escalate", EscalationDays: 7, Status: "open", CreatedBy: "u-cumpl", CreatedAt: now}
	if err := st.PutCampaign(ctx, "org-a", c); err != nil {
		t.Fatal(err)
	}
	got, err := st.GetCampaign(ctx, "org-a", "c1")
	if err != nil || got.Name != "Q4" || len(got.Kinds) != 2 || !got.Deadline.Equal(c.Deadline) || got.ClosedAt != nil {
		t.Fatalf("campaign = %+v %v", got, err)
	}
	if _, err := st.GetCampaign(ctx, "org-b", "c1"); err == nil {
		t.Fatal("another organization read the campaign")
	}
	bad := c
	bad.ID, bad.OnExpire = "c2", "delete"
	if err := st.PutCampaign(ctx, "org-a", bad); err == nil {
		t.Fatal("an unknown on_expire was accepted")
	}

	it := accessreview.Item{ID: "i1", CampaignID: "c1", Kind: "member", OfficeID: "d-cxp", OfficeLabel: "Finanzas › Cuentas por pagar", SubjectID: "u-marta",
		SubjectLabel: "Marta", Detail: "member", ReviewerID: "u-luis", FirstReviewer: "u-luis", DueAt: c.Deadline, Status: "pending"}
	it2 := it
	it2.ID, it2.SubjectID, it2.SubjectLabel, it2.ReviewerID = "i2", "u-luis", "Luis", "u-ana"
	if err := st.PutItems(ctx, "org-a", []accessreview.Item{it, it2}); err != nil {
		t.Fatal(err)
	}
	if items, _ := st.ListItems(ctx, "org-a", "c1"); len(items) != 2 {
		t.Fatalf("items = %+v", items)
	}
	if items, _ := st.ListItems(ctx, "org-b", "c1"); len(items) != 0 {
		t.Fatal("another organization read the lines")
	}
	if mine, _ := st.ReviewerItems(ctx, "org-a", "u-luis"); len(mine) != 1 || mine[0].ID != "i1" {
		t.Fatalf("mine = %+v", mine)
	}
	// the first decision wins; the second finds the line already answered
	d1 := it
	d1.Status, d1.DecidedBy, d1.DecidedAt, d1.Comment = "certified", "u-luis", &now, "ok"
	if ok, err := st.DecideItem(ctx, "org-a", d1); err != nil || !ok {
		t.Fatalf("first decision = %v %v", ok, err)
	}
	d2 := d1
	d2.Status, d2.DecidedBy = "revoked", "u-ana"
	if ok, err := st.DecideItem(ctx, "org-a", d2); err != nil || ok {
		t.Fatalf("second decision = %v %v", ok, err)
	}
	if got, _ := st.GetItem(ctx, "org-a", "i1"); got.Status != "certified" || got.DecidedBy != "u-luis" || got.DecidedAt == nil || !got.DecidedAt.Equal(now) {
		t.Fatalf("stored line = %+v", got)
	}
	// a decided line cannot be re-assigned or re-opened through PutItems
	re := got1(ctx, t, st)
	re.ReviewerID, re.Status = "u-x", "pending"
	_ = st.PutItems(ctx, "org-a", []accessreview.Item{re})
	if got, _ := st.GetItem(ctx, "org-a", "i1"); got.Status != "certified" || got.ReviewerID != "u-luis" {
		t.Fatalf("a decided line changed: %+v", got)
	}
	// nobody certifies their own access (database check)
	self := it
	self.ID, self.SubjectID, self.ReviewerID, self.Status = "i3", "u-ana", "u-ana", "certified"
	if err := st.PutItems(ctx, "org-a", []accessreview.Item{self}); err == nil {
		t.Fatal("the database accepted a self-certified line")
	}
	// the application role cannot delete the evidence
	if err := env.Store.WithOrgTx(ctx, "org-a", func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM access_review_items WHERE id='i1'`)
		return err
	}); err == nil {
		t.Fatal("the application could delete a line of the evidence")
	}
}

func got1(ctx context.Context, t *testing.T, st accessreview.Store) accessreview.Item {
	t.Helper()
	it, err := st.GetItem(ctx, "org-a", "i1")
	if err != nil {
		t.Fatal(err)
	}
	return it
}
