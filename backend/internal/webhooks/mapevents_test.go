package webhooks

import (
	"slices"
	"testing"
)

// The internal events fan out to the public ones: a finished report also says its deliverable is ready, and an
// approval resolved is «decided»; every public event is subscribable.
func TestMapEventsFanOut(t *testing.T) {
	for in, want := range map[string][]string{
		"request.completed":  {"request.done"},
		"approval.requested": {"approval.requested"},
		"approval.resolved":  {"approval.decided"},
		"report.created":     {"report.created", "deliverable.ready"},
	} {
		if got := MapEvents(in); !slices.Equal(got, want) {
			t.Errorf("%s -> %v, want %v", in, got, want)
		}
	}
	if got := MapEvents("agent.hired"); len(got) != 0 {
		t.Errorf("an internal-only event leaked: %v", got)
	}
	for _, e := range []string{"request.done", "approval.requested", "approval.decided", "report.created", "deliverable.ready"} {
		if !slices.Contains(AllEvents, e) {
			t.Errorf("%s is not subscribable", e)
		}
	}
}
