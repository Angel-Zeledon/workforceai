package domain

import (
	"testing"
	"time"
)

func TestBudgetPeriodMonthlyAndFiscalYear(t *testing.T) {
	now := time.Date(2026, 12, 7, 10, 0, 0, 0, time.UTC)
	m := BudgetPeriod{}.Normal()
	if m.Kind != PeriodMonthly || !m.Start(now).Equal(time.Date(2026, 12, 1, 0, 0, 0, 0, time.UTC)) || !m.End(now).Equal(time.Date(2027, 1, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("monthly: %+v", m)
	}
	fy := BudgetPeriod{Kind: PeriodFiscalYear, StartMonth: 4}
	if s := fy.Start(now); !s.Equal(time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("fiscal year that began this year: %v", s)
	}
	early := time.Date(2026, 2, 3, 0, 0, 0, 0, time.UTC) // before April: the year began last April
	if s, e := fy.Start(early), fy.End(early); !s.Equal(time.Date(2025, 4, 1, 0, 0, 0, 0, time.UTC)) || !e.Equal(time.Date(2026, 4, 1, 0, 0, 0, 0, time.UTC)) {
		t.Fatalf("fiscal year across the new year: %v %v", s, e)
	}
	if ms := fy.Months(now); len(ms) != 9 || !ms[0].Equal(fy.Start(now)) { // April..December
		t.Fatalf("months aggregated: %v", ms)
	}
	if (BudgetPeriod{Kind: PeriodFiscalYear, StartMonth: 0}).Valid() || !(BudgetPeriod{Kind: PeriodMonthly}).Valid() || (BudgetPeriod{Kind: "x"}).Valid() {
		t.Fatal("validation")
	}
	if NormalCapMode("") != CapModeApprove || NormalCapMode("zzz") != CapModeApprove || NormalCapMode(CapModeStop) != CapModeStop {
		t.Fatal("the default mode is approve")
	}
}
