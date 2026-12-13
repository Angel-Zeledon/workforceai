package application_test

import (
	"context"
	"errors"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// pinFake is the environments of one agent: the snapshot per environment and a counter of reads.
type pinFake struct {
	mu   sync.Mutex
	pins map[string]*application.EnvPin // "agent|env"
	err  error
}

func (p *pinFake) get(_ context.Context, _, agent, env string) (*application.EnvPin, error) {
	p.mu.Lock()
	defer p.mu.Unlock()
	if p.err != nil {
		return nil, p.err
	}
	return p.pins[agent+"|"+env], nil
}

func (p *pinFake) set(agent, env string, pin *application.EnvPin) {
	p.mu.Lock()
	defer p.mu.Unlock()
	p.pins[agent+"|"+env] = pin
}

func newPins() *pinFake { return &pinFake{pins: map[string]*application.EnvPin{}} }

func runOnce(t *testing.T, h *harness, rt *spyRuntime, ctx context.Context) application.RunTaskRequest {
	t.Helper()
	rt.mu.Lock()
	n := len(rt.requests)
	rt.mu.Unlock()
	if _, err := h.orch.Submit(ctx, "haz el trabajo"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	rt.mu.Lock()
	defer rt.mu.Unlock()
	if len(rt.requests) != n+1 {
		t.Fatalf("expected one runtime call, got %d", len(rt.requests)-n)
	}
	return rt.requests[n]
}

// Live traffic runs the production snapshot: what the draft says (name, role, tools, tone) does not reach it.
func TestLiveTrafficRunsTheProductionSnapshot(t *testing.T) {
	rt := &spyRuntime{fakeRuntime: &fakeRuntime{plan: onePlan("sales")}}
	h := newHarness(t, rt, nil)
	pins := newPins()
	pins.set("sales", "production", &application.EnvPin{Version: 3, Name: "Nombre de producción", Title: "Título prod", Role: "sales", Instructions: "INSTRUCCIONES-PROD",
		Creativity: "low", Tone: "mx", Tools: []string{"no_such_tool"}})
	h.orch.SetEnvPinner(pins.get)

	in := runOnce(t, h, rt, context.Background())
	if in.Agent.Name != "Nombre de producción" || in.Agent.Title != "Título prod" || in.Agent.Instructions != "INSTRUCCIONES-PROD" || in.Tone != "mx" {
		t.Fatalf("the task did not run the production snapshot: %+v tone=%q", in.Agent, in.Tone)
	}
	if len(in.Agent.Tools) != 0 {
		t.Fatalf("a tool the live agent does not have, or that production does not hold, reached the task: %v", in.Agent.Tools)
	}
}

// An evaluation of the draft runs the agent as it is being edited, not what production holds.
func TestDraftRunIgnoresTheProductionSnapshot(t *testing.T) {
	rt := &spyRuntime{fakeRuntime: &fakeRuntime{plan: onePlan("sales")}}
	h := newHarness(t, rt, nil)
	pins := newPins()
	pins.set("sales", "production", &application.EnvPin{Name: "Nombre de producción", Instructions: "INSTRUCCIONES-PROD"})
	h.orch.SetEnvPinner(pins.get)
	live, _ := h.store.GetAgent(context.Background(), domain.DemoOrgID, "sales")

	in := runOnce(t, h, rt, application.WithEnv(context.Background(), application.EnvDraft))
	if in.Agent.Name != live.Name || in.Agent.Instructions == "INSTRUCCIONES-PROD" {
		t.Fatalf("a draft run used production: %+v", in.Agent)
	}
}

// An agent without environments (the pinner knows nothing about it) works exactly as it always did.
func TestAgentWithoutEnvironmentsIsUntouched(t *testing.T) {
	rt := &spyRuntime{fakeRuntime: &fakeRuntime{plan: onePlan("sales")}}
	h := newHarness(t, rt, nil)
	h.orch.SetEnvPinner(newPins().get)
	live, _ := h.store.GetAgent(context.Background(), domain.DemoOrgID, "sales")
	in := runOnce(t, h, rt, context.Background())
	if in.Agent.Name != live.Name || len(in.Agent.Tools) != len(live.Tools) {
		t.Fatalf("an agent with no environments changed: %+v", in.Agent)
	}
}

// A snapshot that cannot be read never lets the draft through: the task fails.
func TestUnreadableSnapshotFailsTheTaskInsteadOfRunningTheDraft(t *testing.T) {
	rt := &spyRuntime{fakeRuntime: &fakeRuntime{plan: onePlan("sales")}}
	h := newHarness(t, rt, nil)
	pins := newPins()
	pins.err = errors.New("db down")
	h.orch.SetEnvPinner(pins.get)
	if _, err := h.orch.Submit(context.Background(), "haz el trabajo"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	if n := rt.calls.Load(); n != 0 {
		t.Fatalf("the runtime ran %d times with an unreadable snapshot", n)
	}
}

// A promotion that lands while a task runs does not change that task: the next one gets the new version.
func TestPromotionDuringATaskDoesNotChangeIt(t *testing.T) {
	rt := &spyRuntime{fakeRuntime: &fakeRuntime{plan: onePlan("sales")}}
	h := newHarness(t, rt, nil)
	pins := newPins()
	pins.set("sales", "production", &application.EnvPin{Version: 1, Instructions: "V1"})
	h.orch.SetEnvPinner(pins.get)
	first := make(chan struct{})
	release := make(chan struct{})
	var once sync.Once
	rt.fakeRuntime.runTask = func(in application.RunTaskRequest) (application.RunTaskResponse, error) {
		once.Do(func() { close(first); <-release })
		return okResult("hecho"), nil
	}
	if _, err := h.orch.Submit(context.Background(), "uno"); err != nil {
		t.Fatal(err)
	}
	<-first
	pins.set("sales", "production", &application.EnvPin{Version: 2, Instructions: "V2"}) // approved while the task is inside the runtime call
	close(release)
	h.orch.Wait()
	rt.mu.Lock()
	got1 := rt.requests[0].Agent.Instructions
	rt.mu.Unlock()
	if got1 != "V1" {
		t.Fatalf("the running task changed under a promotion: %q", got1)
	}
	rt.fakeRuntime.runTask = nil
	if in := runOnce(t, h, rt, context.Background()); in.Agent.Instructions != "V2" {
		t.Fatalf("the next task must get the promoted version: %q", in.Agent.Instructions)
	}
}

// The chat (the assistant, a direct chat) talks to the production snapshot too, tone included.
func TestChatTalksToTheProductionSnapshot(t *testing.T) {
	rt := newChatRuntime(fixedRoute("question", "general", primary("sales")))
	var got application.ChatReplyRequest
	rt.reply = func(in application.ChatReplyRequest) (application.ChatReplyResponse, error) {
		got = in
		return application.ChatReplyResponse{Text: "ok"}, nil
	}
	h := newChat(t, rt, nil)
	pins := newPins()
	pins.set("sales", "production", &application.EnvPin{Name: "Nombre de producción", Title: "Título prod", Tone: "mx"})
	h.orch.SetEnvPinner(pins.get)
	h.say("agent:sales", "hola")
	if got.Agent.Name != "Nombre de producción" || got.Agent.Title != "Título prod" || got.Tone != "mx" {
		t.Fatalf("the chat did not use the production snapshot: %+v tone=%q", got.Agent, got.Tone)
	}
}
