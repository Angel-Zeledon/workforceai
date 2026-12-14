package application_test

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/pricelist"
	"aiworkforce/backend/internal/sdoc"
)

// Sales and service rules reach the real decision of the policy: an expired price is refused, a promise of money
// phrased indirectly waits for a person, an ordinary reply goes through.
func TestPriceListAndPromisesAreEnforcedByTheDecision(t *testing.T) {
	now := time.Date(2026, 12, 13, 12, 0, 0, 0, time.UTC)
	pl := &pricelist.Service{Store: sdoc.NewMemStore(), Now: func() time.Time { return now }}
	csv := "sku,precio,piso,vigencia hasta\nA-1,100,80,2026-12-31\nB-2,50,40,2026-11-30\n"
	if _, err := pl.Import(context.Background(), "org1", "ventas", "ana", "Lista", "l.csv", []byte(csv)); err != nil {
		t.Fatal(err)
	}
	svc := &application.PolicyService{Store: memory.New(), Cfg: application.DefaultConfig()}
	svc.SalesGuard = func(ctx context.Context, org, office string, in application.PolicyInput) (bool, string, string) {
		return pl.Guard(ctx, org, office, in.Args)
	}
	ctx := application.WithRequestOffice(application.WithOrg(context.Background(), "org1"), "ventas")
	agent := domain.Agent{ID: "ventas1", Autonomy: "autonomous"}
	decide := func(args map[string]any) application.PolicyVerdict {
		return svc.Decide(ctx, application.PolicyInput{Agent: agent, Tool: "email", Action: "send", Risk: "low", Args: args})
	}
	if v := decide(map[string]any{"body": "Cotización", "lineas": []any{map[string]any{"sku": "B-2", "precio": 50, "cantidad": 3}}}); !v.Denied() {
		t.Fatalf("an expired price must be refused: %+v", v)
	}
	if v := decide(map[string]any{"body": "Cotización", "lineas": []any{map[string]any{"sku": "A-1", "precio": 70}}}); !v.Denied() {
		t.Fatalf("below the floor must be refused: %+v", v)
	}
	if v := decide(map[string]any{"body": "Cotización", "lineas": []any{map[string]any{"sku": "NOPE", "precio": 70}}}); !v.Denied() {
		t.Fatalf("a SKU that is in no list must be refused: %+v", v)
	}
	if v := decide(map[string]any{"body": "Hola, adjunto tu cotización.", "lineas": []any{map[string]any{"sku": "A-1", "precio": 100}}}); v.Denied() || v.NeedsApproval() {
		t.Fatalf("the list price goes out: %+v", v)
	}
	if v := decide(map[string]any{"body": "Lamentamos lo ocurrido. No te cobraremos el envío y te cubrimos la reparación."}); !v.NeedsApproval() {
		t.Fatalf("an indirect promise of money must wait for a person: %+v", v)
	}
	if v := decide(map[string]any{"body": "Tu pedido sale mañana y llega el jueves."}); v.NeedsApproval() || v.Denied() {
		t.Fatalf("an ordinary reply goes out: %+v", v)
	}
	// another department has no price list: its quotes are not checked by this one
	other := application.WithRequestOffice(application.WithOrg(context.Background(), "org1"), "servicio")
	if v := svc.Decide(other, application.PolicyInput{Agent: agent, Tool: "email", Action: "send", Risk: "low",
		Args: map[string]any{"lineas": []any{map[string]any{"sku": "B-2", "precio": 50}}}}); v.Denied() {
		t.Fatalf("another office's lists are not ours: %+v", v)
	}
}
