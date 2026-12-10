package api

import (
	"context"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/pilots"
)

func pilotGateServer(t *testing.T, authOn bool) *server {
	t.Helper()
	st := pilots.NewMemStore()
	now := time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC)
	_ = st.Put(context.Background(), "org1", pilots.Pilot{ID: "p1", Name: "Piloto", SponsorID: "boss", Status: pilots.StatusOpen, StartDate: "2026-12-01", DecisionDate: "2027-01-20",
		Participants: []pilots.Person{{UserID: "ana", Name: "Ana"}}, RestrictAccess: true, DataHandling: pilots.DataExportDelete, KeepDays: 30})
	return &server{Deps: Deps{AuthEnabled: authOn, Pilots: &pilots.Service{Store: st, Now: func() time.Time { return now }}}}
}

func callGate(s *server, p *auth.Principal) int {
	h := s.pilotGate(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusNoContent) }))
	r := httptest.NewRequest(http.MethodGet, "/api/v1/agents", nil)
	if p != nil {
		r = r.WithContext(auth.WithPrincipal(r.Context(), *p))
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r)
	return w.Code
}

func TestPilotGateLetsOnlyTheNamedPeopleAndAdministratorsIn(t *testing.T) {
	s := pilotGateServer(t, true)
	for name, tc := range map[string]struct {
		p    auth.Principal
		want int
	}{
		"named member":       {auth.Principal{UserID: "ana", OrgID: "org1", Role: auth.RoleMember}, http.StatusNoContent},
		"unnamed member":     {auth.Principal{UserID: "eva", OrgID: "org1", Role: auth.RoleMember}, http.StatusForbidden},
		"owner":              {auth.Principal{UserID: "eva", OrgID: "org1", Role: auth.RoleOwner}, http.StatusNoContent},
		"administrator":      {auth.Principal{UserID: "eva", OrgID: "org1", Role: auth.RoleAdmin}, http.StatusNoContent},
		"member of other co": {auth.Principal{UserID: "eva", OrgID: "org2", Role: auth.RoleMember}, http.StatusNoContent},
	} {
		p := tc.p
		if got := callGate(s, &p); got != tc.want {
			t.Errorf("%s: %d, want %d", name, got, tc.want)
		}
	}
}

func TestPilotGateIsNotAppliedWithoutAuthenticationOnPurpose(t *testing.T) {
	s := pilotGateServer(t, false)
	if got := callGate(s, nil); got != http.StatusNoContent {
		t.Fatalf("auth disabled: %d (nobody has an identity there, see pilotGate)", got)
	}
	if got := callGate(&server{}, nil); got != http.StatusNoContent {
		t.Fatalf("pilots not wired: %d", got)
	}
}
