package postgres

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/houserules"
)

// Integration test of migration 890 (TEST_DATABASE_URL, see store_rls_test.go): versions grow by one per layer, the
// history is newest first, layers and organizations do not mix, and the database refuses a malformed layer.
func TestHouseRulesPostgres(t *testing.T) {
	env := testStore(t)
	rules := env.Store.HouseRules()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)
	v := func(scope, ref, body string) houserules.Version {
		return houserules.Version{ID: "hr_" + body, Scope: scope, Ref: ref, Body: body, AuthorID: "u1", AuthorName: "Ana", CreatedAt: now}
	}

	if _, found, err := rules.Latest(ctx, "org-a", "company", ""); err != nil || found {
		t.Fatalf("nothing written yet = %v %v", found, err)
	}
	a1, err := rules.Append(ctx, "org-a", v("company", "", "uno"))
	if err != nil || a1.Version != 1 {
		t.Fatalf("first = %+v %v", a1, err)
	}
	a2, err := rules.Append(ctx, "org-a", v("company", "", "dos"))
	if err != nil || a2.Version != 2 || a2.AuthorName != "Ana" || !a2.CreatedAt.Equal(now) {
		t.Fatalf("second = %+v %v", a2, err)
	}
	// another layer and another organization count from one again
	if o, err := rules.Append(ctx, "org-a", v("office", "of-ventas", "ventas")); err != nil || o.Version != 1 {
		t.Fatalf("office layer = %+v %v", o, err)
	}
	if b, err := rules.Append(ctx, "org-b", v("company", "", "otra")); err != nil || b.Version != 1 {
		t.Fatalf("other org = %+v %v", b, err)
	}

	cur, found, err := rules.Latest(ctx, "org-a", "company", "")
	if err != nil || !found || cur.Body != "dos" {
		t.Fatalf("latest = %+v %v %v", cur, found, err)
	}
	old, found, err := rules.Get(ctx, "org-a", "company", "", 1)
	if err != nil || !found || old.Body != "uno" {
		t.Fatalf("get 1 = %+v %v %v", old, found, err)
	}
	if _, found, _ := rules.Get(ctx, "org-a", "company", "", 9); found {
		t.Error("a version that does not exist was found")
	}
	hist, err := rules.History(ctx, "org-a", "company", "", 10)
	if err != nil || len(hist) != 2 || hist[0].Version != 2 || hist[1].Version != 1 {
		t.Fatalf("history = %+v %v", hist, err)
	}
	// a restore keeps where it came from
	r, err := rules.Append(ctx, "org-a", houserules.Version{ID: "hr_r", Scope: "company", Body: "uno", RestoredFrom: 1, CreatedAt: now})
	if err != nil || r.Version != 3 || r.RestoredFrom != 1 {
		t.Fatalf("restore = %+v %v", r, err)
	}
	// tenant isolation: org-b reads only its own
	if cur, _, _ := rules.Latest(ctx, "org-b", "company", ""); cur.Body != "otra" {
		t.Fatalf("org-b sees %q", cur.Body)
	}
	if h, _ := rules.History(ctx, "org-b", "office", "of-ventas", 10); len(h) != 0 {
		t.Fatalf("org-b sees the office layer of org-a: %+v", h)
	}
	// the database refuses a company layer with a ref and a text over the limit
	if _, err := rules.Append(ctx, "org-a", v("company", "of-ventas", "x")); err == nil {
		t.Error("a company layer with an office ref was stored")
	}
	if _, err := rules.Append(ctx, "org-a", v("office", "of-x", strings.Repeat("a", 4001))); err == nil {
		t.Error("a text over the limit was stored")
	}
}
