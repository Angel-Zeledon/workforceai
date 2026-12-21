package application_test

import (
	"errors"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
)

// Every answer says which model gave it, live and in the history: the provider that really answered (after a failover, not
// the first one tried) and whether it runs inside the company's network. A canned line has no model, and says none.
func TestChatModelOfEachAnswer(t *testing.T) {
	yes, no := true, false
	for _, c := range []struct {
		name     string
		usage    application.Usage
		err      error
		provider string
		local    *bool
	}{
		{"a local model", application.Usage{Model: "m", Provider: "ollama", Local: &yes}, nil, "ollama", &yes},
		{"the one that answered after a failover", application.Usage{Model: "m", Provider: "anthropic", Local: &no}, nil, "anthropic", &no},
		{"a runtime that does not say", application.Usage{Model: "m"}, nil, "", nil},
		{"a canned line", application.Usage{}, errors.New("runtime down"), "", nil},
	} {
		t.Run(c.name, func(t *testing.T) {
			rt := &chatRT{fakeRuntime: &fakeRuntime{}, route: fixedRoute("smalltalk", "general", primary("sales")),
				reply: func(application.ChatReplyRequest) (application.ChatReplyResponse, error) {
					return application.ChatReplyResponse{Text: "Hola", Usage: c.usage}, c.err
				}}
			h := newChat(t, rt, nil)
			h.say("office", "hola")
			var got *domain.Message
			for _, m := range h.messages("office") {
				if m.From == "sales" {
					got = &m
				} else if m.ModelProvider != "" || m.ModelLocal != nil {
					t.Errorf("only an answer of a model says one: %+v", m)
				}
			}
			if got == nil {
				t.Fatal("no answer")
			}
			same := func(l *bool) bool { return (l == nil) == (c.local == nil) && (l == nil || *l == *c.local) }
			if got.ModelProvider != c.provider || !same(got.ModelLocal) {
				t.Errorf("history: %q %v", got.ModelProvider, got.ModelLocal)
			}
			for _, e := range h.eventsOf(domain.EvChatMessage) {
				p := e.Payload.(map[string]any)
				if p["from"] != "sales" {
					continue
				}
				prov, _ := p["model_provider"].(string)
				local, has := p["model_local"].(bool)
				if prov != c.provider || has != (c.local != nil) || (has && local != *c.local) {
					t.Errorf("live: %v", p)
				}
			}
		})
	}
}
