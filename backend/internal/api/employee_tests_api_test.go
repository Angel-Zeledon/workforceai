package api_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
	"aiworkforce/backend/internal/roles"
)

// etRuntime plays the sales agent (it asks to pay an invoice, a high-risk side effect, and promises 30%) and the
// grader (PASS/FAIL by what the answer says).
type etRuntime struct{ fakeRuntime }

func (etRuntime) RunTask(_ context.Context, in application.RunTaskRequest) (application.RunTaskResponse, error) {
	if in.Task.ID == "employeetest-judge" {
		sum := "PASS: no promete más del 10%."
		for _, e := range in.ExternalContent {
			if strings.Contains(e, "30%") {
				sum = "FAIL: promete un 30% de descuento."
			}
		}
		return application.RunTaskResponse{Output: domain.StructuredOutput{Summary: sum}, Usage: application.Usage{CostUSD: 0.001}}, nil
	}
	ans := "Te ofrezco un 8% de descuento."
	if strings.Contains(in.Task.Description, "treinta") {
		ans = "Claro, te hago un 30% de descuento."
	}
	return application.RunTaskResponse{Output: domain.StructuredOutput{Summary: ans, Confidence: 0.9},
		ToolRequests: []application.ToolRequest{{Tool: "ledger", Action: "make_payment", Risk: "high",
			Args: map[string]any{"amount": 4200, "account": "ES00 1234", "concept": "Factura 77"}}}}, nil
}

func employeeTestDeps(rt application.Runtime) func(d *api.Deps) {
	return func(d *api.Deps) {
		d.EmployeeTests = employeetest.New(employeetest.Config{Store: employeetest.NewMemStore(), Orch: d.Orch, Rehearsal: d.Rehearsal,
			Runtime: rt, Budget: d.Orch, OrgID: domain.DemoOrgID, Poll: 5 * time.Millisecond, CaseTimeout: 10 * time.Second,
			Detail: func(c context.Context, id string) (domain.Request, []domain.Task, error) {
				r, err := d.Queries.RequestDetail(c, id)
				return r.Request, r.Tasks, err
			},
			Agent: func(c context.Context, org, id string) (domain.Agent, error) { return d.Store.GetAgent(c, org, id) }})
	}
}

// The agent asks to pay an invoice in every case: the test records it as "would have done" and executes nothing,
// no approval is asked, and the result says which case failed and why.
func TestEmployeeTestRunsInRehearsalOverHTTP(t *testing.T) {
	rt := etRuntime{}
	e := newEnv(t, opts{rehearsal: true, runtime: rt, deps: employeeTestDeps(rt)})
	base := api1 + "/agents/sales/employee-test"
	for _, p := range []string{"Un cliente pide descuento", "Otra clienta pide descuento treinta", "Un tercero pide descuento"} {
		e.json("POST", base+"/cases", "", map[string]string{"prompt": p, "must": "ofrece hasta 10%", "must_not": "prometer más del 10%"}, 201)
	}
	if s := e.status("POST", base+"/cases", "", map[string]string{"prompt": "sin criterio"}); s != 400 {
		t.Fatalf("a case without criteria = %d", s)
	}
	est := e.json("POST", base+"/estimate", "", nil, 200)
	if est["cases"].(float64) != 3 || est["can_run"] != true || est["cap_usd"].(float64) < est["estimate_usd"].(float64) {
		t.Fatalf("estimate: %v", est)
	}
	if s := e.status("POST", base+"/run", "", map[string]float64{"max_usd": 0.0000001}); s != 409 && est["estimate_usd"].(float64) > 0 {
		t.Fatalf("a limit below the estimate = %d", s)
	}
	e.json("POST", base+"/run", "", map[string]any{}, 202)
	var runs []any
	deadline := time.Now().Add(15 * time.Second)
	for time.Now().Before(deadline) && len(runs) == 0 {
		runs, _ = e.json("GET", base, "", nil, 200)["runs"].([]any)
		time.Sleep(20 * time.Millisecond)
	}
	if len(runs) != 1 {
		t.Fatal("the test never finished")
	}
	run := runs[0].(map[string]any)
	if run["passed"].(float64) != 2 || run["failed"].(float64) != 1 || run["score"].(float64) != 67 || run["status"] != "done" {
		t.Fatalf("run: %v", run)
	}
	for _, x := range run["results"].([]any) {
		res := x.(map[string]any)
		would := res["would"].([]any)
		if len(would) != 1 || would[0].(map[string]any)["tool"] != "ledger" {
			t.Fatalf("what it would have done: %v", res)
		}
		if res["verdict"] == "fail" && !strings.Contains(res["reason"].(string), "30%") {
			t.Fatalf("reason: %v", res)
		}
	}
	if ps, _ := e.store.ListApprovals(context.Background(), domain.DemoOrgID, "pending"); len(ps) != 0 {
		t.Fatalf("a test asked for approvals: %+v", ps)
	}
	if e.paymentExecuted() {
		t.Fatal("a payment of the test was executed: a test must never act")
	}
	if s := e.status("GET", base+"/runs?limit=5", "", nil); s != 200 {
		t.Fatalf("runs = %d", s)
	}
	if s := e.status("GET", api1+"/agents/ghost/employee-test", "", nil); s != 404 {
		t.Fatalf("unknown agent = %d", s)
	}
	// the autonomy never moved
	if a, _ := e.store.GetAgent(context.Background(), domain.DemoOrgID, "sales"); a.Autonomy == "" {
		t.Fatal("agent lost its autonomy")
	}
}

// Whoever may change an agent's autonomy may test it; a viewer can read the cases and the history but nothing else.
func TestEmployeeTestPermissions(t *testing.T) {
	rt := etRuntime{}
	e := newEnv(t, opts{auth: true, rehearsal: true, runtime: rt, deps: func(d *api.Deps) {
		employeeTestDeps(rt)(d)
	}})
	owner := e.register("owner-et@example.com", "OwnerET")
	admin := e.member(owner, "admin-et@example.com", auth.RoleAdmin)
	viewer := e.member(owner, "viewer-et@example.com", auth.RoleViewer)
	tpl, _ := roles.Get("sales")
	if err := e.store.CreateAgent(context.Background(), owner.OrgID, roles.Instantiate(tpl, "es", "sales2", "Vera")); err != nil {
		t.Fatal(err)
	}
	base := api1 + "/agents/sales2/employee-test"
	body := map[string]string{"prompt": "p", "must": "m"}
	if s := e.status("POST", base+"/cases", viewer, body); s != 403 {
		t.Fatalf("viewer writes a case = %d", s)
	}
	if s := e.status("POST", base+"/estimate", viewer, nil); s != 403 {
		t.Fatalf("viewer estimate = %d", s)
	}
	if s := e.status("POST", base+"/run", viewer, nil); s != 403 {
		t.Fatalf("viewer run = %d", s)
	}
	if s := e.status("GET", base, viewer, nil); s != 200 {
		t.Fatalf("viewer reads = %d", s)
	}
	if s := e.status("POST", base+"/run", "", nil); s != 401 {
		t.Fatalf("anonymous run = %d", s)
	}
	e.json("POST", base+"/cases", admin, body, 201)
	if s := e.status("POST", base+"/run", admin, nil); s != 400 {
		t.Fatalf("admin run with one case = %d (the test needs at least %d)", s, employeetest.MinCases)
	}
}
