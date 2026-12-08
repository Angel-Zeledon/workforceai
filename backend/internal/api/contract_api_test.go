package api_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/policy"
)

// corporateEnv is an API whose organization is on the Corporativo plan with the given limits (org_limits).
func corporateEnv(t *testing.T, lim policy.OrgLimits, cost float64) *env {
	t.Helper()
	return planEnv(t, true, func(d *api.Deps) {
		cs := contract.NewMem()
		cs.Cost = cost
		d.Notify.Plans.OwnLimits = cs.GetLimits
		d.Contracts = cs
		ctx := context.Background()
		start := time.Date(2026, 1, 1, 0, 0, 0, 0, time.UTC)
		if _, err := d.Notify.Plans.Change(ctx, d.Cfg.OrgID, policy.PlanCorporate, "test"); err != nil {
			t.Fatal(err)
		}
		_ = cs.PutLimits(ctx, d.Cfg.OrgID, lim, "test")
		d.Notify.Plans.Invalidate(d.Cfg.OrgID) // the plan is cached for a few seconds
		if err := cs.PutContract(ctx, contract.Contract{OrgID: d.Cfg.OrgID, TermStart: &start, Currency: "MXN", RatePerCostUSD: 20,
			OverageRule: contract.RuleBillExcess, BillingContact: "Ana Pérez", PONumber: "PO-77", InvoiceEmail: "facturas@empresa.com",
			TaxID: "XAXX010101000", PaymentTermsDays: 60}); err != nil {
			t.Fatal(err)
		}
	})
}

func TestCorporateHasNoHardAgentCap(t *testing.T) {
	e := corporateEnv(t, policy.OrgLimits{}, 0) // no own limit: nothing stops the 21st, the 30th...
	for i := 0; i < 25; i++ {
		if c := e.status("POST", api1+"/agents/from-template", "", map[string]any{"template_id": "data_analyst"}); c != 201 {
			t.Fatalf("hire %d on Corporativo = %d", i, c)
		}
	}
}

func TestAgentLimitComesFromTheOrganizationsContract(t *testing.T) {
	e := corporateEnv(t, policy.OrgLimits{Agents: 9}, 0)
	hired, refused := 0, 0
	for i := 0; i < 15 && refused == 0; i++ {
		switch c := e.status("POST", api1+"/agents/from-template", "", map[string]any{"template_id": "data_analyst"}); c {
		case 201:
			hired++
		case 409:
			refused = c
		default:
			t.Fatalf("hire %d = %d", i, c)
		}
	}
	// the seed office has fewer than 9 agents: some hires fit, then the contract's limit of 9 refuses (never 20)
	if refused != 409 || hired == 0 || hired >= 9 {
		t.Fatalf("hired %d then refused=%d under a limit of 9", hired, refused)
	}
	_, raw := e.do("POST", api1+"/agents/from-template", "", map[string]any{"template_id": "data_analyst"}, nil)
	if !strings.Contains(string(raw), "plan_limit") || !strings.Contains(string(raw), `"plan":"corporate"`) {
		t.Fatalf("the refusal must name the plan limit: %s", raw)
	}
}

func TestContractViewIsInThePoolsUnitAndHidesTheModelCost(t *testing.T) {
	// 100 USD of model cost x 20 = 2000 MXN consumed of an annual pool of 1500: an overage, not a wall.
	e := corporateEnv(t, policy.OrgLimits{PoolAnnual: 1500, Seats: 500}, 100)
	_, raw := e.do("GET", api1+"/contract", "", nil, nil)
	v := decodeInto[contract.View](t, raw)
	if !v.Active || v.Currency != "MXN" || v.PoolPeriod != "annual" || v.PoolCommitted != 1500 || v.Consumed != 2000 ||
		v.Overage != 500 || v.State != "over" || v.OverageRule != contract.RuleBillExcess || v.PONumber != "PO-77" ||
		v.InvoiceEmail != "facturas@empresa.com" || v.TaxID != "XAXX010101000" || v.BillingContact != "Ana Pérez" ||
		v.PaymentTermsDays != 60 || v.Limits.Seats != 500 {
		t.Fatalf("contract view: %s", raw)
	}
	for _, internal := range []string{"rate", "cost_usd", "RatePerCostUSD"} {
		if strings.Contains(string(raw), internal) {
			t.Fatalf("the view leaks our internal cost (%s): %s", internal, raw)
		}
	}
	// the plan page says it is a contract: no card, no self-serve
	_, raw = e.do("GET", api1+"/plan", "", nil, nil)
	p := decodeInto[struct {
		Plan      string `json:"plan"`
		Billing   string `json:"billing"`
		SelfServe bool   `json:"self_serve"`
	}](t, raw)
	if p.Plan != "corporate" || p.Billing != "contract" || p.SelfServe {
		t.Fatalf("plan view: %s", raw)
	}
	// AI is not a wall for a contract
	if st := decodeInto[struct {
		Usage struct {
			Hard   bool `json:"hard"`
			Paused bool `json:"paused"`
		} `json:"usage"`
	}](t, raw); st.Usage.Hard || st.Usage.Paused {
		t.Fatalf("Corporativo must not have a hard AI wall: %s", raw)
	}
}

func TestContractIsInactiveOnACatalogPlan(t *testing.T) {
	e := planEnv(t, true, func(d *api.Deps) { d.Contracts = contract.NewMem() })
	_, raw := e.do("GET", api1+"/contract", "", nil, nil)
	if v := decodeInto[contract.View](t, raw); v.Active {
		t.Fatalf("a Free organization has no contract: %s", raw)
	}
}

func TestOwnerCannotMoveToOrOutOfCorporate(t *testing.T) {
	e := planEnv(t, true, func(d *api.Deps) { d.Contracts = contract.NewMem() })
	if c := e.status("PUT", api1+"/plan", "", map[string]any{"plan": "corporate"}); c != 403 {
		t.Fatalf("self-serve to Corporativo = %d, want 403", c)
	}
	e2 := corporateEnv(t, policy.OrgLimits{}, 0)
	if c := e2.status("PUT", api1+"/plan", "", map[string]any{"plan": "free"}); c != 403 {
		t.Fatalf("leaving a contract from the app = %d, want 403", c)
	}
}
