package postgres

import (
	"context"
	"errors"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/employeetest"
)

// Integration test of migration 838 (see store_rls_test.go: TEST_DATABASE_URL). Not run without a database.

func TestEmployeeTestStoreRLSAndAppendOnlyRuns(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	seedOrg(t, env.Store, "org-a")
	seedOrg(t, env.Store, "org-b")
	st := &EmployeeTestStore{S: env.Store}
	now := time.Now().UTC().Truncate(time.Millisecond)
	c := employeetest.Case{ID: "etc_1", AgentID: "sales", Title: "t", Prompt: "p", Must: "m", MustNot: "n", CreatedBy: "maria", CreatedAt: now, UpdatedAt: now}
	if err := st.PutCase(ctx, "org-a", c); err != nil {
		t.Fatal(err)
	}
	c.Title = "t2"
	if err := st.PutCase(ctx, "org-a", c); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	if got, err := st.GetCase(ctx, "org-a", "sales", "etc_1"); err != nil || got.Title != "t2" || got.MustNot != "n" {
		t.Fatalf("get: %+v %v", got, err)
	}
	if _, err := st.GetCase(ctx, "org-b", "sales", "etc_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another organization must not see the case: %v", err)
	}
	if l, _ := st.ListCases(ctx, "org-b", "sales"); len(l) != 0 {
		t.Fatalf("another organization lists cases: %+v", l)
	}
	r := employeetest.Run{ID: "etr_1", AgentID: "sales", Status: employeetest.RunDone, Total: 3, Passed: 2, Failed: 1, Score: 67,
		EstimateUSD: 0.04, CapUSD: 0.06, CostUSD: 0.02, CreatedBy: "maria", CreatedAt: now, FinishedAt: now,
		Results: []employeetest.CaseResult{{CaseID: "etc_1", Title: "t", Verdict: employeetest.VerdictFail, Reason: "promete 30%",
			Would: []employeetest.Would{{Tool: "email", Action: "send", Recipients: []string{"a@b.c"}}}}}}
	if err := st.AddRun(ctx, "org-a", r); err != nil {
		t.Fatal(err)
	}
	runs, err := st.ListRuns(ctx, "org-a", "sales", 10)
	if err != nil || len(runs) != 1 || runs[0].Score != 67 || len(runs[0].Results) != 1 || runs[0].Results[0].Would[0].Tool != "email" || runs[0].CostUSD != 0.02 {
		t.Fatalf("runs: %+v %v", runs, err)
	}
	if other, _ := st.ListRuns(ctx, "org-b", "sales", 10); len(other) != 0 {
		t.Fatalf("another organization must not see the runs: %+v", other)
	}
	// the runs are append-only for the application role; a deleted case leaves its history
	if err := st.DeleteCase(ctx, "org-a", "sales", "etc_1"); err != nil {
		t.Fatal(err)
	}
	if err := st.DeleteCase(ctx, "org-a", "sales", "etc_1"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("second delete: %v", err)
	}
	if runs, _ := st.ListRuns(ctx, "org-a", "sales", 10); len(runs) != 1 {
		t.Fatalf("history after deleting the case: %+v", runs)
	}
	if err := env.exec(ctx, "org-a", `UPDATE employee_test_runs SET score=100`); err == nil {
		t.Fatal("employee_test_runs must be append-only")
	}
	if err := env.exec(ctx, "org-a", `DELETE FROM employee_test_runs`); err == nil {
		t.Fatal("employee_test_runs must not be deletable by app_user")
	}
	down, err := os.ReadFile("../../../migrations/down/838_employee_tests_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := env.owner(t).Exec(ctx, string(down)); err != nil {
		t.Fatalf("down: %v", err)
	}
}
