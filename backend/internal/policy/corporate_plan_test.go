package policy

import "testing"

func TestCorporateIsAContractNotACatalogPlan(t *testing.T) {
	if IsCatalogPlan(PlanCorporate) || HardCapped(PlanCorporate) || !IsContractPlan(PlanCorporate) {
		t.Fatal("Corporativo is sold by contract and has no hard AI wall")
	}
	for _, p := range Catalog {
		if p.ID == PlanCorporate {
			t.Fatal("Corporativo is not in the price list")
		}
	}
	tier, ok := TierOf(PlanCorporate)
	if !ok || !tier.Contract || tier.MaxAgents != 0 || tier.MaxSeats != 0 || tier.MaxDepartments != 0 || tier.PriceMonthlyUSD != 0 {
		t.Fatalf("%+v", tier)
	}
}

func TestOrgLimitsReplaceThePlansValues(t *testing.T) {
	free, _ := TierOf(PlanFree)
	got := OrgLimits{Seats: 5000, Agents: 400, Departments: 60, Concurrency: 80}.Apply(free)
	if got.MaxSeats != 5000 || got.MaxAgents != 400 || got.MaxDepartments != 60 || got.MaxConcurrency != 80 || got.MaxSchedules != free.MaxSchedules {
		t.Fatalf("%+v", got)
	}
	// zero = the plan decides
	if same := (OrgLimits{}).Apply(free); same != free {
		t.Fatalf("empty limits changed the plan: %+v", same)
	}
	// the contract's concurrency caps the helpers that run at once
	small := OrgLimits{Concurrency: 2}.Apply(Tier{ID: PlanCorporate})
	if par, _ := HelperLimits(small, 0); par != 2 {
		t.Fatalf("contract concurrency not applied: %d", par)
	}
}
