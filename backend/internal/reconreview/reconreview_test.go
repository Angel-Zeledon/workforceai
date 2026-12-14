package reconreview

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/recon"
)

func run(t *testing.T) recon.Result {
	t.Helper()
	a := []recon.Item{
		{ID: "A1", Source: "banco", Date: "2026-11-02", Amount: -25050, Ref: "FAC-A17", Text: "Pago ACME"},
		{ID: "A2", Source: "banco", Date: "2026-11-03", Amount: 150000, Ref: "", Text: "Cobro"},
		{ID: "A3", Source: "banco", Date: "2026-11-05", Amount: 9900, Ref: "", Text: "Otro"},
	}
	b := []recon.Item{
		{ID: "B1", Source: "libros", Date: "2026-11-02", Amount: -25050, Ref: "FAC-A17", Text: "Pago ACME"},
		{ID: "B2", Source: "libros", Date: "2026-11-04", Amount: 150000, Ref: "X", Text: "Cobro cliente"},
		{ID: "B3", Source: "libros", Date: "2026-11-06", Amount: 9900, Ref: "Y", Text: "Otro cobro"},
	}
	res, err := recon.Run(a, b, recon.Options{})
	if err != nil {
		t.Fatal(err)
	}
	return res
}

func TestPersonConfirmsAndRejectsInBatchAndItIsAudited(t *testing.T) {
	var audited []string
	svc := &Service{Store: NewMemStore(), Audit: func(_ context.Context, org, by, action, id string, d map[string]any) {
		audited = append(audited, org+"|"+by+"|"+action)
	}}
	ctx := context.Background()
	res := run(t)
	if len(res.Suggested) != 2 || len(res.Matched) != 1 {
		t.Fatalf("setup: matched %d suggested %d", len(res.Matched), len(res.Suggested))
	}
	rv, err := svc.Create(ctx, "o1", "fin", "ana", "Noviembre", res)
	if err != nil {
		t.Fatal(err)
	}
	got, _ := svc.Get(ctx, "o1", rv.ID)
	p1, p2 := got.Result.Suggested[0].ID, got.Result.Suggested[1].ID
	if _, _, err := svc.Decide(ctx, "o1", rv.ID, " ", []string{p1}, nil); !errors.Is(err, ErrInvalid) {
		t.Fatalf("anonymous decision: %v", err)
	}
	if _, _, err := svc.Decide(ctx, "o1", rv.ID, "ana", []string{p1}, []string{p1}); !errors.Is(err, ErrInvalid) {
		t.Fatalf("same pair twice: %v", err)
	}
	after, out, err := svc.Decide(ctx, "o1", rv.ID, "ana", []string{p1}, []string{p2, "nope"})
	if err != nil || out.Confirmed != 1 || out.Rejected != 1 || len(out.Skipped) != 1 {
		t.Fatalf("%+v %v", out, err)
	}
	if len(after.Result.Suggested) != 0 || len(after.Result.Matched) != 2 || len(after.Decisions) != 2 || after.Decisions[0].By != "ana" {
		t.Fatalf("%+v", after)
	}
	if !after.Result.Totals().Check {
		t.Fatal("parts no longer add up to the whole")
	}
	again, out2, err := svc.Decide(ctx, "o1", rv.ID, "luis", []string{p1}, nil)
	if err != nil || out2.Confirmed != 0 || len(out2.Skipped) != 1 || len(again.Decisions) != 2 {
		t.Fatalf("%+v %v", out2, err)
	}
	if len(audited) != 2 || audited[1] != "o1|ana|recon_review.decided" {
		t.Fatalf("audit: %v", audited)
	}
	if _, err := svc.Get(ctx, "o2", rv.ID); !errors.Is(err, ErrNotFound) {
		t.Fatalf("cross-org read: %v", err)
	}
	vals, tabs := after.Result.Tables()
	if vals["conciliados"] != 2.0 || len(tabs["conciliados"]) != 2 {
		t.Fatalf("%v %v", vals, tabs["conciliados"])
	}
	by := ""
	for _, r := range tabs["conciliados"] {
		if r["confirmada_por"] == "ana" {
			by = "ana"
		}
	}
	if by != "ana" {
		t.Fatalf("the confirmation is not in the export: %v", tabs["conciliados"])
	}
	if sums, _ := svc.List(ctx, "o1", "fin", 10); len(sums) != 1 || sums[0].Pending != 0 {
		t.Fatalf("%+v", sums)
	}
	if sums, _ := svc.List(ctx, "o1", "otra", 10); len(sums) != 0 {
		t.Fatal("another department's reviews listed")
	}
}

func TestTooBigARunIsNotKept(t *testing.T) {
	svc := &Service{Store: NewMemStore()}
	big := recon.Result{A: make([]recon.Item, MaxItemsPerSide+1)}
	if _, err := svc.Create(context.Background(), "o", "fin", "ana", "", big); !errors.Is(err, ErrInvalid) {
		t.Fatal(err)
	}
}
