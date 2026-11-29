package application_test

import (
	"strings"
	"testing"

	"aiworkforce/backend/internal/application"
)

// A chat reply that fails because the provider key stopped working says so (and raises the key banner) instead of a
// canned answer that hides it; the raw text of the runtime never reaches the conversation.
func TestChatReplyWithABrokenKeySaysSoAndRaisesTheBanner(t *testing.T) {
	rt := newChatRuntime(fixedRoute("smalltalk", "greeting", primary("assistant")))
	rt.reply = func(application.ChatReplyRequest) (application.ChatReplyResponse, error) {
		return application.ChatReplyResponse{}, &application.RuntimeError{Path: "/v1/chat-reply", Status: 424, Code: application.FailAuth,
			KeySource: application.KeyPlatform, Ref: "r1", Body: `{"detail":{"code":"provider_auth","message":"AuthenticationError sk-LEAK123"}}`}
	}
	h := newChat(t, rt, nil)
	h.say("office", "hola")
	h.waitFor("the reply", func() bool { return len(spoken(h.messages("office"))) == 1 })
	var reply string
	for _, m := range h.messages("office") {
		if m.From != "user" {
			reply = m.Text
		}
	}
	for _, bad := range forbiddenInSurfaces {
		if strings.Contains(reply, bad) {
			t.Fatalf("the reply shows %q: %s", bad, reply)
		}
	}
	if !strings.Contains(strings.ToLower(reply), "nuestra parte") {
		t.Fatalf("the reply does not say the platform's AI is down: %q", reply)
	}
	if len(h.eventsOf(application.EvProviderAuthFailed)) == 0 {
		t.Fatal("no key banner")
	}
}
