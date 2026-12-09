package chargeback

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math/rand"
	"strings"
	"sync"
	"testing"
)

// Tests that try to break «Imputación»: rounding, shares that do not add up, closing twice (also at the same time),
// editing after the close, a department change in the middle of the month, and the export leaking our cost.

func sumCents(xs ...float64) int64 {
	var s int64
	for _, x := range xs {
		s += cents(x)
	}
	return s
}

func TestEveryFigureAddsUpToTheCentWhateverTheRuleAndTheRate(t *testing.T) {
	ctx := context.Background()
	rnd := rand.New(rand.NewSource(7))
	for _, rule := range []SharedRule{RuleNone, RuleByUsage, RuleByHeadcount} {
		for _, rate := range []float64{1, 0.333, 17.77, 19.9999, 3.14159} {
			svc, src, _ := setup(t, rate)
			for i := 0; i < 60; i++ {
				agent := []string{"a-fin", "a-ven", "a-gen", "a-x", "a-y"}[rnd.Intn(5)]
				office := []string{"", "fin", "ven", "rh", GeneralID, "borrado"}[rnd.Intn(6)] // "borrado": an office that no longer exists
				src.add(nov, agent, office, rnd.Float64()*0.37)
			}
			_, _ = svc.SetCentre(ctx, "o", "ven", "CC-1", "", "u") // two departments, one centre
			_ = svc.SetRule(ctx, "o", rule, "u")
			r, err := svc.Report(ctx, "o", "2026-11")
			if err != nil {
				t.Fatal(err)
			}
			var depts, centres, lines, rows int64
			for _, d := range r.Depts {
				depts += cents(d.Total)
				if cents(d.Total) != sumCents(d.Direct, d.Shared, d.Late) {
					t.Fatalf("%s/%v: %s does not add up: %+v", rule, rate, d.ID, d)
				}
			}
			for _, c := range r.Centres {
				centres += cents(c.Total)
			}
			for _, l := range r.Lines {
				lines += cents(l.Amount)
			}
			for _, x := range r.Rows() {
				rows += cents(x.Amount)
			}
			total := cents(r.Total)
			if depts != total || lines != total || rows != total {
				t.Fatalf("%s/%v: total %d departments %d lines %d export %d", rule, rate, total, depts, lines, rows)
			}
			// the departments with a centre add up to the centres; General and the rest have none
			var withCentre int64
			for _, d := range r.Depts {
				if d.Centre != "" {
					withCentre += cents(d.Total)
				}
			}
			if withCentre != centres {
				t.Fatalf("%s/%v: centres %d vs departments with a centre %d", rule, rate, centres, withCentre)
			}
			if rule != RuleNone && cents(r.Unallocated) != 0 {
				t.Fatalf("%s: with weights nothing stays unallocated: %v", rule, r.Unallocated)
			}
		}
	}
}

func TestApportionNeverLosesACentWithOddWeights(t *testing.T) {
	rnd := rand.New(rand.NewSource(3))
	for i := 0; i < 500; i++ {
		n := 1 + rnd.Intn(9)
		w := map[string]int64{}
		var order []string
		var sum int64
		for j := 0; j < n; j++ {
			id := fmt.Sprintf("d%d", j)
			order = append(order, id)
			w[id] = int64(rnd.Intn(5)) // many zeros
			sum += w[id]
		}
		total := int64(rnd.Intn(1000003))
		got := Apportion(total, w, order)
		if sum == 0 || total == 0 {
			if got != nil {
				t.Fatalf("nothing to weigh gives nil: %v", got)
			}
			continue
		}
		var s int64
		for id, v := range got {
			s += v
			if v < 0 || (w[id] == 0 && v != 0) {
				t.Fatalf("a department with no weight gets nothing, nobody gets negative: %s=%d", id, v)
			}
		}
		if s != total {
			t.Fatalf("%d split into %v adds %d", total, got, s)
		}
	}
	if got := Apportion(100, map[string]int64{"a": -5, "b": 0}, []string{"a", "b"}); got != nil {
		t.Fatalf("negative weights are not a split: %v", got)
	}
}

func TestClosingAtTheSameTimeClosesOnce(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 1)
	src.add(nov, "a-fin", "", 10)
	var wg sync.WaitGroup
	var mu sync.Mutex
	ok, dup := 0, 0
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func(i int) {
			defer wg.Done()
			_, err := svc.Close(ctx, "o", "2026-11", fmt.Sprintf("u%d", i))
			mu.Lock()
			defer mu.Unlock()
			switch {
			case err == nil:
				ok++
			case errors.Is(err, ErrAlreadyClosed):
				dup++
			default:
				t.Errorf("%v", err)
			}
		}(i)
	}
	wg.Wait()
	if ok != 1 || dup != 7 {
		t.Fatalf("one close wins: %d ok, %d already closed", ok, dup)
	}
	log, _ := svc.Store.Log(ctx, "o")
	if len(log) != 1 {
		t.Fatalf("one close in the history: %+v", log)
	}
}

func TestEditingAfterTheCloseNeverMovesTheClosedMonthOrItsExport(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 2)
	src.add(nov, "a-fin", "", 10)
	src.add(nov, "a-gen", "", 4)
	_, _ = svc.SetCentre(ctx, "o", "fin", "CC-100", "6100", "u")
	_ = svc.SetRule(ctx, "o", RuleByUsage, "u")
	if _, err := svc.Close(ctx, "o", "2026-11", "u"); err != nil {
		t.Fatal(err)
	}
	before, _ := svc.Closed(ctx, "o", "2026-11")
	csvBefore, _ := before.CSV()
	jsonBefore, _ := before.JSON()

	// the centre, the rule, the headcount and the departments all change afterwards
	_, _ = svc.SetCentre(ctx, "o", "fin", "CC-999", "9999", "u2")
	_ = svc.SetRule(ctx, "o", RuleByHeadcount, "u2")
	src.depts = src.depts[:2] // two departments disappear
	src.office["a-fin"] = "ven"

	live, _ := svc.Report(ctx, "o", "2026-11")
	after, _ := svc.Closed(ctx, "o", "2026-11")
	csvAfter, _ := after.CSV()
	jsonAfter, _ := after.JSON()
	if string(csvBefore) != string(csvAfter) || string(jsonBefore) != string(jsonAfter) {
		t.Fatalf("the export of a closed month moved:\n%s\n%s", csvBefore, csvAfter)
	}
	lb, _ := json.Marshal(before)
	ll, _ := json.Marshal(live)
	if string(lb) != string(ll) {
		t.Fatalf("the report of a closed month moved:\n%s\n%s", lb, ll)
	}
	if !strings.Contains(string(csvAfter), "CC-100") || strings.Contains(string(csvAfter), "CC-999") {
		t.Fatalf("%s", csvAfter)
	}
}

func TestADepartmentMovedInTheMiddleOfTheMonth(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 1)
	// the request says which office caused the usage: it stays there even if the agent moved later
	src.add(nov, "a-fin", "fin", 10)
	src.add(nov, "a-fin", "", 5) // no office on the ledger: the agent's office when the month is read
	src.office["a-fin"] = "ven"  // the agent changes department in the middle of the month
	r, _ := svc.Report(ctx, "o", "2026-11")
	if d := deptOf(r, "fin"); d.Direct != 10 {
		t.Fatalf("the usage tagged with its office does not follow the agent: %+v", d)
	}
	if d := deptOf(r, "ven"); d.Direct != 5 {
		t.Fatalf("untagged usage follows the agent's office: %+v", d)
	}
	if r.Total != 15 {
		t.Fatalf("a move never changes the total: %v", r.Total)
	}
	// once closed, a later move changes nothing
	if _, err := svc.Close(ctx, "o", "2026-11", "u"); err != nil {
		t.Fatal(err)
	}
	src.office["a-fin"] = "rh"
	again, _ := svc.Report(ctx, "o", "2026-11")
	if deptOf(again, "ven").Direct != 5 || deptOf(again, "rh").Direct != 0 {
		t.Fatalf("closed: %+v", again.Depts)
	}
}

func TestTheExportNeverShowsOurCost(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 20)
	src.add(nov, "a-fin", "", 0.123457) // our cost in USD
	src.add(nov, "a-ven", "", 3.141593)
	if _, err := svc.Close(ctx, "o", "2026-11", "u"); err != nil {
		t.Fatal(err)
	}
	r, _ := svc.Closed(ctx, "o", "2026-11")
	c, _ := r.CSV()
	j, _ := r.JSON()
	snap, _ := json.Marshal(r)
	for _, doc := range []string{string(c), string(j), string(snap)} {
		for _, bad := range []string{"0.123457", "3.141593", "cost_usd", "CostUSD", "\"rate\"", "rate_per", " 20,"} {
			if strings.Contains(doc, bad) {
				t.Fatalf("our internal cost or rate leaked (%q):\n%s", bad, doc)
			}
		}
	}
	if !strings.Contains(string(c), "|") && !strings.Contains(string(c), "2.47") { // 0.123457 x 20 = 2.469 -> 2.47
		t.Fatalf("the amount is in the sale unit: %s", c)
	}
}
