package api_test

import (
	"encoding/json"
	"context"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/absences"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/offices"
)

// withAbsences installs the substitute approver like cmd/server does: it goes after withApprovers.
func withAbsences(d *api.Deps) {
	svc := &absences.Service{Store: absences.NewMemStore()}
	pol := offices.ApprovalPolicy{Svc: d.Offices, Substitutes: svc.Substitutes, Roles: func(ctx context.Context, _ string) (map[string]string, error) {
		p, _ := auth.PrincipalFrom(ctx)
		ms, err := d.Auth.ListMembers(ctx, p)
		out := map[string]string{}
		for _, m := range ms {
			out[m.UserID] = string(m.Role)
		}
		return out, err
	}}
	svc.Eligible = pol.CanSubstitute
	d.Orch.SetApproverPolicy(pol)
	d.Absences = svc
}

func TestSubstituteApproverEndToEnd(t *testing.T) {
	p := newOfficeApprovals(t, func(o *opts) {
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			withAbsences(d) // after withApprovers: it replaces the policy with the same rule plus substitutes
		}
	})
	e := p.e
	ana, beto := e.userID(p.ana), e.userID(p.beto)
	p.approval("ap-1", "legal")

	// beto is an admin outside Legal: not its responsible, so he does not decide its approvals
	p.decide("ap-1", p.beto, 403)

	// a window that has not started yet changes nothing
	now := time.Now().UTC()
	put := func(token string, sub string, from, until time.Time, want int) {
		t.Helper()
		resp, raw := e.do("PUT", api1+"/me/absence", token, map[string]any{"substitute_id": sub, "from": from.Format(time.RFC3339), "until": until.Format(time.RFC3339)}, nil)
		if resp.StatusCode != want {
			t.Fatalf("PUT /me/absence = %d, want %d: %s", resp.StatusCode, want, raw)
		}
	}
	put(p.ana, beto, now.Add(time.Hour), now.Add(3*time.Hour), 200)
	p.decide("ap-1", p.beto, 403)

	// refused: yourself, a window in the past, a stranger
	put(p.ana, ana, now.Add(-time.Hour), now.Add(time.Hour), 400)
	put(p.ana, beto, now.Add(-3*time.Hour), now.Add(-time.Hour), 400)
	put(p.ana, "u-nobody", now.Add(-time.Hour), now.Add(time.Hour), 400)

	// the real window
	put(p.ana, beto, now.Add(-time.Minute), now.Add(2*time.Hour), 200)
	mine := e.json("GET", api1+"/me/absence", p.ana, nil, 200)["absence"].(map[string]any)
	if mine["substitute_id"] != beto || mine["active"] != true {
		t.Fatalf("my absence = %v", mine)
	}

	// beto sees it as his to decide, "on behalf of" ana
	in := p.inbox(p.beto, "")
	if len(in.Items) != 1 || !in.Items[0].CanDecide || len(in.Items[0].OnBehalfOf) != 1 || in.Items[0].OnBehalfOf[0].ID != ana {
		t.Fatalf("beto's inbox = %+v", in.Items)
	}
	if in := p.inbox(p.ana, ""); len(in.Items) != 1 || len(in.Items[0].OnBehalfOf) != 0 {
		t.Fatalf("ana decides for herself: %+v", in.Items)
	}
	// carla (an admin outside Legal too) still cannot
	p.decide("ap-1", p.carla, 403)

	p.decide("ap-1", p.beto, 200)
	_, raw := e.do("GET", api1+"/audit?type=approval.approved", p.owner.AccessToken, nil, nil)
	if !strings.Contains(string(raw), "on behalf of") || !strings.Contains(string(raw), ana) {
		t.Fatalf("the audit trail does not say who decided for whom: %s", raw)
	}

	// a member cannot set someone else's absence; an admin can, and the rules of eligibility apply to them too
	if c := e.status("PUT", api1+"/absences/"+ana, p.ana, map[string]any{"substitute_id": beto, "from": now.Format(time.RFC3339), "until": now.Add(time.Hour).Format(time.RFC3339)}); c != 403 {
		t.Fatalf("a member setting an absence for others = %d", c)
	}
	e.json("PUT", api1+"/absences/"+e.userID(p.carla), p.owner.AccessToken, map[string]any{"substitute_id": e.userID(p.beto), "from": now.Add(-time.Minute).Format(time.RFC3339), "until": now.Add(time.Hour).Format(time.RFC3339)}, 400) // Privada is private: beto is outside it
	_, rawList := e.do("GET", api1+"/absences", p.owner.AccessToken, nil, nil)
	var listed []map[string]any
	_ = json.Unmarshal(rawList, &listed)
	if len(listed) != 1 {
		t.Fatalf("absences = %s", rawList)
	}

	// ending it ends the delegation
	p.approval("ap-2", "legal")
	if c := e.status("DELETE", api1+"/me/absence", p.ana, nil); c != 204 {
		t.Fatalf("DELETE /me/absence = %d", c)
	}
	p.decide("ap-2", p.beto, 403)
	if got := e.json("GET", api1+"/me/absence", p.ana, nil, 200)["absence"]; got != nil {
		t.Fatalf("absence after delete = %v", got)
	}
}
