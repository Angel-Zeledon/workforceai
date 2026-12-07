package memory_test

import (
	"context"
	"errors"
	"testing"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/memory"
	"aiworkforce/backend/internal/legalhold"
)

// A person's own deletion of a conversation never erases what a legal hold covers: it only leaves their list.
func TestChatDeleteUnderLegalHold(t *testing.T) {
	ctx := context.Background()
	st := memory.New()
	org := "org-a"
	for _, c := range []domain.Conversation{
		{ID: "rq1", Title: "de Ana", Participants: []string{"user", "ana"}, LastMessageAt: time.Now()},
		{ID: "rq2", Title: "de Luis", Participants: []string{"user", "luis"}, LastMessageAt: time.Now()},
	} {
		if err := st.CreateConversation(ctx, org, c); err != nil {
			t.Fatal(err)
		}
		if err := st.AddMessage(ctx, org, domain.Message{ID: "m-" + c.ID, ConversationID: c.ID, From: "assistant", To: "user", Kind: domain.MsgChat, Text: "hola", TS: time.Now()}); err != nil {
			t.Fatal(err)
		}
	}
	holds := &legalhold.Service{Store: legalhold.NewMemoryStore()}
	h := &application.ChatHistory{Store: st, Core: st, Holds: holds, Cfg: application.Config{OrgID: org}}

	if _, err := holds.Open(ctx, org, "owner", legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: "ana", Reason: "investigación"}); err != nil {
		t.Fatal(err)
	}
	if err := h.Delete(ctx, "rq1"); err != nil {
		t.Fatalf("the person must not be told anything: %v", err)
	}
	c, err := st.ChatGetConversation(ctx, org, "", "rq1")
	if err != nil || !c.Archived {
		t.Fatalf("held conversation = %+v %v (it must stay, archived)", c, err)
	}
	if err := h.Delete(ctx, "rq2"); err != nil {
		t.Fatal(err)
	}
	if _, err := st.ChatGetConversation(ctx, org, "", "rq2"); !errors.Is(err, domain.ErrNotFound) {
		t.Fatalf("a conversation outside the hold must still be deleted: %v", err)
	}
	// a hold on the whole company covers every conversation
	_ = st.CreateConversation(ctx, org, domain.Conversation{ID: "rq3", Title: "x", Participants: []string{"user"}, LastMessageAt: time.Now()})
	_ = st.AddMessage(ctx, org, domain.Message{ID: "m-x", ConversationID: "rq3", From: "assistant", To: "user", Kind: domain.MsgChat, Text: "x", TS: time.Now()})
	_, _ = holds.Open(ctx, org, "owner", legalhold.OpenInput{Scope: legalhold.ScopeOrg, Reason: "orden judicial"})
	if err := h.Delete(ctx, "rq3"); err != nil {
		t.Fatal(err)
	}
	if _, err := st.ChatGetConversation(ctx, org, "", "rq3"); err != nil {
		t.Fatalf("held by the company hold: %v", err)
	}
}
