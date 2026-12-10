package application_test

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// A read the gateway refuses (no grant: another person's or another office's data) leaves no source behind.
func TestRefusedConnectorReadLeavesNoSource(t *testing.T) {
	spy := &spyRuntime{fakeRuntime: &fakeRuntime{plan: onePlan("sales")}}
	spy.fakeRuntime.runTask = func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		res := okResult("revisado")
		if len(in.ExternalContent) == 0 {
			res.ToolRequests = []application.ToolRequest{{Tool: "email", Action: "search", Args: map[string]any{"q": ""}, Risk: "low"}}
		}
		return res, nil
	}
	w := wire(t, spy)
	w.conn("Gmail de otra oficina", "mail.read") // exists, but the agent has no grant on it
	id, err := w.orch.Submit(context.Background(), "revisa el correo")
	if err != nil {
		t.Fatal(err)
	}
	w.waitFor("done", func() bool { return w.request(id).Status == domain.RequestDone })
	if got := w.tasks(id)["Responder correos"].Output.Sources; len(got) != 0 {
		t.Fatalf("a refused read is no source: %+v", got)
	}
}
