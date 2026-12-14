package auth

import (
	"errors"
	"net/http"
	"strings"
	"testing"
)

func TestRegisterWithoutConsentIsRefused(t *testing.T) {
	h := newHTTPEnv(t, HandlerConfig{})
	for name, body := range map[string]map[string]any{
		"no box":    {"email": "a@acme-co.com", "password": goodPW, "name": "Ana", "org_name": "Acme Co"},
		"box false": {"email": "a@acme-co.com", "password": goodPW, "name": "Ana", "org_name": "Acme Co", "accept_terms": false},
	} {
		w := h.do("POST", "/auth/register", "", body)
		if w.Code != http.StatusUnprocessableEntity || !strings.Contains(w.Body.String(), `"consent_required"`) {
			t.Fatalf("%s: %d %s", name, w.Code, w.Body)
		}
		if _, err := h.store.UserByEmail(bg, "a@acme-co.com"); !errors.Is(err, ErrNotFound) {
			t.Fatalf("%s: the account was created without consent (%v)", name, err)
		}
	}
}

func TestRegisterKeepsProofOfConsent(t *testing.T) {
	h := newHTTPEnv(t, HandlerConfig{})
	w := h.do("POST", "/auth/register", "", map[string]any{"email": "a@acme-co.com", "password": goodPW, "name": "Ana", "org_name": "Acme Co",
		"accept_terms": true, "locale": "pt"})
	if w.Code != http.StatusCreated {
		t.Fatalf("register: %d %s", w.Code, w.Body)
	}
	u, _ := h.store.UserByEmail(bg, "a@acme-co.com")
	ms, _ := h.store.MembershipsOf(bg, u.ID)
	got, err := h.svc.LegalAcceptancesOf(bg, ms[0].OrgID, u.ID)
	if err != nil || len(got) != 2 {
		t.Fatalf("proof = %v, %v", got, err)
	}
	docs := map[string]bool{}
	for _, a := range got {
		docs[a.Document] = true
		if a.Version != LegalVersion || a.Via != ViaSignup || a.Locale != "pt" || a.AcceptedAt.IsZero() {
			t.Errorf("row = %+v", a)
		}
	}
	if !docs[DocTerms] || !docs[DocPrivacy] {
		t.Errorf("documents = %v, want terms and privacy", docs)
	}
}

func TestTrialNeedsConsentAndKeepsProof(t *testing.T) {
	e := trialEnv(t)
	if _, err := e.svc.CreateTrialConsented(bg, "es", false, ""); !errors.Is(err, ErrConsentRequired) {
		t.Fatalf("without the box = %v, want ErrConsentRequired", err)
	}
	acct, err := e.svc.CreateTrialConsented(bg, "es", true, LegalVersion)
	if err != nil {
		t.Fatal(err)
	}
	u, _ := e.store.UserByEmail(bg, acct.Email)
	ms, _ := e.store.MembershipsOf(bg, u.ID)
	got, _ := e.svc.LegalAcceptancesOf(bg, ms[0].OrgID, u.ID)
	if len(got) != 2 || got[0].Via != ViaTrial {
		t.Fatalf("proof = %+v", got)
	}
}

func TestInvitationAcceptNeedsConsent(t *testing.T) {
	h := newHTTPEnv(t, HandlerConfig{})
	w := h.do("POST", "/auth/invitations/accept", "", map[string]any{"token": "whatever", "name": "X", "password": goodPW})
	if w.Code != http.StatusUnprocessableEntity || !strings.Contains(w.Body.String(), `"consent_required"`) {
		t.Fatalf("accept without the box: %d %s", w.Code, w.Body)
	}
}
