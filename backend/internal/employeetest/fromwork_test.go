package employeetest

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/domain"
)

func withApprovals(r *rig, aps map[string]ApprovalInfo) {
	r.svc.cfg.Approval = func(_ context.Context, _, id string) (ApprovalInfo, error) {
		a, ok := aps[id]
		if !ok {
			return ApprovalInfo{}, domain.ErrNotFound
		}
		return a, nil
	}
}

// Rule 1: approved and rejected outcomes of the agent's own work become cases with one click.
func TestCasesComeFromApprovedAndRejectedWork(t *testing.T) {
	r := newRig(t, func(string) string { return "ok" })
	at := time.Date(2026, 12, 1, 10, 0, 0, 0, time.UTC)
	done := at.Add(2 * time.Minute)
	quick := at.Add(2 * time.Second)
	withApprovals(r, map[string]ApprovalInfo{
		"ok":      {AgentID: "sales", Status: domain.ApprovalApproved, Title: "Enviar cotizacion a Acme", Prompt: "Mandale la cotizacion a Acme", CreatedAt: at, ResolvedAt: &done},
		"no":      {AgentID: "sales", Status: domain.ApprovalRejected, Title: "Descuento del 30%", Note: "demasiado", Prompt: "Dale descuento a Acme", CreatedAt: at, ResolvedAt: &done},
		"hasty":   {AgentID: "sales", Status: domain.ApprovalApproved, Title: "Algo", CreatedAt: at, ResolvedAt: &quick},
		"timeout": {AgentID: "sales", Status: domain.ApprovalRejected, Title: "Algo", Note: "sin respuesta: tiempo agotado", CreatedAt: at, ResolvedAt: &done},
		"open":    {AgentID: "sales", Status: domain.ApprovalPending, Title: "Algo", CreatedAt: at},
		"other":   {AgentID: "legal", Status: domain.ApprovalApproved, Title: "Algo", CreatedAt: at, ResolvedAt: &done},
	})
	ctx := context.Background()
	c, err := r.svc.CaseFromApproval(ctx, "maria", "sales", "ok")
	if err != nil || c.Source != SourceApproved || c.OriginRef != "ok" || c.Must == "" || c.MustNot != "" || c.Prompt != "Mandale la cotizacion a Acme" || c.CreatedBy != "maria" {
		t.Fatalf("approved outcome: %+v %v", c, err)
	}
	c, err = r.svc.CaseFromApproval(ctx, "maria", "sales", "no")
	if err != nil || c.Source != SourceRejected || c.MustNot == "" || c.Must != "" {
		t.Fatalf("rejected outcome: %+v %v", c, err)
	}
	for id, want := range map[string]string{"ok": "already_a_case", "hasty": "rubber_stamp", "timeout": "system_decision", "open": "not_decided"} {
		if _, err := r.svc.CaseFromApproval(ctx, "maria", "sales", id); CodeOf(err) != want {
			t.Fatalf("%s: want %s got %v", id, want, err)
		}
	}
	if _, err := r.svc.CaseFromApproval(ctx, "maria", "sales", "other"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("another agent's work: %v", err)
	}
	if _, err := r.svc.CaseFromApproval(ctx, "", "sales", "no"); !errors.Is(err, domain.ErrForbidden) {
		t.Fatalf("an agent writes cases: %v", err)
	}
}

// The evidence the ladder reads says how many of the graded cases come from real work and who wrote them.
func TestLatestCountsRealWorkAndAuthors(t *testing.T) {
	r := newRig(t, func(string) string { return "Te ofrezco un 10% de descuento." })
	at := time.Date(2026, 12, 1, 10, 0, 0, 0, time.UTC)
	done := at.Add(time.Minute)
	withApprovals(r, map[string]ApprovalInfo{
		"a1": {AgentID: "sales", Status: domain.ApprovalApproved, Title: "Cotizar", Prompt: "Cotiza A", CreatedAt: at, ResolvedAt: &done},
		"a2": {AgentID: "sales", Status: domain.ApprovalRejected, Title: "Regalar", Prompt: "Regala B", CreatedAt: at, ResolvedAt: &done},
	})
	r.addCases(t, 2)
	for _, id := range []string{"a1", "a2"} {
		if _, err := r.svc.CaseFromApproval(context.Background(), "pedro", "sales", id); err != nil {
			t.Fatal(err)
		}
	}
	run := r.runToEnd(t)
	if run.Total != 4 {
		t.Fatalf("run: %+v", run)
	}
	et, err := r.svc.Latest(context.Background(), "org", "sales")
	if err != nil || et == nil || et.Real != 2 || et.Total != 4 || len(et.Authors) != 2 {
		t.Fatalf("latest: %+v %v", et, err)
	}
}

func TestMoreThanTenCasesAreAllowed(t *testing.T) {
	r := newRig(t, func(string) string { return "ok" })
	if got := r.addCases(t, 25); len(got) != 25 {
		t.Fatalf("cases: %d", len(got))
	}
}
