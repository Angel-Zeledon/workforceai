package postgres

import (
	"context"
	"encoding/json"
	"os"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Migration 1000: the rules that named admin or owner name "the direction"; the approvals still waiting close to their
// requester; running it again changes nothing; the approval keeps who its rule named and the level it reached.
func TestPGDelegationOfAuthorityMigration(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	owner := env.owner(t)
	exec := func(sql string, args ...any) {
		t.Helper()
		if _, err := owner.Exec(ctx, sql, args...); err != nil {
			t.Fatalf("%s: %v", sql, err)
		}
	}
	rules := `{"governance":{"amount_tiers":[{"amount_above":10000,"role":"admin"},{"amount_above":50000,"role":"owner","approver":{"kind":"budget_owner"}}],
		"action_roles":[{"action":"email.send","role":"admin"}]}}`
	exec(`INSERT INTO org_settings (org_id, rules) VALUES ('org-a', $1::jsonb) ON CONFLICT (org_id) DO UPDATE SET rules = EXCLUDED.rules`, rules)
	exec(`INSERT INTO approvals (id, org_id, task_id, agent_id, action, title, risk, status, requested_by, no_self_approval)
		VALUES ('ap-old','org-a','t','a','pay','Pagar','low','pending','u-ana', false), ('ap-system','org-a','t','a','pay','Pagar','low','pending','', false)`)

	up, err := migrationsFS.ReadFile("migrations/1000_delegation_of_authority.sql")
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 2; i++ { // idempotent
		exec(string(up))
	}
	var raw []byte
	if err := owner.QueryRow(ctx, `SELECT rules FROM org_settings WHERE org_id='org-a'`).Scan(&raw); err != nil {
		t.Fatal(err)
	}
	var got struct {
		Governance struct {
			Tiers []struct {
				Role     string `json:"role"`
				Approver struct {
					Kind string `json:"kind"`
				} `json:"approver"`
			} `json:"amount_tiers"`
			Actions []struct {
				Approver struct {
					Kind string `json:"kind"`
				} `json:"approver"`
			} `json:"action_roles"`
		} `json:"governance"`
	}
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatal(err)
	}
	g := got.Governance
	if len(g.Tiers) != 2 || g.Tiers[0].Approver.Kind != "direction" || g.Tiers[0].Role != "admin" {
		t.Fatalf("a legacy tier becomes the direction, keeping its role: %+v", g.Tiers)
	}
	if g.Tiers[1].Approver.Kind != "budget_owner" {
		t.Fatalf("a tier that already names an approver is left alone: %+v", g.Tiers)
	}
	if len(g.Actions) != 1 || g.Actions[0].Approver.Kind != "direction" {
		t.Fatalf("a legacy action rule becomes the direction: %+v", g.Actions)
	}
	var noSelf, sysNoSelf bool
	_ = owner.QueryRow(ctx, `SELECT no_self_approval FROM approvals WHERE id='ap-old'`).Scan(&noSelf)
	_ = owner.QueryRow(ctx, `SELECT no_self_approval FROM approvals WHERE id='ap-system'`).Scan(&sysNoSelf)
	if !noSelf || sysNoSelf {
		t.Fatalf("pending approvals asked by a person close to them: %v, the system's stay: %v", noSelf, sysNoSelf)
	}

	// the store keeps what the approval needs to escalate
	ap := domain.Approval{ID: "ap-new", TaskID: "t", AgentID: "a", Action: "pay", Title: "Pagar", Risk: "low", Status: domain.ApprovalPending,
		CreatedAt: time.Now().UTC(), RequiredApprovals: 1, ApproverKind: "budget_owner", ApproverRef: "", DeadlineHours: 24, Levels: 3, Chain: []domain.ApprovalLevel{{Kind: "dept_lead"}, {Kind: "position", Ref: "pos-1", Label: "Jefe de compras"}},
		Decisions: []domain.ApprovalDecision{{By: "u-x", Via: "external_system", ExternalRef: "PO-1", Authority: "budget_owner@0", Level: 1}}}
	if err := st.CreateApproval(ctx, "org-a", ap); err != nil {
		t.Fatal(err)
	}
	ap.EscalationLevel = 2
	if err := st.UpdateApproval(ctx, "org-a", ap); err != nil {
		t.Fatal(err)
	}
	back, err := st.GetApproval(ctx, "org-a", "ap-new")
	if err != nil {
		t.Fatal(err)
	}
	if back.ApproverKind != "budget_owner" || back.DeadlineHours != 24 || back.Levels != 3 || back.EscalationLevel != 2 ||
		len(back.Decisions) != 1 || back.Decisions[0].Via != "external_system" || back.Decisions[0].Authority != "budget_owner@0" {
		t.Fatalf("approval = %+v", back)
	}
	if len(back.Chain) != 2 || back.Chain[1].Ref != "pos-1" || back.Chain[1].Label != "Jefe de compras" || back.Decisions[0].Level != 1 {
		t.Fatalf("the chain of levels is stored with the approval: %+v", back.Chain)
	}
	ap.EscalationLevel = 1 // never goes back
	if err := st.UpdateApproval(ctx, "org-a", ap); err != nil {
		t.Fatal(err)
	}
	if back, _ = st.GetApproval(ctx, "org-a", "ap-new"); back.EscalationLevel != 2 {
		t.Fatalf("level went back to %d", back.EscalationLevel)
	}

	down, err := os.ReadFile("../../../migrations/down/1000_delegation_of_authority_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	exec(string(down))
	var n int
	_ = owner.QueryRow(ctx, `SELECT count(*) FROM information_schema.columns WHERE table_name='approvals' AND column_name IN ('approver_kind','levels','escalation_level')`).Scan(&n)
	if n != 0 {
		t.Fatalf("down left %d columns", n)
	}
	exec(string(up))
}

// Migration 1001: the budget owners are per organization (row level security), replaced when set again, and gone with the down migration.
func TestPGBudgetOwners(t *testing.T) {
	env := testStore(t)
	st := env.Store
	ctx := context.Background()
	seedOrg(t, st, "org-a")
	seedOrg(t, st, "org-b")
	bo := &BudgetOwnersStore{S: st}
	if err := bo.SetBudgetOwner(ctx, "org-a", "d-1", "u-1", "u-dir"); err != nil {
		t.Fatal(err)
	}
	if err := bo.SetBudgetOwner(ctx, "org-a", "d-1", "u-2", "u-dir"); err != nil {
		t.Fatal(err)
	}
	if err := bo.SetBudgetOwner(ctx, "org-b", "d-1", "u-9", "u-dir"); err != nil {
		t.Fatal(err)
	}
	a, err := bo.ListBudgetOwners(ctx, "org-a")
	if err != nil || len(a) != 1 || a["d-1"] != "u-2" {
		t.Fatalf("org-a = %v %v", a, err)
	}
	if b, _ := bo.ListBudgetOwners(ctx, "org-b"); b["d-1"] != "u-9" || len(b) != 1 {
		t.Fatalf("org-b = %v", b)
	}
	if err := bo.ClearBudgetOwner(ctx, "org-a", "d-1"); err != nil {
		t.Fatal(err)
	}
	if a, _ = bo.ListBudgetOwners(ctx, "org-a"); len(a) != 0 {
		t.Fatalf("cleared = %v", a)
	}
	owner := env.owner(t)
	var forced bool
	_ = owner.QueryRow(ctx, `SELECT relforcerowsecurity FROM pg_class WHERE relname='department_budget_owners'`).Scan(&forced)
	if !forced {
		t.Error("row level security is not forced")
	}
	down, err := os.ReadFile("../../../migrations/down/1001_budget_owners_down.sql")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := owner.Exec(ctx, string(down)); err != nil {
		t.Fatal(err)
	}
	var reg *string
	_ = owner.QueryRow(ctx, `SELECT to_regclass('department_budget_owners')::text`).Scan(&reg)
	if reg != nil {
		t.Fatalf("down left the table: %s", *reg)
	}
	up, _ := migrationsFS.ReadFile("migrations/1001_budget_owners.sql")
	if _, err := owner.Exec(ctx, string(up)); err != nil {
		t.Fatal(err)
	}
}
