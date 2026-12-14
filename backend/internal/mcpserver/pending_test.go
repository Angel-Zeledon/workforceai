package mcpserver

import (
	"context"
	"errors"
	"net/http"
	"strings"
	"testing"
	"time"
)

// The confirmation on screen of a destructive tool: the person confirms or rejects it without repeating the call; it can
// expire; nobody but the person who made the call can decide it; the code of the client keeps working and the tool never
// runs twice.

const killRoute = "POST /org/controls/kill-switch"

func pendingWorld(t *testing.T) (*Server, *fakeBackend, Actor, map[string]any) {
	t.Helper()
	s, fb := newTest()
	_ = s.Rules.Put(context.Background(), "o1", Rule{Scope: ScopeCompany, Tool: "kill_switch", Enabled: true})
	return s, fb, actor(ScopeWrite), map[string]any{"level": "freeze", "reason": "prueba"}
}

// firstCall makes the first call and returns the code the client got and the confirmation the person sees.
func firstCall(t *testing.T, s *Server, fb *fakeBackend, a Actor, args map[string]any) (code string, p Pending) {
	t.Helper()
	_, txt := call(t, s, withRules(s, a), "kill_switch", args)
	if len(fb.calls) != 0 || !strings.Contains(txt, "DESTRUCTIVA") {
		t.Fatalf("the first call must only ask for confirmation: %q %v", txt, fb.calls)
	}
	if !strings.Contains(txt, "Te necesitan") {
		t.Fatalf("the answer must say the person can confirm on screen: %q", txt)
	}
	code = strings.Fields(txt[strings.Index(txt, "confirmation_token = ")+len("confirmation_token = "):])[0]
	mine, err := s.Mine(context.Background(), a.Org, a.UserID)
	if err != nil || len(mine) != 1 {
		t.Fatalf("the person must see exactly one confirmation: %v %v", mine, err)
	}
	return code, mine[0]
}

func ran(fb *fakeBackend) int {
	n := 0
	for _, c := range fb.calls {
		if strings.HasPrefix(c, killRoute) {
			n++
		}
	}
	return n
}

func audited(fb *fakeBackend, action string) int {
	n := 0
	for _, a := range fb.actions {
		if a == action {
			n++
		}
	}
	return n
}

func TestScreenConfirmationRunsTheToolOnceAndBurnsTheCode(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	code, p := firstCall(t, s, fb, a, args)
	if p.Tool != "kill_switch" || p.AppName != "Claude" {
		t.Fatalf("what the person sees: %+v", p)
	}
	out, err := s.Resolve(context.Background(), a, p.ID, true)
	if err != nil || out.Status != "done" {
		t.Fatalf("confirm = %+v %v", out, err)
	}
	if ran(fb) != 1 || strings.Contains(fb.calls[0], "confirmation_token") {
		t.Fatalf("the tool must run exactly once, without the code: %v", fb.calls)
	}
	if audited(fb, "mcp.confirmation_confirmed") != 1 || audited(fb, "mcp.tool_call") != 1 {
		t.Fatalf("audit: %v", fb.actions)
	}
	// the code of the client does not work any more, and the screen does not run it twice
	withCode := map[string]any{"level": "freeze", "reason": "prueba", "confirmation_token": code}
	if res, _ := call(t, s, withRules(s, a), "kill_switch", withCode); res["isError"] != true || ran(fb) != 1 {
		t.Fatal("the code still worked after the screen confirmed")
	}
	if _, err := s.Resolve(context.Background(), a, p.ID, true); !errors.Is(err, ErrPendingDecided) || ran(fb) != 1 {
		t.Fatalf("a second confirmation = %v (ran %d)", err, ran(fb))
	}
	if left, _ := s.Mine(context.Background(), a.Org, a.UserID); len(left) != 0 {
		t.Fatalf("a decided confirmation is still listed: %v", left)
	}
}

func TestScreenRejectionRunsNothingAndBurnsTheCode(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	code, p := firstCall(t, s, fb, a, args)
	out, err := s.Resolve(context.Background(), a, p.ID, false)
	if err != nil || out.Status != "rejected" {
		t.Fatalf("reject = %+v %v", out, err)
	}
	if ran(fb) != 0 || audited(fb, "mcp.confirmation_rejected") != 1 {
		t.Fatalf("a rejection ran something or was not audited: %v %v", fb.calls, fb.actions)
	}
	args["confirmation_token"] = code
	if res, _ := call(t, s, withRules(s, a), "kill_switch", args); res["isError"] != true || ran(fb) != 0 {
		t.Fatal("the code worked after the person rejected it")
	}
	if _, err := s.Resolve(context.Background(), a, p.ID, true); !errors.Is(err, ErrPendingDecided) || ran(fb) != 0 {
		t.Fatalf("confirming a rejected one = %v", err)
	}
}

func TestScreenConfirmationExpires(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	_, p := firstCall(t, s, fb, a, args)
	s.Now = func() time.Time { return time.Now().Add(pendingTTL + time.Minute) }
	if _, err := s.Resolve(context.Background(), a, p.ID, true); !errors.Is(err, ErrPendingExpired) {
		t.Fatalf("an expired confirmation = %v", err)
	}
	if ran(fb) != 0 || audited(fb, "mcp.confirmation_expired") != 1 {
		t.Fatalf("an expired confirmation ran or was not audited: %v %v", fb.calls, fb.actions)
	}
	if left, _ := s.Mine(context.Background(), a.Org, a.UserID); len(left) != 0 {
		t.Fatalf("an expired confirmation is still listed: %v", left)
	}
}

func TestOnlyThePersonWhoMadeTheCallDecides(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	_, p := firstCall(t, s, fb, a, args)
	other := actor(ScopeWrite)
	other.UserID = "u2"
	admin := actor(ScopeWrite) // even someone who could run the tool themselves
	admin.UserID = "boss"
	for _, who := range []Actor{other, admin} {
		for _, confirm := range []bool{true, false} {
			if _, err := s.Resolve(context.Background(), who, p.ID, confirm); !errors.Is(err, ErrPendingNotFound) {
				t.Fatalf("%s decided someone else's confirmation (confirm=%v): %v", who.UserID, confirm, err)
			}
		}
	}
	if ran(fb) != 0 {
		t.Fatalf("someone else's decision ran the tool: %v", fb.calls)
	}
	if audited(fb, "mcp.confirmation_denied") != 4 {
		t.Fatalf("the attempts were not audited: %v", fb.actions)
	}
	if theirs, _ := s.Mine(context.Background(), "o1", "u2"); len(theirs) != 0 {
		t.Fatalf("another person sees it: %v", theirs)
	}
	// another organization cannot reach it either
	foreign := actor(ScopeWrite)
	foreign.Org = "o2"
	if _, err := s.Resolve(context.Background(), foreign, p.ID, true); !errors.Is(err, ErrPendingNotFound) {
		t.Fatalf("another organization = %v", err)
	}
	// and the real person still can
	if out, err := s.Resolve(context.Background(), a, p.ID, true); err != nil || out.Status != "done" || ran(fb) != 1 {
		t.Fatalf("the owner of the call after the attempts: %+v %v", out, err)
	}
}

func TestTheCodeOfTheClientStillWorksAndTheScreenThenCannotRunItAgain(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	code, p := firstCall(t, s, fb, a, args)
	args["confirmation_token"] = code
	if res, _ := call(t, s, withRules(s, a), "kill_switch", args); res["isError"] == true || ran(fb) != 1 {
		t.Fatalf("the flow by code stopped working: %v", fb.calls)
	}
	if _, err := s.Resolve(context.Background(), a, p.ID, true); !errors.Is(err, ErrPendingDecided) || ran(fb) != 1 {
		t.Fatalf("the screen ran it a second time: %v (ran %d)", err, ran(fb))
	}
	if left, _ := s.Mine(context.Background(), a.Org, a.UserID); len(left) != 0 {
		t.Fatalf("still listed after the code was used: %v", left)
	}
}

func TestScreenConfirmationRechecksTheSwitchesAndRights(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	_, p := firstCall(t, s, fb, a, args)
	// the company turns the tool off after the call
	_ = s.Rules.Put(context.Background(), "o1", Rule{Scope: ScopeCompany, Tool: "kill_switch", Enabled: false})
	out, err := s.Resolve(context.Background(), a, p.ID, true)
	if err != nil || out.Status != "failed" || ran(fb) != 0 {
		t.Fatalf("a tool turned off ran anyway: %+v %v %v", out, err, fb.calls)
	}
	if strings.Contains(out.Message, "kill_switch") || strings.Contains(out.Message, "{") {
		t.Fatalf("the message must be plain words: %q", out.Message)
	}
}

func TestScreenConfirmationReportsAFailureInPlainWords(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	fb.status[killRoute] = http.StatusForbidden
	_, p := firstCall(t, s, fb, a, args)
	out, err := s.Resolve(context.Background(), a, p.ID, true)
	if err != nil || out.Status != "failed" || out.Message == "" {
		t.Fatalf("a refused tool = %+v %v", out, err)
	}
	if strings.Contains(out.Message, "403") || strings.Contains(out.Message, "{") {
		t.Fatalf("technical text on screen: %q", out.Message)
	}
}

func TestTheSameCallMadeAgainSupersedesTheOldConfirmation(t *testing.T) {
	s, fb, a, args := pendingWorld(t)
	_, first := firstCall(t, s, fb, a, args)
	_, txt := call(t, s, withRules(s, a), "kill_switch", args) // the client asks again: new code, new confirmation
	if !strings.Contains(txt, "confirmation_token") {
		t.Fatal(txt)
	}
	mine, _ := s.Mine(context.Background(), a.Org, a.UserID)
	if len(mine) != 1 || mine[0].ID == first.ID {
		t.Fatalf("one open confirmation per call: %v", mine)
	}
	if _, err := s.Resolve(context.Background(), a, first.ID, true); !errors.Is(err, ErrPendingDecided) || ran(fb) != 0 {
		t.Fatalf("a superseded confirmation ran: %v", err)
	}
}
