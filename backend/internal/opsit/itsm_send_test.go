package opsit

import (
	"context"
	"errors"
	"testing"

	"aiworkforce/backend/internal/domain"
)

type fakeITSM struct {
	ref   string
	err   error
	calls int
	last  Handoff
}

func (f *fakeITSM) Send(_ context.Context, _ string, _ Actor, h Handoff) (string, error) {
	f.calls++
	f.last = h
	return f.ref, f.err
}

func confirmed(t *testing.T, e *env) Handoff {
	t.Helper()
	in := HandoffInput{Profile: "servicenow", ConnectionID: "c1", Tools: snowTools, Title: "VPN no conecta", Summary: "No puede conectarse a la VPN desde casa.", Impact: 2, Urgency: 1}
	h := must(e.s.PrepareHandoff(ctx, org, anaA, in))
	return must(e.s.ConfirmHandoff(ctx, org, anaA, h.ID, "", ""))
}

// After the person confirmed the text, a connected ITSM with write permission gets the ticket through the gateway and the
// number it gave back is stored (in the hand-off and in our own ticket); the second call does not create it again.
func TestHandoffIsCreatedThroughTheGatewayAndStoresTheNumber(t *testing.T) {
	e := newEnv(t)
	f := &fakeITSM{ref: "INC0012345"}
	e.s.ITSM = f
	tk := must(e.s.OpenTicket(ctx, org, anaA, TicketInput{Title: "VPN"}))
	in := HandoffInput{Profile: "servicenow", ConnectionID: "c1", Tools: snowTools, TicketID: tk.ID, Title: "VPN no conecta", Summary: "No puede conectarse.", Impact: 2, Urgency: 1}
	h := must(e.s.PrepareHandoff(ctx, org, anaA, in))
	// not before the confirmation, never by somebody else
	if _, err := e.s.SendHandoff(ctx, org, anaA, h.ID); !errors.Is(err, domain.ErrInvalid) || f.calls != 0 {
		t.Fatalf("sent a draft: %v (%d calls)", err, f.calls)
	}
	h = must(e.s.ConfirmHandoff(ctx, org, anaA, h.ID, "VPN no conecta (casa)", ""))
	if _, err := e.s.SendHandoff(ctx, org, almacen, h.ID); err == nil || f.calls != 0 {
		t.Fatalf("a stranger sent it: %v", err)
	}
	h = must(e.s.SendHandoff(ctx, org, anaA, h.ID))
	if h.Status != HandoffSent || h.ITSMRef != "INC0012345" || h.SentBy != "platform" || f.calls != 1 || f.last.Call.Arguments["short_description"] != "VPN no conecta (casa)" {
		t.Fatalf("%+v calls=%d", h, f.calls)
	}
	if got := must(e.s.TicketGet(ctx, org, anaA, tk.ID)); got.ITSMRef != "INC0012345" {
		t.Fatalf("our ticket does not carry the number: %+v", got.Ticket)
	}
	if again := must(e.s.SendHandoff(ctx, org, anaA, h.ID)); again.ITSMRef != "INC0012345" || f.calls != 1 {
		t.Fatalf("created twice: %d calls", f.calls)
	}
}

// With no sender, no connection or no write permission the hand-off stays confirmed with the reason, and the manual flow
// («record the number») still works. A created ticket whose number could not be read gets it typed in.
func TestHandoffFallsBackToTheManualFlow(t *testing.T) {
	e := newEnv(t)
	h := confirmed(t, e)
	h = must(e.s.SendHandoff(ctx, org, anaA, h.ID)) // no sender at all
	if h.Status != HandoffConfirmed || h.SendReason != "not_connected" {
		t.Fatalf("%+v", h)
	}
	e.s.ITSM = &fakeITSM{err: &ErrITSMManual{Reason: "no_write"}}
	h = must(e.s.SendHandoff(ctx, org, anaA, h.ID))
	if h.Status != HandoffConfirmed || h.SendReason != "no_write" {
		t.Fatalf("%+v", h)
	}
	e.s.ITSM = &fakeITSM{err: errors.New("boom: status 500")}
	h = must(e.s.SendHandoff(ctx, org, anaA, h.ID))
	if h.Status != HandoffConfirmed || h.SendReason != "failed" {
		t.Fatalf("a failure is a code, never the error text: %+v", h)
	}
	h = must(e.s.MarkSent(ctx, org, anaA, h.ID, "INC0000777"))
	if h.Status != HandoffSent || h.ITSMRef != "INC0000777" || h.SentBy != "person" || h.SendReason != "" {
		t.Fatalf("%+v", h)
	}
	// created by the platform but the number was not readable: the person types it, once
	h2 := confirmed(t, e)
	e.s.ITSM = &fakeITSM{ref: ""}
	h2 = must(e.s.SendHandoff(ctx, org, anaA, h2.ID))
	if h2.Status != HandoffSent || h2.ITSMRef != "" || h2.SentBy != "platform" {
		t.Fatalf("%+v", h2)
	}
	h2 = must(e.s.MarkSent(ctx, org, anaA, h2.ID, "INC0000888"))
	if h2.ITSMRef != "INC0000888" {
		t.Fatalf("%+v", h2)
	}
	if _, err := e.s.MarkSent(ctx, org, anaA, h2.ID, "INC0000999"); !errors.Is(err, domain.ErrInvalid) {
		t.Fatalf("the number was overwritten: %v", err)
	}
}
