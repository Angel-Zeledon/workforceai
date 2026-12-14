package policy

import (
	"strings"
	"testing"
)

func fptr(x float64) *float64 { return &x }

func extGov() *Governance {
	return &Governance{Pricing: &PricingRules{
		Extended: []DiscountRule{
			{Name: "Gobierno Norte", Region: "norte", CustomerType: "gobierno", DiscountAbove: 5, Approver: Approver{Kind: ApproverParentLead}},
			{Name: "Contrato largo", MinTermMonths: 24, DiscountAbove: 25, Approver: Approver{Kind: ApproverDeptLead}},
			{Name: "Línea Bombas", Product: "bombas", FloorPrice: 900, MinMarginPct: fptr(20), Approver: Approver{Kind: ApproverDirection}},
		},
		Compensation: &CompensationRules{Rules: []CompensationRule{
			{Reason: "defecto", AutoUpTo: 500, Approver: Approver{Kind: ApproverDeptLead}, DirectionAbove: 5000},
			{AutoUpTo: 0},
		}},
	}}
}

func TestExtendedMatrixPicksDimensionsAndApprover(t *testing.T) {
	g := extGov()
	pc := g.PriceRequirement("email", "send", map[string]any{"region": "Norte", "tipo_cliente": "Gobierno", "descuento": "8%"})
	if !pc.Triggered || pc.Approver.Kind != ApproverParentLead || !strings.Contains(pc.Rule, "gobierno") {
		t.Fatalf("regional discount: %+v", pc)
	}
	// another region: the rule for the north does not apply, and 8 % is under the default 10 % tier
	pc = g.PriceRequirement("email", "send", map[string]any{"region": "Sur", "tipo_cliente": "Gobierno", "descuento": "8%"})
	if pc.Triggered {
		t.Fatalf("south must not trigger the north rule: %+v", pc)
	}
	pc = g.PriceRequirement("quote", "create", map[string]any{"plazo_meses": 36, "descuento": 22})
	if pc.Triggered && strings.Contains(pc.Rule, "contrato") {
		t.Fatalf("22 %% is under the long-contract limit: %+v", pc)
	}
	pc = g.PriceRequirement("quote", "create", map[string]any{"plazo_meses": 36, "descuento": 27})
	if !pc.Triggered {
		t.Fatalf("27 %% on a long contract needs approval: %+v", pc)
	}
}

func TestFloorAndMarginPerProduct(t *testing.T) {
	g := extGov()
	pc := g.PriceRequirement("quote", "create", map[string]any{"producto": "Bombas centrífugas", "precio": 850, "margen": 30})
	if !pc.Triggered || pc.Approver.Kind != ApproverDirection || !strings.Contains(pc.Rule, "price_floor") {
		t.Fatalf("floor: %+v", pc)
	}
	pc = g.PriceRequirement("quote", "create", map[string]any{"producto": "Bombas", "precio": 1000, "margen": "12%"})
	if !pc.Triggered || !strings.Contains(pc.Reason, "margen") {
		t.Fatalf("margin: %+v", pc)
	}
	// the floor of the price list travels with the line
	pc = g.PriceRequirement("quote", "create", map[string]any{"producto": "Otro", "precio": 90, "precio_piso": 100})
	if !pc.Triggered {
		t.Fatalf("line floor: %+v", pc)
	}
}

func TestDealCardCarriesTheWholeRequest(t *testing.T) {
	g := extGov()
	pc := g.PriceRequirement("email", "send", map[string]any{
		"cliente": "Acme", "region": "Norte", "tipo_cliente": "Gobierno", "precio_lista": 1000, "precio": 900,
		"competidor": "Rival SA", "justificacion": "licitación", "descuento_acumulado": "12 % en el año",
	})
	if !pc.Triggered {
		t.Fatalf("expected approval: %+v", pc)
	}
	for _, want := range []string{"Acme", "Precio de lista: 1000.00", "Precio ofrecido: 900.00", "Descuento: 10.00", "Rival SA", "licitación", "12 % en el año"} {
		if !strings.Contains(pc.Card, want) {
			t.Fatalf("card missing %q:\n%s", want, pc.Card)
		}
	}
}

func TestCompensationPromisesPhrasedAnyWay(t *testing.T) {
	g := extGov()
	phrases := []string{
		"Lamentamos el inconveniente. Te regresamos tu dinero hoy mismo.",
		"No te cobraremos el cargo de envío de este pedido.",
		"Nosotros te cubrimos el costo de la reparación.",
		"Le haremos una nota de crédito por 300 pesos.",
		"Te enviamos otro sin costo.",
		"Como cortesía, un descuento en tu próxima compra.",
		"We will refund the full amount.",
		"Condonamos el recargo por pago tardío.",
		"Hacemos una excepción por única vez.",
	}
	for _, p := range phrases {
		pc := g.PriceRequirement("email", "send", map[string]any{"body": p, "motivo": "queja"})
		if !pc.Triggered || !strings.Contains(pc.Rule, "compensation") {
			t.Errorf("promise slipped through: %q -> %+v", p, pc)
		}
	}
}

func TestCompensationMatrixLetsSmallDefectsThrough(t *testing.T) {
	g := extGov()
	ok := g.PriceRequirement("email", "send", map[string]any{"body": "Te reembolsamos $300 pesos por el defecto.", "motivo": "defecto"})
	if ok.Triggered {
		t.Fatalf("300 for a defect is inside the matrix: %+v", ok)
	}
	over := g.PriceRequirement("email", "send", map[string]any{"body": "Te reembolsamos $900 pesos por el defecto.", "motivo": "defecto"})
	if !over.Triggered || over.Approver.Kind != ApproverDeptLead {
		t.Fatalf("900 goes to the leader: %+v", over)
	}
	big := g.PriceRequirement("email", "send", map[string]any{"body": "Te reembolsamos $9.000,00 por el defecto.", "motivo": "defecto"})
	if !big.Triggered || big.Approver.Kind != ApproverDirection {
		t.Fatalf("9 000 goes to the direction: %+v", big)
	}
	// no amount said: never lets it through
	noAmount := g.PriceRequirement("email", "send", map[string]any{"body": "Te reembolsamos todo, no te preocupes.", "motivo": "defecto"})
	if !noAmount.Triggered {
		t.Fatalf("a promise without amount needs approval: %+v", noAmount)
	}
	// another reason falls on the catch-all rule: nothing alone
	other := g.PriceRequirement("email", "send", map[string]any{"body": "Te reembolsamos $100 pesos.", "motivo": "retraso"})
	if !other.Triggered {
		t.Fatalf("another reason has no allowance: %+v", other)
	}
}

func TestOrdinaryRepliesAndPaymentsAreNotBlocked(t *testing.T) {
	g := extGov()
	if pc := g.PriceRequirement("email", "send", map[string]any{"body": "Hola, tu pedido salió hoy y llega el martes. Cualquier duda, aquí estamos."}); pc.Triggered {
		t.Fatalf("a plain reply must pass: %+v", pc)
	}
	if pc := g.PriceRequirement("payment", "create", map[string]any{"body": "Reembolso aprobado por el caso 123", "amount": 300}); pc.Triggered {
		t.Fatalf("the payment of an approved refund has its own chain: %+v", pc)
	}
	if pc := g.PriceRequirement("email", "read", map[string]any{"body": "reembolso"}); pc.Triggered {
		t.Fatalf("reading is never blocked: %+v", pc)
	}
	off := &Governance{Pricing: &PricingRules{Compensation: &CompensationRules{Off: true}}}
	if pc := off.PriceRequirement("email", "send", map[string]any{"body": "Te regresamos tu dinero"}); pc.Triggered {
		t.Fatalf("the company turned the matrix off: %+v", pc)
	}
}

func TestDefaultsRequireApprovalForAnyPromise(t *testing.T) {
	var g *Governance
	pc := g.PriceRequirement("email", "send", map[string]any{"body": "Te devolvemos tu dinero."})
	if !pc.Triggered || pc.Approver.Kind != ApproverDeptLead {
		t.Fatalf("without a matrix a promise goes to the leader: %+v", pc)
	}
}

func TestExtendedRulesValidate(t *testing.T) {
	g := &Governance{Pricing: &PricingRules{Extended: []DiscountRule{{DiscountAbove: 150}}}}
	if err := g.Pricing.validate(); err == nil {
		t.Fatal("a discount of 150 % must be refused")
	}
	g = &Governance{Pricing: &PricingRules{Compensation: &CompensationRules{Rules: []CompensationRule{{AutoUpTo: 100, DirectionAbove: 50}}}}}
	if err := g.Pricing.validate(); err == nil {
		t.Fatal("amounts out of order must be refused")
	}
}
