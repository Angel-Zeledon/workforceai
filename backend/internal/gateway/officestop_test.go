package gateway

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/connections/gmail"
	"aiworkforce/backend/internal/controls"
)

type stopTree struct{}

func (stopTree) AgentOffice(context.Context, string, string) string { return "ap" }
func (stopTree) Chain(_ context.Context, _, o string) []string {
	if o == "ap" {
		return []string{"ap", "fin", "general"}
	}
	return []string{o, "general"}
}
func (stopTree) Exists(context.Context, string, string) bool { return true }

// A department stopped by its leader or by the direction: its agents run nothing through the gateway (reads, drafts,
// sends, native tools) and the scheduler, the assistant and the triggers (which all ask Guard.Admit) do not start work.
func TestStoppedDepartmentStopsItsAgentsEverywhere(t *testing.T) {
	e := newEnv(t, gmail.Config{})
	writeConn(e, "mail.draft")
	readConn(e)
	e.ctl.Offices = stopTree{}
	args := map[string]any{"to": "laura@acme.com", "subject": "Re", "body": "Hola"}
	if o := e.exec(call("email", "draft", args)); o.Decision != "allowed" {
		t.Fatalf("before the stop: %+v", o)
	}
	// the direction stops the department ABOVE the agent's own (a branch)
	if _, err := e.ctl.StopOffice(context.Background(), org, "fin", "incidente de seguridad", "dir1"); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct{ tool, action string }{{"email", "draft"}, {"email", "search"}} {
		if o := e.exec(call(c.tool, c.action, args)); o.Decision != "denied" || o.DenyReason != controls.CodeOfficeStopped {
			t.Errorf("%s.%s of a stopped branch: %+v", c.tool, c.action, o)
		}
	}
	if v := (Guard{G: e.g}).Admit(context.Background(), org, "assistant"); v.Allowed || v.Code != controls.CodeOfficeStopped {
		t.Errorf("the scheduler, the assistant and the triggers ask the guard: %+v", v)
	}
	if err := e.ctl.ResumeOffice(context.Background(), org, "fin", "resuelto", "dir1"); err != nil {
		t.Fatal(err)
	}
	if o := e.exec(call("email", "draft", args)); o.Decision != "allowed" {
		t.Fatalf("after resuming: %+v", o)
	}
}
