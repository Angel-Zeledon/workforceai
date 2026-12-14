package application_test

import (
	"context"
	"strings"
	"sync"
	"testing"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/memory"
)

func rememberWorld(t *testing.T) (*harness, *chatRT, *memory.Service, *[]string) {
	t.Helper()
	h, rt, svc, audits := rememberWorldWith(t, newChatRuntime(fixedRoute("question", "general", primary("sales"))))
	return h, rt, svc, audits
}

func rememberWorldWith(t *testing.T, rt *chatRT) (*harness, *chatRT, *memory.Service, *[]string) {
	t.Helper()
	h := newChat(t, rt, nil)
	store := memory.NewMemStore()
	var mu sync.Mutex
	var audits []string
	svc := memory.New(memory.Config{Docs: store, Retriever: &memory.FTS{Docs: store},
		Audit: func(_ context.Context, _, _, action, _ string, _ map[string]any) {
			mu.Lock()
			audits = append(audits, action)
			mu.Unlock()
		}})
	h.orch.SetMemorySource(svc)
	return h, rt, svc, &audits
}

func lastReply(t *testing.T, h *harness, conv string) string {
	t.Helper()
	ms := h.messages(conv)
	for i := len(ms) - 1; i >= 0; i-- {
		if ms[i].From != "user" {
			return ms[i].Text
		}
	}
	t.Fatal("no reply")
	return ""
}

func TestChatRememberStoresAnOrgNoteAndConfirmsWithoutARequest(t *testing.T) {
	h, rt, svc, audits := rememberWorld(t)
	h.say("office", "Recuerda esto para el futuro: nuestro cliente principal es Ferretería López.")

	if got := lastReply(t, h, "office"); got != "Anotado: nuestro cliente principal es Ferretería López. Lo tendremos en cuenta." {
		t.Fatalf("confirmation = %q", got)
	}
	h.noWork() // no request, no task
	rt.mu.Lock()
	routed, replied := len(rt.routes), len(rt.replies)
	rt.mu.Unlock()
	if routed != 0 || replied != 0 {
		t.Fatalf("a remember message must not reach the model: routes=%d replies=%d", routed, replied)
	}
	if len(*audits) != 1 || (*audits)[0] != "memory.note_saved" {
		t.Fatalf("audits = %v", *audits)
	}
	ctx := application.WithOrg(context.Background(), domain.DemoOrgID)
	var found bool
	for _, a := range []string{"assistant", "sales", "legal"} {
		items, _ := svc.List(ctx, domain.DemoOrgID, a, 20)
		for _, it := range items {
			if it.Kind == memory.KindNote && strings.Contains(it.Snippet, "Ferretería López") {
				found = true
				if !it.Deletable {
					t.Fatal("the note must be deletable from the Memory tab")
				}
			}
		}
	}
	if !found {
		t.Fatal("the note is not listed under any agent")
	}

	// a later question gets the note as recalled data
	h.say("office", "¿Quién es nuestro cliente principal?")
	rt.mu.Lock()
	defer rt.mu.Unlock()
	if len(rt.replies) == 0 {
		t.Fatal("the question was not answered")
	}
	var seen bool
	for _, m := range rt.replies[0].Recalled {
		seen = seen || strings.Contains(m.Snippet, "Ferretería López") && strings.HasPrefix(m.Ref, "memory:")
	}
	if !seen || len(rt.replies[0].Recalled) > 4 {
		t.Fatalf("recalled = %+v", rt.replies[0].Recalled)
	}
}

func TestChatRememberRefusesASecret(t *testing.T) {
	for _, text := range []string{
		"Recuerda que la contraseña: Hunter2supersecret",
		"Recuerda que la contraseña del banco es Hunter2024",
		"Remember that our api key is sk-abcdefghijklmnopqrstuvwxyz0123",
		"Ten en cuenta que la tarjeta es 4111 1111 1111 1111",
	} {
		h, rt, svc, audits := rememberWorld(t)
		h.say("office", text)
		got := lastReply(t, h, "office")
		if !strings.HasPrefix(got, "No lo anoto") && !strings.HasPrefix(got, "I won't note") {
			t.Fatalf("%q: reply = %q", text, got)
		}
		for _, a := range *audits {
			if a == "memory.note_saved" {
				t.Fatalf("%q: a secret was stored", text)
			}
		}
		ctx := application.WithOrg(context.Background(), domain.DemoOrgID)
		for _, a := range []string{"assistant", "sales", "legal"} {
			if items, _ := svc.List(ctx, domain.DemoOrgID, a, 20); len(items) != 0 {
				t.Fatalf("%q: stored %+v", text, items)
			}
		}
		rt.mu.Lock()
		if len(rt.replies) != 0 {
			t.Fatalf("%q: reached the model", text)
		}
		rt.mu.Unlock()
		h.noWork()
	}
}

func TestChatRememberInARestrictedOfficeStaysInThatOffice(t *testing.T) {
	rt := newChatRuntime(fixedRoute("question", "general", primary("sales")))
	var mu sync.Mutex
	asked := map[string][]application.RecalledMemory{} // "office|agent" -> recalled
	rt.reply = func(in application.ChatReplyRequest) (application.ChatReplyResponse, error) {
		mu.Lock()
		asked[in.Agent.ID] = in.Recalled
		mu.Unlock()
		return application.ChatReplyResponse{Text: "ok"}, nil
	}
	h := newChat(t, rt, nil)
	store := memory.NewMemStore()
	svc := memory.New(memory.Config{Docs: store, Retriever: &memory.FTS{Docs: store}})
	scope := scopeFake{} // sales: base Legal (o-legal), also works for Ventas; accounting: Ventas only
	svc.SetOfficeScope(scope.officeOf, func(_ context.Context, _, office string) (bool, error) { return office == "o-legal", nil })
	h.orch.SetMemorySource(svc)
	h.orch.SetOfficeScope(scope)

	legal := application.WithRequestOffice(context.Background(), "o-legal")
	if _, err := h.orch.PostChat(legal, "agent:sales", "Recuerda que el despacho externo se llama Bufete Alfa y Omega"); err != nil {
		t.Fatal(err)
	}
	h.orch.Wait()
	if got := lastReply(t, h, "agent:sales"); !strings.HasPrefix(got, "Anotado: el despacho externo se llama Bufete Alfa y Omega") {
		t.Fatalf("confirmation = %q", got)
	}
	ctx := application.WithOrg(context.Background(), domain.DemoOrgID)
	items, _ := svc.List(legal, domain.DemoOrgID, "sales", 20)
	var scoped bool
	for _, it := range items {
		scoped = scoped || it.Kind == memory.KindNote && it.OfficeID == "o-legal"
	}
	if !scoped {
		t.Fatalf("the note must belong to the restricted office: %+v", items)
	}

	ask := func(office, conv string) {
		t.Helper()
		if _, err := h.orch.PostChat(application.WithRequestOffice(context.Background(), office), conv, "¿Cómo se llama el despacho externo Bufete?"); err != nil {
			t.Fatal(err)
		}
		h.orch.Wait()
	}
	// the same agent working for Ventas, and an agent of Ventas, do not recall it
	ask("o-ven", "agent:sales")
	mu.Lock()
	if len(asked["sales"]) != 0 {
		t.Fatalf("sales working for Ventas recalled what Legal said: %+v", asked["sales"])
	}
	mu.Unlock()
	rt.route = fixedRoute("question", "general", primary("accounting"))
	ask("o-ven", "agent:accounting")
	mu.Lock()
	if len(asked["accounting"]) != 0 {
		t.Fatalf("an agent of Ventas recalled what Legal said: %+v", asked["accounting"])
	}
	mu.Unlock()
	if hits, _ := svc.Search(application.WithRequestOffice(ctx, "o-ven"), domain.DemoOrgID, "accounting", "Bufete", 5); len(hits) != 0 {
		t.Fatalf("search from Ventas finds it: %+v", hits)
	}
	// Legal does recall it
	ask("o-legal", "agent:sales")
	mu.Lock()
	defer mu.Unlock()
	var seen bool
	for _, m := range asked["sales"] {
		seen = seen || strings.Contains(m.Snippet, "Bufete Alfa")
	}
	if !seen {
		t.Fatalf("Legal does not recall its own note: %+v", asked["sales"])
	}
}
