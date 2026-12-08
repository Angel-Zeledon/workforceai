package postgres

import (
	"context"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/outcomes"
)

// Baselines of the kinds of work and the per-person usage detail switch (migration 1020): round trip, upsert, delete,
// default off, the check that refuses to enable without a legal basis, tenant isolation, and down.
func TestOutcomesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-o1")
	seedOrg(t, st, "org-o2")

	if got, err := st.ListBaselines(ctx, "org-o1"); err != nil || len(got) != 0 {
		t.Fatalf("empty = %v %v", got, err)
	}
	target := 24.0
	at := time.Date(2030, 1, 2, 3, 4, 5, 0, time.UTC)
	if err := st.PutBaseline(ctx, "org-o1", outcomes.Baseline{Office: "ventas", Kind: "all", BaselineHours: 72, TargetHours: &target, Note: "antes tardábamos 3 días", UpdatedBy: "ana", UpdatedAt: at}); err != nil {
		t.Fatal(err)
	}
	if err := st.PutBaseline(ctx, "org-o1", outcomes.Baseline{Office: "ventas", Kind: "all", BaselineHours: 48, UpdatedBy: "ana"}); err != nil { // upsert, target cleared
		t.Fatal(err)
	}
	if err := st.PutBaseline(ctx, "org-o1", outcomes.Baseline{Office: "legal", Kind: "factura", BaselineHours: 5}); err != nil {
		t.Fatal(err)
	}
	got, err := st.ListBaselines(ctx, "org-o1")
	if err != nil || len(got) != 2 || got[0].Office != "legal" || got[1].BaselineHours != 48 || got[1].TargetHours != nil || got[1].Note != "" {
		t.Fatalf("list = %+v %v", got, err)
	}
	if o2, _ := st.ListBaselines(ctx, "org-o2"); len(o2) != 0 {
		t.Error("org-o2 reads org-o1's baselines")
	}
	if err := st.exec(ctx, "org-o2", `INSERT INTO work_baselines (org_id, office_id, kind, baseline_hours) VALUES ('org-o1','x','all',1)`); err == nil {
		t.Error("org-o2 wrote org-o1's row")
	}
	if err := st.exec(ctx, "org-o1", `INSERT INTO work_baselines (org_id, office_id, kind, baseline_hours) VALUES ('org-o1','x','all',0)`); err == nil {
		t.Error("a baseline of 0 hours was accepted")
	}
	if err := st.DeleteBaseline(ctx, "org-o1", "ventas", "all"); err != nil {
		t.Fatal(err)
	}
	if got, _ := st.ListBaselines(ctx, "org-o1"); len(got) != 1 {
		t.Errorf("after delete = %+v", got)
	}

	if d, err := st.GetUsageDetail(ctx, "org-o1"); err != nil || d.Enabled {
		t.Fatalf("default must be aggregated: %+v %v", d, err)
	}
	if err := st.PutUsageDetail(ctx, "org-o1", outcomes.UsageDetail{Enabled: true, LegalBasis: "Acuerdo con la representación, acta 12", UpdatedBy: "owner"}); err != nil {
		t.Fatal(err)
	}
	if d, _ := st.GetUsageDetail(ctx, "org-o1"); !d.Enabled || d.LegalBasis == "" || d.UpdatedBy != "owner" {
		t.Errorf("enabled = %+v", d)
	}
	if d, _ := st.GetUsageDetail(ctx, "org-o2"); d.Enabled {
		t.Error("org-o2 reads org-o1's switch")
	}
	if err := st.PutUsageDetail(ctx, "org-o2", outcomes.UsageDetail{Enabled: true, LegalBasis: "x"}); err == nil {
		t.Error("the database accepted enabling without a legal basis")
	}

	down, err := os.ReadFile("../../../migrations/down/1020_outcomes_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	owner := env.owner(t)
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatalf("down migration: %v", err)
	}
	if _, err := st.ListBaselines(ctx, "org-o1"); err == nil {
		t.Error("the table is still there after down")
	}
}
