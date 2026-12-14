package extractions

import (
	"context"
	"testing"
)

// The rules read invoices first and never leave the platform; any other document goes to the model only when the data
// rules allow it.
func TestHybridRulesFirstThenModelUnderThePolicy(t *testing.T) {
	svc, fl, _, _, e := setup(t)
	ctx := context.Background()
	calls := 0
	allowed := ""
	model := ModelReader{Complete: func(_ context.Context, _, _, _, _ string) (string, error) {
		calls++
		return `{"values":[{"key":"proveedor","value":"Acme SA","confidence":0.9,"page":1,"quote":"Empresa: Acme SA"},{"key":"total","value":"100.00","confidence":0.9,"page":1,"quote":"Importe 100.00"}]}`, nil
	}}
	svc.cfg.Extractor = Hybrid{Rules: InvoiceReader{}, Model: model, Allowed: func(context.Context, string, string) string { return allowed }}

	allowed = "zero_retention_unavailable" // zero retention mandatory: invoices still work (rules), nothing is sent
	fl.docs["inv"] = invoice
	fl.docs["memo"] = "Memorándum interno\nEmpresa: Acme SA\nImporte 100.00\n"
	svc.OnFile(ctx, "o", "/Contabilidad/Facturas/a.pdf", "inv", 1, "human")
	svc.OnFile(ctx, "o", "/Contabilidad/Facturas/b.pdf", "memo", 1, "human")
	svc.Process(ctx, "o", 10)
	if calls != 0 {
		t.Fatal("a document went to the model while the data rules forbid it")
	}
	c, _ := svc.Counts(ctx, "o", e.ID)
	if c[StatusOK] != 1 || c[StatusFailed] != 1 {
		t.Fatalf("the invoice reads by rules and the memo fails by policy: %v", c)
	}
	failed, _ := svc.Runs(ctx, "o", e.ID, StatusFailed, 10)
	if len(failed) != 1 || failed[0].Reason != ReasonDataPolicy {
		t.Fatalf("%+v", failed)
	}

	allowed = "" // the rules now allow the model: only the memo needs it
	if _, err := svc.Requeue(ctx, "o", "jefa", failed[0].ID); err != nil {
		t.Fatal(err)
	}
	svc.Process(ctx, "o", 10)
	if calls != 1 {
		t.Fatalf("model calls: %d", calls)
	}
}
