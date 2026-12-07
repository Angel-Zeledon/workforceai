package application_test

import (
	"context"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
)

// houseFake gives each office its own text, like houserules.Service does.
type houseFake struct{}

func (houseFake) ForOffice(_ context.Context, _, office string) application.HouseRules {
	h := application.HouseRules{Company: "EMPRESA"}
	switch office {
	case "o-legal":
		h.Office, h.OfficeName = "TEXTO-LEGAL", "Legal"
	case "o-ven":
		h.Office, h.OfficeName = "TEXTO-VENTAS", "Ventas"
	}
	return h
}

// The agent's request carries the company's text and the one of the office it works for under THIS request, never
// the other's (the agent "sales" has Legal as its base and also works for Ventas).
func TestChatReplyCarriesCompanyPlusTheOfficeItWorksFor(t *testing.T) {
	rt := newChatRuntime(fixedRoute("question", "general", primary("sales")))
	var mu sync.Mutex
	seen := map[string]*application.HouseRules{}
	var order []string
	rt.reply = func(in application.ChatReplyRequest) (application.ChatReplyResponse, error) {
		mu.Lock()
		defer mu.Unlock()
		seen[in.Text] = in.HouseRules
		order = append(order, in.Text)
		return application.ChatReplyResponse{Text: "ok"}, nil
	}
	h := newChat(t, rt, nil)
	h.orch.SetOfficeScope(scopeFake{})
	h.orch.SetHouseRules(houseFake{})

	ask := func(office, text string) {
		t.Helper()
		if _, err := h.orch.PostChat(application.WithRequestOffice(context.Background(), office), "agent:sales", text); err != nil {
			t.Fatal(err)
		}
		h.orch.Wait()
	}
	ask("o-ven", "pregunta desde ventas")
	ask("o-legal", "pregunta desde legal")
	mu.Lock()
	defer mu.Unlock()
	if r := seen["pregunta desde ventas"]; r == nil || r.Company != "EMPRESA" || r.Office != "TEXTO-VENTAS" || r.OfficeName != "Ventas" {
		t.Fatalf("working for Ventas: %+v", r)
	}
	if r := seen["pregunta desde legal"]; r == nil || r.Company != "EMPRESA" || r.Office != "TEXTO-LEGAL" {
		t.Fatalf("working for Legal: %+v", r)
	}
}

// Without the instructions installed (or with nothing written) the request goes out as before.
func TestChatReplyWithoutHouseRulesIsUnchanged(t *testing.T) {
	rt := newChatRuntime(fixedRoute("question", "general", primary("sales")))
	var got *application.HouseRules = &application.HouseRules{}
	rt.reply = func(in application.ChatReplyRequest) (application.ChatReplyResponse, error) {
		got = in.HouseRules
		return application.ChatReplyResponse{Text: "ok"}, nil
	}
	h := newChat(t, rt, nil)
	if _, err := h.orch.PostChat(context.Background(), "agent:sales", "hola"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	if got != nil {
		t.Fatalf("house rules without a source: %+v", got)
	}
}
