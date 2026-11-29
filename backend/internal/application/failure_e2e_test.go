package application_test

import (
	"context"
	"encoding/json"
	"io"
	"log/slog"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/away"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/runtime"
)

var forbiddenInSurfaces = []string{"runtime /v1", "status 50", "status 42", `{"detail"`, `{\"detail\"`, "AuthenticationError", "agent-runtime no disponible",
	"expired_secret_key", "sk-LEAK123", "Traceback"}

const twoTaskPlanJSON = `{"objectives":["x"],"tasks":[{"key":"a","title":"Uno","agent_id":"analyst"},{"key":"b","title":"Dos","agent_id":"accounting"}]}`

// failingRuntime serves a plan and answers every run-task (or the plan itself when failPlan) with status/body.
func failingRuntime(t *testing.T, failPlan bool, status int, body string, hits *atomic.Int32) *runtime.Client {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		switch {
		case r.URL.Path == "/v1/plan" && !failPlan:
			_, _ = io.WriteString(w, twoTaskPlanJSON)
		case r.URL.Path == "/v1/run-task" || r.URL.Path == "/v1/plan":
			hits.Add(1)
			w.WriteHeader(status)
			_, _ = io.WriteString(w, body)
		default:
			w.WriteHeader(404)
		}
	}))
	t.Cleanup(srv.Close)
	return runtime.New(srv.URL)
}

// surfaces gathers everything a person can read after a failed run: events (activity, errors, task.failed,
// task.blocked, chat messages), suggestions, traces and the away summary.
func surfaces(t *testing.T, h *v2h) string {
	t.Helper()
	ctx := context.Background()
	var sb strings.Builder
	h.pub.mu.Lock()
	events := append([]domain.Event(nil), h.pub.events...)
	h.pub.mu.Unlock()
	for _, e := range events {
		b, _ := json.Marshal(e)
		sb.Write(b)
		sb.WriteByte('\n')
	}
	inits, _ := h.store.ListInitiatives(ctx, domain.DemoOrgID, "", 100)
	b, _ := json.Marshal(inits)
	sb.Write(b)
	for _, agent := range []string{"analyst", "accounting", "assistant"} {
		trs, _ := h.store.ListTraces(ctx, domain.DemoOrgID, agent, 50, time.Time{})
		b, _ := json.Marshal(trs)
		sb.Write(b)
	}
	rev := make([]domain.Event, 0, len(events))
	for i := len(events) - 1; i >= 0; i-- {
		rev = append(rev, events[i])
	}
	now := time.Now().UTC()
	sum := away.Build(away.Facts{Notable: rev, Counts: map[string]int{}, Requests: map[string]domain.Request{}},
		away.Viewer{Role: "owner"}, now.Add(-time.Hour), now.Add(time.Hour), now, 0)
	b, _ = json.Marshal(sum)
	sb.Write(b)
	return sb.String()
}

func failureHarness(t *testing.T, rt application.Runtime) *v2h {
	h := newV2(t, rt, func(c *application.Config) { c.MaxRetries, c.TaskMaxAttempts = 3, 3 })
	cfg := application.DefaultConfig()
	rec := &application.Recorder{OrgID: cfg.OrgID, Store: h.store, Pub: h.pub, Log: slog.New(slog.NewTextHandler(io.Discard, nil))}
	h.orch.SetInitiative(&application.InitiativeService{Store: h.store, Submit: h.orch, Rec: rec, Cfg: cfg})
	return h
}

func assertClean(t *testing.T, all string) {
	t.Helper()
	for _, bad := range forbiddenInSurfaces {
		if strings.Contains(all, bad) {
			i := strings.Index(all, bad)
			t.Errorf("a surface contains %q: ...%s...", bad, all[max(0, i-80):min(len(all), i+120)])
		}
	}
}

// A platform key that stopped working: both tasks end blocked, one notice for the request, no retries, and no
// surface shows the engine's text.
func TestPlatformAuthFailureShowsOnlyThePhraseAndStopsOnce(t *testing.T) {
	var hits atomic.Int32
	body := `{"detail":{"code":"provider_auth","key_source":"platform","ref":"abc123","message":"AuthenticationError: expired_secret_key sk-LEAK123"}}`
	rt := failingRuntime(t, false, 424, body, &hits)
	h := failureHarness(t, rt)
	reqID, _ := h.orch.Submit(context.Background(), "analiza")
	h.orch.Wait()
	for title, task := range h.tasks(reqID) {
		if task.Status != domain.TaskBlocked {
			t.Errorf("%s = %s, want blocked", title, task.Status)
		}
	}
	if hits.Load() != 2 {
		t.Errorf("runtime hits = %d, want 2 (one per task, no retries)", hits.Load())
	}
	if n := len(h.eventsOf(application.EvProviderAuthFailed)); n != 1 {
		t.Errorf("provider.auth_failed events = %d, want 1", n)
	}
	if n := len(h.eventsOf(domain.EvError)); n != 1 {
		t.Errorf("error notices = %d, want 1 per request: %v", n, h.eventsOf(domain.EvError))
	}
	if n := len(h.eventsOf(domain.EvTaskBlocked)); n != 2 {
		t.Errorf("task.blocked = %d", n)
	}
	ev := h.eventsOf(application.EvProviderAuthFailed)[0]
	if pl(ev)["key_source"] != "platform" || pl(ev)["code"] != "provider_auth" || pl(ev)["ref"] != "abc123" {
		t.Errorf("payload = %v", pl(ev))
	}
	all := surfaces(t, h)
	assertClean(t, all)
	if !strings.Contains(all, "problema de nuestra parte") {
		t.Error("the phrase for a platform key fault is missing")
	}
}

// A body without a code (a proxy page, an old runtime): the generic phrase, retried, and still nothing raw.
func TestRawRuntimeBodyNeverReachesASurface(t *testing.T) {
	var hits atomic.Int32
	raw := `{"detail":"engine error: AuthenticationError expired_secret_key sk-LEAK123 Traceback (most recent call last)"}`
	h := failureHarness(t, failingRuntime(t, false, 502, raw, &hits))
	reqID, _ := h.orch.Submit(context.Background(), "analiza")
	h.orch.Wait()
	for title, task := range h.tasks(reqID) {
		if task.Status != domain.TaskFailed {
			t.Errorf("%s = %s, want failed", title, task.Status)
		}
	}
	if hits.Load() < 4 {
		t.Errorf("runtime hits = %d: a transient failure must be retried", hits.Load())
	}
	if len(h.eventsOf(domain.EvTaskFailed)) != 2 {
		t.Errorf("task.failed = %d", len(h.eventsOf(domain.EvTaskFailed)))
	}
	assertClean(t, surfaces(t, h))
	for _, e := range h.eventsOf(domain.EvTaskFailed) {
		if pl(e)["code"] != "runtime_unavailable" || pl(e)["ref"] == "" {
			t.Errorf("code/ref missing: %v", pl(e))
		}
	}
}

// The planner failing fails the request: its message and the notices carry the phrase too.
func TestPlannerFailureHasNoRawText(t *testing.T) {
	var hits atomic.Int32
	body := `{"detail":{"code":"provider_auth","key_source":"own","message":"AuthenticationError sk-LEAK123"}}`
	h := failureHarness(t, failingRuntime(t, true, 424, body, &hits))
	reqID, _ := h.orch.Submit(context.Background(), "analiza")
	h.orch.Wait()
	if h.request(reqID).Status != domain.RequestFailed || hits.Load() != 1 {
		t.Fatalf("status %s hits %d", h.request(reqID).Status, hits.Load())
	}
	all := surfaces(t, h)
	assertClean(t, all)
	if !strings.Contains(all, "Ajustes") || len(h.eventsOf(application.EvProviderAuthFailed)) != 1 {
		t.Error("an own key failure must say where to fix it and raise the banner once")
	}
}

func pl(e domain.Event) map[string]any {
	m, _ := e.Payload.(map[string]any)
	return m
}
