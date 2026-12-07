package api_test

import (
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

// «Hazlo siempre así» (the simple view): an employee of a department turns finished work of their department's agent
// into a draft skill. The server creates the draft on their behalf for the responsible and the administrators to
// review; it does not give the employee writing rights over the department's skills.
func TestEmployeeTeachesOnceInTheirDepartment(t *testing.T) {
	p := newOfficeApprovals(t, withSkills, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			d.Commands = &api.CommandsDeps{}
		}
	})
	e := p.e
	legal := officeIDByName(t, p, "Legal")
	luis := e.member(p.owner, "luis-teach@example.com", auth.RoleMember)
	e.json("PUT", api1+"/offices/"+legal+"/members/"+e.userID(luis), p.owner.AccessToken, map[string]any{"role": "member"}, 200)
	now := time.Now().UTC()
	if err := e.store.CreateRequest(context.Background(), p.org, domain.Request{ID: "req-teach", Text: "cotiza", Status: domain.RequestDone, CreatedAt: now}); err != nil {
		t.Fatal(err)
	}
	if err := e.store.CreateTask(context.Background(), p.org, domain.Task{ID: "task-teach", RequestID: "req-teach", Title: "Cotización mensual", AgentID: "legal",
		Status: domain.TaskDone, DependsOn: []string{}, CreatedAt: now, FinishedAt: &now, Output: &domain.StructuredOutput{Summary: "resumen"}}); err != nil {
		t.Fatal(err)
	}
	resp, raw := e.do("POST", api1+"/commands/run", luis, map[string]any{"command": "learn", "args": map[string]any{"agent": "legal", "request": "req-teach", "name": "cotizacion-mensual"},
		"context": map[string]any{"surface": "agent", "agent_id": "legal"}}, nil)
	if resp.StatusCode != 200 || !strings.Contains(string(raw), "skill_id") {
		t.Fatalf("the employee's «Hazlo siempre así» = %d %s", resp.StatusCode, raw)
	}
	// the draft is the department's, waits for review, and the employee still cannot write the department's skills
	var draft map[string]any
	for _, s := range e.list(api1+"/skills", p.ana) {
		if s["name"] == "cotizacion-mensual" {
			draft = s
		}
	}
	if draft == nil || draft["office_id"] != legal || draft["status"] == "active" {
		t.Fatalf("draft = %v", draft)
	}
	if c := e.status("POST", api1+"/skills", luis, map[string]any{"name": "otra", "description": "x", "instructions": "y", "office_id": legal}); c != 403 {
		t.Fatalf("an employee writing a department skill directly = %d, want 403", c)
	}
}
