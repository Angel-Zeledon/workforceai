package application_test

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

type fakeGuard struct {
	needle string
	calls  int
}

func (g *fakeGuard) Route(_ context.Context, _, _, _, _, text string) (string, bool) {
	g.calls++
	if strings.Contains(text, g.needle) {
		return "Esto no lo voy a registrar. Usa el canal de denuncias de tu empresa: https://canal.example", true
	}
	return "", false
}

// A sensitive narrative stops the turn: the router and every agent are never called, no work or memory is created, the
// stored message is only a placeholder (the text is nowhere in the chat history) and the person gets the orientation.
func TestSensitiveNarrativeStopsTheTurnAndIsNotStored(t *testing.T) {
	const secret = "mi jefe me acosta y quiero denunciarlo"
	rt := newChatRuntime(fixedRoute("question", "general", primary("sales")))
	h, _, mem, audits := rememberWorldWith(t, rt)
	g := &fakeGuard{needle: "acosta"}
	h.orch.SetSensitiveGuard(g)

	h.say("office", secret)

	rt.mu.Lock()
	routed, replied := len(rt.routes), len(rt.replies)
	rt.mu.Unlock()
	if routed != 0 || replied != 0 {
		t.Fatalf("no model may see it: routes=%d replies=%d", routed, replied)
	}
	h.noWork()
	ms := h.messages("office")
	if len(ms) != 2 {
		t.Fatalf("want the placeholder and one orientation, got %+v", ms)
	}
	if ms[0].From != "user" || ms[0].Text != "mensaje enviado al canal de la empresa" {
		t.Fatalf("the stored message must be the placeholder, got %q", ms[0].Text)
	}
	if ms[1].From != "system" || !strings.Contains(ms[1].Text, "canal de denuncias") {
		t.Fatalf("orientation = %+v", ms[1])
	}
	if strings.Contains(fmt.Sprint(ms), "acosta") {
		t.Fatal("the narrative is in the chat history")
	}
	if len(*audits) != 0 {
		t.Fatalf("nothing may reach memory: %v", *audits)
	}
	ctx := application.WithOrg(context.Background(), domain.DemoOrgID)
	for _, a := range []string{"assistant", "sales", "legal"} {
		items, _ := mem.List(ctx, domain.DemoOrgID, a, 50)
		for _, it := range items {
			if strings.Contains(it.Snippet, "acosta") {
				t.Fatalf("memory of %s holds the narrative", a)
			}
		}
	}

	// an ordinary message goes through the router as always
	h.say("office", "¿cuánto vendimos este mes?")
	rt.mu.Lock()
	routed = len(rt.routes)
	rt.mu.Unlock()
	if routed != 1 {
		t.Fatalf("a normal message must reach the router, routes=%d", routed)
	}
}
