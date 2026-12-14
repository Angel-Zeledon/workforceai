package postgres

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/cycles"
)

// Integration test of migration 1450 (TEST_DATABASE_URL, see store_rls_test.go): settings and activations round trip,
// are isolated per organization, and one department has one activation per event.
func TestCyclesPostgres(t *testing.T) {
	env := testStore(t)
	st := env.Store.Cycles()
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	now := time.Now().UTC().Truncate(time.Microsecond)

	if _, ok, err := st.GetSettings(ctx, "org-a", "fin"); err != nil || ok {
		t.Fatalf("no settings yet: %v %v", ok, err)
	}
	s := cycles.Settings{OfficeID: "fin", Country: "MX", Region: "", Timezone: "America/Mexico_City", Profession: "accounting",
		Extra: []cycles.Extra{{Date: "2026-12-24", Name: "Cierre de fin de año"}}, UpdatedBy: "u1", UpdatedAt: now}
	if err := st.PutSettings(ctx, "org-a", s); err != nil {
		t.Fatal(err)
	}
	s.Country, s.Extra = "ES", nil
	if err := st.PutSettings(ctx, "org-a", s); err != nil { // upsert
		t.Fatal(err)
	}
	got, ok, err := st.GetSettings(ctx, "org-a", "fin")
	if err != nil || !ok || got.Country != "ES" || got.Profession != "accounting" || len(got.Extra) != 0 || !got.UpdatedAt.Equal(now) {
		t.Fatalf("settings: %+v %v %v", got, ok, err)
	}
	if _, ok, _ := st.GetSettings(ctx, "org-b", "fin"); ok {
		t.Fatal("another organization read the settings")
	}

	a := cycles.Activation{ID: "cyc_trg_aaaaaaaa", OfficeID: "fin", EventID: "close.d2", TriggerID: "trg_aaaaaaaa", AgentRole: "accounting",
		Rule: cycles.Rule{Kind: cycles.KindBusinessDay, Day: 2, OffsetBDays: -1}, Profession: "accounting", Locale: "es", CreatedBy: "u1", CreatedAt: now}
	if err := st.PutActivation(ctx, "org-a", a); err != nil {
		t.Fatal(err)
	}
	a.ID, a.TriggerID = "cyc_trg_bbbbbbbb", "trg_bbbbbbbb" // the same event again replaces it
	if err := st.PutActivation(ctx, "org-a", a); err != nil {
		t.Fatal(err)
	}
	list, err := st.ListActivations(ctx, "org-a", "fin")
	if err != nil || len(list) != 1 || list[0].TriggerID != "trg_bbbbbbbb" || list[0].Rule.Day != 2 || list[0].Rule.OffsetBDays != -1 {
		t.Fatalf("list: %+v %v", list, err)
	}
	if byT, ok, err := st.ActivationByTrigger(ctx, "org-a", "trg_bbbbbbbb"); err != nil || !ok || byT.EventID != "close.d2" {
		t.Fatalf("by trigger: %+v %v %v", byT, ok, err)
	}
	if _, ok, _ := st.ActivationByTrigger(ctx, "org-b", "trg_bbbbbbbb"); ok {
		t.Fatal("another organization found the activation")
	}
	if l, _ := st.ListActivations(ctx, "org-b", ""); len(l) != 0 {
		t.Fatalf("org-b sees %d", len(l))
	}
	if err := st.DeleteActivation(ctx, "org-a", "fin", "close.d2"); err != nil {
		t.Fatal(err)
	}
	if _, ok, _ := st.GetActivation(ctx, "org-a", "fin", "close.d2"); ok {
		t.Fatal("deleted")
	}
}
