package api

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/outcomes"
	"aiworkforce/backend/internal/pilots"
)

type endMetrics struct{}

func (endMetrics) Tasks(context.Context, string, map[string]bool, time.Time, time.Time) (outcomes.Measures, error) {
	return outcomes.Measures{}, nil
}
func (endMetrics) Usage(context.Context, string, map[string]bool, []string, time.Time, time.Time) (pilots.Usage, error) {
	return pilots.Usage{}, nil
}

type endData struct{ scheduled int }

func (*endData) Inspect(context.Context, string, time.Duration) (pilots.Inspection, error) {
	return pilots.Inspection{At: time.Now().Add(7 * 24 * time.Hour)}, nil
}
func (d *endData) Schedule(context.Context, string, string, time.Duration) (time.Time, error) {
	d.scheduled++
	return time.Now().Add(7 * 24 * time.Hour), nil
}

func endServer(handling string, otherUse []string) (*server, *endData) {
	st := pilots.NewMemStore()
	_ = st.Put(context.Background(), "org1", pilots.Pilot{ID: "p1", Name: "Piloto", SponsorID: "boss", Status: pilots.StatusOpen, StartDate: "2026-12-01", DecisionDate: "2027-01-20",
		Participants: []pilots.Person{{UserID: "ana", Name: "Ana"}}, Offices: []string{"ventas"}, RestrictAccess: true, DataHandling: handling, KeepDays: 30})
	d := &endData{}
	svc := &pilots.Service{Store: st, Data: d, Metrics: endMetrics{}, Tree: nil,
		OrgName:  func(context.Context, string) (string, error) { return "Acme", nil },
		OtherUse: func(context.Context, string, pilots.Pilot) ([]string, error) { return otherUse, nil },
		Now:      func() time.Time { return time.Date(2026, 12, 9, 10, 0, 0, 0, time.UTC) }}
	return &server{Deps: Deps{AuthEnabled: true, Pilots: svc, MaxBodyBytes: 1 << 20}}, d
}

func endCall(s *server, role auth.Role, body string) (int, map[string]string) {
	r := httptest.NewRequest(http.MethodPost, "/pilots/p1/decision", strings.NewReader(body))
	rc := chi.NewRouteContext()
	rc.URLParams.Add("id", "p1")
	ctx := context.WithValue(r.Context(), chi.RouteCtxKey, rc)
	ctx = application.WithOrg(auth.WithPrincipal(ctx, auth.Principal{UserID: "u", OrgID: "org1", Role: role}), "org1")
	w := httptest.NewRecorder()
	s.decidePilot(w, r.WithContext(ctx))
	var out map[string]string
	_ = json.Unmarshal(w.Body.Bytes(), &out)
	return w.Code, out
}

func TestAnAdministratorCannotEndAPilotWithDeletionButTheOwnerCan(t *testing.T) {
	for _, handling := range []string{pilots.DataDelete, pilots.DataExportDelete} {
		s, d := endServer(handling, nil)
		body := `{"outcome":"end","confirm_org_name":"Acme"}`
		if code, out := endCall(s, auth.RoleAdmin, body); code != http.StatusForbidden || out["code"] != "pilot_owner_only" || !strings.Contains(out["message"], "dueño") {
			t.Fatalf("%s admin: %d %v", handling, code, out)
		}
		if code, out := endCall(s, auth.RoleOwner, `{"outcome":"end"}`); code != http.StatusBadRequest || out["code"] != "pilot_confirm_name" {
			t.Fatalf("%s owner without the name: %d %v", handling, code, out)
		}
		if code, out := endCall(s, auth.RoleOwner, `{"outcome":"end","confirm_org_name":"Otra"}`); code != http.StatusBadRequest || out["code"] != "pilot_confirm_name" {
			t.Fatalf("%s owner with another name: %d %v", handling, code, out)
		}
		if d.scheduled != 0 {
			t.Fatalf("%s: nothing is scheduled by a refused end", handling)
		}
		if code, out := endCall(s, auth.RoleOwner, body); code != http.StatusOK {
			t.Fatalf("%s owner: %d %v", handling, code, out)
		}
		if d.scheduled != 1 {
			t.Fatalf("%s: the deletion is scheduled once: %d", handling, d.scheduled)
		}
	}
}

func TestEndingWithDeletionIsRefusedInPlainSpanishWhenTheCompanyIsInUse(t *testing.T) {
	s, d := endServer(pilots.DataDelete, []string{pilots.BlockPaidPlan, pilots.BlockDepartments})
	code, out := endCall(s, auth.RoleOwner, `{"outcome":"end","confirm_org_name":"Acme"}`)
	if code != http.StatusConflict || out["code"] != "pilot_delete_blocked" || !strings.Contains(out["message"], "plan de pago") || !strings.Contains(out["message"], "departamentos") || d.scheduled != 0 {
		t.Fatalf("%d %v scheduled=%d", code, out, d.scheduled)
	}
}

func TestEndingWithTheDefaultKeepNeedsNeitherOwnerNorName(t *testing.T) {
	s, d := endServer(pilots.DataKeep, []string{pilots.BlockPaidPlan})
	if code, out := endCall(s, auth.RoleAdmin, `{"outcome":"end"}`); code != http.StatusOK || d.scheduled != 0 {
		t.Fatalf("%d %v scheduled=%d", code, out, d.scheduled)
	}
}
