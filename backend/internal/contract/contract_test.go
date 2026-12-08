package contract

import (
	"context"
	"testing"
	"time"

	"aiworkforce/backend/internal/policy"
)

func day(y int, m time.Month, d int) *time.Time {
	t := time.Date(y, m, d, 0, 0, 0, 0, time.UTC)
	return &t
}

func TestPeriodBounds(t *testing.T) {
	now := time.Date(2027, 3, 15, 10, 0, 0, 0, time.UTC)
	from, to := PeriodBounds(PeriodMonthly, nil, now)
	if !from.Equal(time.Date(2027, 3, 1, 0, 0, 0, 0, time.UTC)) || !to.Equal(time.Date(2027, 4, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("monthly %v %v", from, to)
	}
	// an annual pool counts from the anniversary of the term's start: 1 July 2026 -> the year in force is Jul 2026 - Jul 2027
	from, to = PeriodBounds(PeriodAnnual, day(2026, 7, 1), now)
	if !from.Equal(time.Date(2026, 7, 1, 0, 0, 0, 0, time.UTC)) || !to.Equal(time.Date(2027, 7, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("annual %v %v", from, to)
	}
	from, _ = PeriodBounds(PeriodAnnual, nil, now)
	if !from.Equal(time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("annual without a start: %v", from)
	}
}

func TestBuildShowsThePoolsUnitAndNeverWalls(t *testing.T) {
	c := Contract{Currency: "MXN", RatePerCostUSD: 20, OverageRule: RuleWarnAndApprove}
	now := time.Date(2027, 3, 15, 0, 0, 0, 0, time.UTC)
	l := policy.OrgLimits{PoolMonthly: 1000, Seats: 800}
	for _, tc := range []struct {
		cost      float64
		consumed  float64
		remaining float64
		overage   float64
		state     string
	}{
		{10, 200, 800, 0, "ok"},
		{42, 840, 160, 0, "warn"},
		{60, 1200, 0, 200, "over"}, // past the pool: an overage, the figure keeps growing
	} {
		v := Build(c, l, tc.cost, now)
		if v.Consumed != tc.consumed || v.Remaining != tc.remaining || v.Overage != tc.overage || v.State != tc.state || v.Currency != "MXN" || v.PoolCommitted != 1000 {
			t.Fatalf("cost %v: %+v", tc.cost, v)
		}
	}
	// the annual pool wins over the monthly one
	if p, a := PoolOf(policy.OrgLimits{PoolMonthly: 10, PoolAnnual: 100}); p != PeriodAnnual || a != 100 {
		t.Fatalf("pool %s %v", p, a)
	}
}

func TestValidate(t *testing.T) {
	ok := Contract{Currency: "USD", RatePerCostUSD: 1, OverageRule: RuleBillExcess}
	if err := ok.Validate(); err != nil {
		t.Fatal(err)
	}
	bad := []Contract{
		{Currency: "", RatePerCostUSD: 1, OverageRule: RuleBillExcess},
		{Currency: "USD", RatePerCostUSD: 0, OverageRule: RuleBillExcess},
		{Currency: "USD", RatePerCostUSD: 1, OverageRule: "nope"},
		{Currency: "USD", RatePerCostUSD: 1, OverageRule: RuleBillExcess, PaymentTermsDays: -1},
		{Currency: "USD", RatePerCostUSD: 1, OverageRule: RuleBillExcess, TermStart: day(2027, 5, 1), TermEnd: day(2027, 4, 1)},
	}
	for i, c := range bad {
		if c.Validate() == nil {
			t.Fatalf("case %d must be refused", i)
		}
	}
}

func TestViewOfWithoutAContractIsInactive(t *testing.T) {
	v, err := ViewOf(context.Background(), NewMem(), "org", time.Now())
	if err != nil || v.Active {
		t.Fatalf("%+v %v", v, err)
	}
}
