package application_test

import (
	"context"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

type synthSpy struct {
	*fakeRuntime
	mu sync.Mutex
	in []application.SynthesizeRequest
}

func (s *synthSpy) Synthesize(ctx context.Context, in application.SynthesizeRequest) (application.SynthesizeResponse, error) {
	s.mu.Lock()
	s.in = append(s.in, in)
	s.mu.Unlock()
	return s.fakeRuntime.Synthesize(ctx, in)
}

// A rejected send blocks its task: the synthesis is told what was not done (so it cannot claim the email went out)
// and the closing chat line says so, instead of a bare "the report is ready".
func TestTheReportAndTheChatSayWhatWasNotDone(t *testing.T) {
	spy := &synthSpy{fakeRuntime: sendProposalRuntime(proposalPlan(application.PlannedTask{Key: "c", Title: "Analizar rentabilidad", AgentID: "analyst"}))}
	h := newHarness(t, spy, nil)
	h.orch.Submit(context.Background(), "enviar propuesta")
	ap := h.awaitApproval()
	if _, err := h.appr.Decide(context.Background(), ap.ID, "reject", "no"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	spy.mu.Lock()
	defer spy.mu.Unlock()
	if len(spy.in) == 0 {
		t.Fatal("no synthesis")
	}
	told := false
	for _, o := range spy.in[len(spy.in)-1].Outputs {
		if o.TaskID == "unfinished" && strings.Contains(strings.Join(o.Output.Findings, " "), "Preparar propuesta") {
			told = true
		}
	}
	if !told {
		t.Fatalf("the synthesis was not told what was not done: %+v", spy.in[len(spy.in)-1].Outputs)
	}
	said := false
	for _, e := range h.eventsOf(domain.EvMessageSent) {
		if m, ok := e.Payload.(map[string]any)["message"].(domain.Message); ok && strings.HasPrefix(m.Text, "El informe está listo") {
			said = strings.Contains(m.Text, "no se completaron") && strings.Contains(m.Text, "Preparar propuesta")
		}
	}
	if !said {
		t.Fatal("the closing chat line must name what was not done")
	}
}
