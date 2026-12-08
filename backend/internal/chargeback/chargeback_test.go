package chargeback

import (
	"context"
	"encoding/csv"
	"encoding/json"
	"errors"
	"strings"
	"sync"
	"testing"
	"time"

	"aiworkforce/backend/internal/contract"
)

type fakeSrc struct {
	mu     sync.Mutex
	depts  []Dept
	uses   []timedUse
	office map[string]string
}

type timedUse struct {
	Use
	TS time.Time
}

func (f *fakeSrc) Departments(context.Context, string) ([]Dept, error) { return f.depts, nil }
func (f *fakeSrc) Usage(_ context.Context, _ string, from, to time.Time) ([]Use, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	var out []Use
	for _, u := range f.uses {
		if !u.TS.Before(from) && u.TS.Before(to) {
			out = append(out, u.Use)
		}
	}
	return out, nil
}
func (f *fakeSrc) AgentOffice(_ context.Context, _, a string) string { return f.office[a] }
func (f *fakeSrc) AgentName(_ context.Context, _, a string) string   { return "Agente " + a }
func (f *fakeSrc) add(ts time.Time, agent, office string, usd float64) {
	f.mu.Lock()
	f.uses = append(f.uses, timedUse{Use{AgentID: agent, OfficeID: office, CostUSD: usd}, ts})
	f.mu.Unlock()
}

type auditRec struct{ actions []string }

func setup(t *testing.T, rate float64) (*Service, *fakeSrc, *auditRec) {
	t.Helper()
	src := &fakeSrc{
		depts: []Dept{{ID: GeneralID, Name: "General", Headcount: 100}, {ID: "fin", Name: "Finanzas", Headcount: 30},
			{ID: "ven", Name: "Ventas", Headcount: 10, ParentID: ""}, {ID: "rh", Name: "RR. HH.", Headcount: 60}},
		office: map[string]string{"a-fin": "fin", "a-ven": "ven", "a-gen": GeneralID},
	}
	cs := contract.NewMem()
	if err := cs.PutContract(context.Background(), contract.Contract{OrgID: "o", Currency: "MXN", RatePerCostUSD: rate, OverageRule: contract.RuleBillExcess}); err != nil {
		t.Fatal(err)
	}
	au := &auditRec{}
	now := time.Date(2026, 12, 8, 10, 0, 0, 0, time.UTC)
	svc := &Service{Store: NewMem(), Src: src, Contracts: cs, Now: func() time.Time { return now },
		Audit: func(_ context.Context, _, action, _, id string, d map[string]any) {
			au.actions = append(au.actions, action+":"+id)
		}}
	return svc, src, au
}

var nov = time.Date(2026, 11, 10, 12, 0, 0, 0, time.UTC)

func deptOf(r Report, id string) DeptLine {
	for _, d := range r.Depts {
		if d.ID == id {
			return d
		}
	}
	return DeptLine{}
}

func TestApportionAddsUpAndTiesAreStable(t *testing.T) {
	got := Apportion(100, map[string]int64{"a": 1, "b": 1, "c": 1}, []string{"a", "b", "c"})
	if got["a"] != 34 || got["b"] != 33 || got["c"] != 33 {
		t.Fatalf("largest remainder, ties by order: %v", got)
	}
	got = Apportion(1000001, map[string]int64{"x": 7, "y": 13, "z": 29}, []string{"x", "y", "z"})
	if got["x"]+got["y"]+got["z"] != 1000001 {
		t.Fatalf("parts must add up: %v", got)
	}
	if Apportion(100, map[string]int64{"a": 0}, []string{"a"}) != nil || Apportion(0, map[string]int64{"a": 1}, []string{"a"}) != nil {
		t.Fatal("nothing to split by or nothing to split gives nil")
	}
}

func TestReportIsInContractCurrencyAndSplitByAgent(t *testing.T) {
	svc, src, _ := setup(t, 20) // 1 USD of cost = 20 MXN
	src.add(nov, "a-fin", "", 1.50)
	src.add(nov, "a-fin", "fin", 0.50)
	src.add(nov, "a-ven", "ven", 2)
	r, err := svc.Report(context.Background(), "o", "2026-11")
	if err != nil {
		t.Fatal(err)
	}
	if r.Currency != "MXN" || r.Status != StatusOpen {
		t.Fatalf("%+v", r)
	}
	if d := deptOf(r, "fin"); d.Direct != 40 || d.Total != 40 {
		t.Fatalf("2 USD of cost x 20: %+v", d)
	}
	if d := deptOf(r, "ven"); d.Direct != 40 {
		t.Fatalf("%+v", d)
	}
	var fin int
	for _, l := range r.Lines {
		if l.DepartmentID == "fin" && l.Kind == KindAgents && l.AgentID == "a-fin" && l.AgentName == "Agente a-fin" && l.Amount == 40 {
			fin++
		}
	}
	if fin != 1 {
		t.Fatalf("one line per agent and kind: %+v", r.Lines)
	}
	if r.Total != 80 {
		t.Fatalf("total %v", r.Total)
	}
}

func TestNoContractNoReport(t *testing.T) {
	svc, _, _ := setup(t, 1)
	svc.Contracts = contract.NewMem()
	if _, err := svc.Report(context.Background(), "o", "2026-11"); !errors.Is(err, ErrNoContract) {
		t.Fatalf("without a contract there is no unit to show: %v", err)
	}
}

func TestSharedCostRules(t *testing.T) {
	ctx := context.Background()
	for _, tc := range []struct {
		rule         SharedRule
		fin, ven, rh float64
		gen, unalloc float64
		description  string
	}{
		// direct: fin 30, ven 10, rh 0 ; General's own: 100 (cost x1)
		{RuleNone, 30, 10, 0, 100, 100, "not allocated: it stays on General"},
		{RuleByUsage, 30 + 75, 10 + 25, 0, 0, 0, "by usage 3:1"},
		{RuleByHeadcount, 30 + 30, 10 + 10, 60, 0, 0, "by headcount 30:10:60"},
	} {
		svc, src, _ := setup(t, 1)
		src.add(nov, "a-fin", "", 30)
		src.add(nov, "a-ven", "", 10)
		src.add(nov, "a-gen", "", 100)
		if err := svc.SetRule(ctx, "o", tc.rule, "u"); err != nil {
			t.Fatal(err)
		}
		r, err := svc.Report(ctx, "o", "2026-11")
		if err != nil {
			t.Fatal(err)
		}
		if deptOf(r, "fin").Total != tc.fin || deptOf(r, "ven").Total != tc.ven || deptOf(r, "rh").Total != tc.rh || deptOf(r, GeneralID).Total != tc.gen {
			t.Fatalf("%s: %+v", tc.description, r.Depts)
		}
		if r.SharedPool != 100 || r.Unallocated != tc.unalloc {
			t.Fatalf("%s: pool %v unallocated %v", tc.description, r.SharedPool, r.Unallocated)
		}
		if r.Total != 140 {
			t.Fatalf("%s: allocating never changes the total: %v", tc.description, r.Total)
		}
	}
}

func TestSharedCostWithNothingToWeighStaysOnGeneral(t *testing.T) {
	svc, src, _ := setup(t, 1)
	src.add(nov, "a-gen", "", 50) // nobody else consumed anything
	_ = svc.SetRule(context.Background(), "o", RuleByUsage, "u")
	r, _ := svc.Report(context.Background(), "o", "2026-11")
	if deptOf(r, GeneralID).Total != 50 || r.Unallocated != 50 {
		t.Fatalf("%+v", r)
	}
}

func TestCostCentresGroupAndFallBackToTheOrgChart(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 1)
	svc.Legacy = func(context.Context, string) map[string]string { return map[string]string{"ven": "CC-LEG"} }
	src.add(nov, "a-fin", "", 10)
	src.add(nov, "a-ven", "", 5)
	if _, err := svc.SetCentre(ctx, "o", "fin", "CC-100", "6100", "u"); err != nil {
		t.Fatal(err)
	}
	if _, err := svc.SetCentre(ctx, "o", "rh", "CC-100", "", "u"); err != nil {
		t.Fatal(err)
	}
	r, _ := svc.Report(ctx, "o", "2026-11")
	if d := deptOf(r, "fin"); d.Centre != "CC-100" || d.GLAccount != "6100" {
		t.Fatalf("%+v", d)
	}
	if deptOf(r, "ven").Centre != "CC-LEG" {
		t.Fatal("the code of the org chart shows while Finance has set none")
	}
	if r.Missing != 0 {
		t.Fatalf("everything with an amount has a centre: %d", r.Missing)
	}
	var cc *CentreTotal
	for i := range r.Centres {
		if r.Centres[i].Code == "CC-100" {
			cc = &r.Centres[i]
		}
	}
	if cc == nil || cc.Total != 10 || cc.GLAccount != "6100" || len(cc.Departments) != 2 {
		t.Fatalf("departments with the same code add up: %+v", r.Centres)
	}
	if _, err := svc.SetCentre(ctx, "o", "fin", "bad code!", "", "u"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("code is validated: %v", err)
	}
	if _, err := svc.SetCentre(ctx, "o", "nope", "CC-1", "", "u"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("unknown department: %v", err)
	}
	if _, err := svc.SetCentre(ctx, "o", "fin", "", "9", "u"); err != nil {
		t.Fatal(err)
	}
	r, _ = svc.Report(ctx, "o", "2026-11")
	if deptOf(r, "fin").Centre != "" || r.Missing != 1 {
		t.Fatalf("an empty code removes the centre: %+v missing=%d", deptOf(r, "fin"), r.Missing)
	}
}

func TestCloseFreezesAndLaterUsageGoesToTheNextPeriod(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 2)
	src.add(nov, "a-fin", "", 10)
	if _, err := svc.Close(ctx, "o", "2026-12", "fin-user"); !errors.Is(err, ErrNotEnded) {
		t.Fatalf("a month that has not ended cannot be closed: %v", err)
	}
	closed, err := svc.Close(ctx, "o", "2026-11", "fin-user")
	if err != nil {
		t.Fatal(err)
	}
	if closed.Status != StatusClosed || closed.ClosedBy != "fin-user" || closed.ClosedAt == nil || closed.Total != 20 {
		t.Fatalf("%+v", closed)
	}
	if _, err := svc.Close(ctx, "o", "2026-11", "x"); !errors.Is(err, ErrAlreadyClosed) {
		t.Fatalf("close twice: %v", err)
	}
	// more usage of November arrives after the close, and the contract rate changes
	src.add(nov, "a-fin", "", 5)
	cs := svc.Contracts.(*contract.Mem)
	_ = cs.PutContract(ctx, contract.Contract{OrgID: "o", Currency: "MXN", RatePerCostUSD: 50, OverageRule: contract.RuleBillExcess})
	again, _ := svc.Report(ctx, "o", "2026-11")
	if again.Total != 20 || again.Status != StatusClosed || deptOf(again, "fin").Total != 20 {
		t.Fatalf("the closed month does not move: %+v", again)
	}
	// ... and only the usage that arrived late lands in the next period (the new rate changes nothing of the old month)
	dec := time.Date(2026, 12, 3, 0, 0, 0, 0, time.UTC)
	src.add(dec, "a-ven", "", 1)
	next, _ := svc.Report(ctx, "o", "2026-12")
	if d := deptOf(next, "fin"); d.Late != 250 || d.Total != 250 { // 5 USD late, at today's 50
		t.Fatalf("late usage goes to the next period: %+v", d)
	}
	if d := deptOf(next, "ven"); d.Direct != 50 || d.Late != 0 {
		t.Fatalf("%+v", d)
	}
}

func TestReopenNeedsAReasonIsAuditedAndOnlyTheLatest(t *testing.T) {
	ctx := context.Background()
	svc, src, au := setup(t, 1)
	src.add(nov, "a-fin", "", 10)
	oct := time.Date(2026, 10, 5, 0, 0, 0, 0, time.UTC)
	src.add(oct, "a-fin", "", 3)
	for _, p := range []string{"2026-10", "2026-11"} {
		if _, err := svc.Close(ctx, "o", p, "boss"); err != nil {
			t.Fatal(err)
		}
	}
	if err := svc.Reopen(ctx, "o", "2026-11", "  ", "boss"); !errors.Is(err, ErrInvalid) {
		t.Fatalf("a reason is required: %v", err)
	}
	if err := svc.Reopen(ctx, "o", "2026-10", "se omitió una factura", "boss"); !errors.Is(err, ErrNotLatest) {
		t.Fatalf("only the latest closed month opens: %v", err)
	}
	if err := svc.Reopen(ctx, "o", "2026-09", "motivo valido", "boss"); !errors.Is(err, ErrNotClosed) {
		t.Fatalf("%v", err)
	}
	if err := svc.Reopen(ctx, "o", "2026-11", "se omitió una factura", "boss"); err != nil {
		t.Fatal(err)
	}
	r, _ := svc.Report(ctx, "o", "2026-11")
	if r.Status != StatusOpen {
		t.Fatalf("it is live again: %+v", r)
	}
	log, _ := svc.Store.Log(ctx, "o")
	var reopen *LogEntry
	for i := range log {
		if log[i].Action == "reopen" {
			reopen = &log[i]
		}
	}
	if reopen == nil || reopen.Reason != "se omitió una factura" || reopen.Actor != "boss" || reopen.Period != "2026-11" || len(log) != 3 {
		t.Fatalf("log: %+v", log)
	}
	want := []string{"chargeback.period_closed:2026-10", "chargeback.period_closed:2026-11", "chargeback.period_reopened:2026-11"}
	if strings.Join(au.actions, ",") != strings.Join(want, ",") {
		t.Fatalf("audit: %v", au.actions)
	}
	if _, err := svc.Closed(ctx, "o", "2026-11"); !errors.Is(err, ErrNotClosed) {
		t.Fatalf("an open period is not exported: %v", err)
	}
}

func TestExportCSVAndJSON(t *testing.T) {
	ctx := context.Background()
	svc, src, _ := setup(t, 1)
	src.add(nov, "a-fin", "", 12.345)
	src.add(nov, "a-ven", "", 7)
	_, _ = svc.SetCentre(ctx, "o", "fin", "CC-100", "6100", "u")
	_, _ = svc.SetCentre(ctx, "o", "ven", "CC-200", "", "u")
	if _, err := svc.Close(ctx, "o", "2026-11", "u"); err != nil {
		t.Fatal(err)
	}
	r, err := svc.Closed(ctx, "o", "2026-11")
	if err != nil {
		t.Fatal(err)
	}
	b, err := r.CSV()
	if err != nil {
		t.Fatal(err)
	}
	rows, err := csv.NewReader(strings.NewReader(string(b))).ReadAll()
	if err != nil {
		t.Fatal(err)
	}
	if strings.Join(rows[0], ",") != "period,cost_centre,gl_account,department,amount,currency" {
		t.Fatalf("header %v", rows[0])
	}
	if len(rows) != 3 { // header + the two departments with an amount
		t.Fatalf("%v", rows)
	}
	if strings.Join(rows[1], "|") != "2026-11|CC-100|6100|Finanzas|12.35|MXN" {
		t.Fatalf("row %v", rows[1])
	}
	if strings.Join(rows[2], "|") != "2026-11|CC-200||Ventas|7.00|MXN" {
		t.Fatalf("row %v", rows[2])
	}
	j, err := r.JSON()
	if err != nil {
		t.Fatal(err)
	}
	var doc struct {
		Period   string
		Currency string
		Rows     []map[string]any
	}
	if err := json.Unmarshal(j, &doc); err != nil {
		t.Fatal(err)
	}
	if doc.Period != "2026-11" || doc.Currency != "MXN" || len(doc.Rows) != 2 || doc.Rows[0]["cost_centre"] != "CC-100" || doc.Rows[0]["amount"].(float64) != 12.35 {
		t.Fatalf("%s", j)
	}
	for _, k := range ExportColumns {
		if _, ok := doc.Rows[0][k]; !ok {
			t.Fatalf("the JSON row has the column %s: %v", k, doc.Rows[0])
		}
	}
	// a department named like a formula cannot run in the spreadsheet
	r.Depts[1].Name = "=HYPERLINK(\"x\")"
	b, _ = r.CSV()
	if !strings.Contains(string(b), "'=HYPERLINK") {
		t.Fatalf("%s", b)
	}
}

func TestRestrictKeepsOnlyTheBranch(t *testing.T) {
	svc, src, _ := setup(t, 1)
	src.add(nov, "a-fin", "", 10)
	src.add(nov, "a-ven", "", 5)
	src.add(nov, "a-gen", "", 4)
	_ = svc.SetRule(context.Background(), "o", RuleByHeadcount, "u")
	r, _ := svc.Report(context.Background(), "o", "2026-11")
	only := r.Restrict(map[string]bool{"fin": true})
	if len(only.Depts) != 1 || only.Depts[0].ID != "fin" || only.SharedPool != 0 || len(only.Centres) != 0 {
		t.Fatalf("%+v", only)
	}
	for _, l := range only.Lines {
		if l.DepartmentID != "fin" {
			t.Fatalf("another department's line leaked: %+v", l)
		}
	}
	if only.Total != only.Depts[0].Total {
		t.Fatalf("%v", only.Total)
	}
}

func TestBadPeriods(t *testing.T) {
	svc, _, _ := setup(t, 1)
	for _, p := range []string{"", "2026-13", "26-01", "2026-1", "2026-11-01"} {
		if _, err := svc.Report(context.Background(), "o", p); !errors.Is(err, ErrInvalid) {
			t.Fatalf("%q: %v", p, err)
		}
	}
	if Previous("2026-01") != "2025-12" {
		t.Fatal(Previous("2026-01"))
	}
}
