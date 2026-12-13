package api_test

import (
	"context"
	"errors"
	"strconv"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/triggers"
)

type apiSealer struct{}

func (apiSealer) Enabled() bool { return true }
func (apiSealer) Seal(_ context.Context, o, p string, plain []byte) ([]byte, error) {
	return []byte(o + "|" + p + "|" + string(plain)), nil
}
func (apiSealer) Unseal(_ context.Context, o, p string, sealed []byte) ([]byte, error) {
	pre := o + "|" + p + "|"
	if !strings.HasPrefix(string(sealed), pre) {
		return nil, errors.New("wrong key")
	}
	return []byte(strings.TrimPrefix(string(sealed), pre)), nil
}

type apiRequests struct{ sent []triggers.TriggeredRequest }

func (a *apiRequests) SubmitTriggered(_ context.Context, _ string, r triggers.TriggeredRequest) (string, error) {
	a.sent = append(a.sent, r)
	return "req-" + strconv.Itoa(len(a.sent)), nil
}

// Triggers and data-protection rules end to end: who manages what, the secret shown once, the public endpoint with a
// signed body, and the DLP changes reserved to the platform administration and compliance.
func TestTriggersAndDLPEndToEnd(t *testing.T) {
	reqs := &apiRequests{}
	p := newOfficeApprovals(t, func(o *opts) {
		o.v2 = true
		prev := o.deps
		o.deps = func(d *api.Deps) {
			if prev != nil {
				prev(d)
			}
			d.Triggers = triggers.New(triggers.Config{Store: triggers.NewMemStore(), Requests: reqs, Sealer: apiSealer{}})
			d.DLP = &dlp.Service{Store: dlp.NewMemStore(), Offices: d.Offices}
		}
	})
	e := p.e
	emp := e.member(p.owner, "emp-trg@example.com", auth.RoleMember)
	var legal string
	for _, o := range e.json("GET", api1+"/offices", p.owner.AccessToken, nil, 200)["offices"].([]any) {
		if row := o.(map[string]any); row["name"] == "Legal" {
			legal = row["id"].(string)
		}
	}
	if legal == "" {
		t.Fatal("office not found")
	}
	list := api1 + "/offices/" + legal + "/triggers"
	body := map[string]any{"name": "Contratos", "kind": "webhook", "instruction": "Revisa el contrato que llegó.", "cooldown_seconds": 0}

	// who manages: an employee does not even see that the department has triggers
	e.json("GET", list, emp, nil, 404)
	e.json("POST", list, emp, body, 404)
	made := e.json("POST", list, p.ana, body, 201) // the leader of the department
	secret, _ := made["secret"].(string)
	id, _ := made["id"].(string)
	if !strings.HasPrefix(secret, "whsec_") || id == "" || made["event_path"] != "/api/v1/triggers/"+id+"/events" {
		t.Fatalf("created = %v", made)
	}
	if got := e.json("GET", api1+"/triggers/"+id, p.ana, nil, 200); got["secret"] != nil || got["SecretSealed"] != nil || strings.Contains(strings.ToLower(strings.Join(keysOf(got), ",")), "sealed") {
		t.Fatalf("a secret leaked in the read: %v", got)
	}
	e.json("GET", api1+"/triggers/"+id, emp, nil, 404)
	e.json("PATCH", api1+"/triggers/"+id, emp, map[string]any{"enabled": false}, 404)
	e.json("DELETE", api1+"/triggers/"+id, emp, nil, 404)

	// the public endpoint
	ts := time.Now().Unix()
	payload := []byte(`{"type":"contract.signed","id":"C-7"}`)
	send := func(sig string, wantStatus int) map[string]any {
		t.Helper()
		resp, raw := e.do("POST", api1+"/triggers/"+id+"/events", "", payload, map[string]string{
			"X-AIW-Timestamp": strconv.FormatInt(ts, 10), "X-AIW-Signature": sig, "X-AIW-Event-Id": "evt-1"})
		if resp.StatusCode != wantStatus {
			t.Fatalf("status %d (want %d): %s", resp.StatusCode, wantStatus, raw)
		}
		return nil
	}
	send("v1=deadbeef", 401)
	send(triggers.SignV2("whsec_forged", ts, "evt-1", "", payload), 401)
	send(triggers.SignV2(secret, ts, "evt-1", "", payload), 200)
	send(triggers.SignV2(secret, ts, "evt-1", "", payload), 200) // the replay: answered, nothing starts
	if len(reqs.sent) != 1 || reqs.sent[0].OfficeID != legal {
		t.Fatalf("requests started: %+v", reqs.sent)
	}
	runs := e.json("GET", api1+"/triggers/"+id+"/runs", p.ana, nil, 200)["runs"].([]any)
	if len(runs) != 2 {
		t.Fatalf("runs: %v", runs)
	}
	e.json("GET", api1+"/triggers/"+id+"/runs", emp, nil, 404)

	// rotation: a new secret, shown once
	rot := e.json("POST", api1+"/triggers/"+id+"/rotate-secret", p.ana, nil, 200)
	if rot["secret"] == "" || rot["secret"] == secret {
		t.Fatalf("rotated = %v", rot)
	}
	e.json("PATCH", api1+"/triggers/"+id, p.ana, map[string]any{"enabled": false}, 200)
	e.json("DELETE", api1+"/triggers/"+id, p.ana, nil, 204)

	// data protection: everybody who can read agents sees the kinds, only the platform administration or compliance change rules
	if d := e.json("GET", api1+"/dlp/detectors", emp, nil, 200); len(d["detectors"].([]any)) < 8 || d["can_change"] != false {
		t.Fatalf("detectors = %v", d)
	}
	rule := map[string]any{"scope": "office", "target_id": legal, "direction": "both", "detectors": []string{"iban"}, "action": "block"}
	e.json("POST", api1+"/dlp/rules", emp, rule, 403)
	e.json("POST", api1+"/dlp/rules", p.ana, rule, 403) // a leader asks, she does not change
	created := e.json("POST", api1+"/dlp/rules", p.owner.AccessToken, rule, 201)
	if created["id"] == "" {
		t.Fatalf("rule = %v", created)
	}
	view := e.json("GET", api1+"/offices/"+legal+"/dlp", p.ana, nil, 200)
	if len(view["own"].([]any)) != 1 || view["can_change"] != false {
		t.Fatalf("the leader sees her department's rules: %v", view)
	}
	e.json("GET", api1+"/offices/"+legal+"/dlp", emp, nil, 404)
	e.json("PATCH", api1+"/dlp/rules/"+created["id"].(string), p.owner.AccessToken, map[string]any{"scope": "office", "target_id": legal, "direction": "out", "detectors": []string{"iban", "card"}, "action": "mask"}, 200)
	e.json("DELETE", api1+"/dlp/rules/"+created["id"].(string), p.owner.AccessToken, nil, 204)
	_, raw := e.do("GET", api1+"/audit?type=dlp.rule_created", p.owner.AccessToken, nil, nil)
	if !strings.Contains(string(raw), "dlp.rule_created") {
		t.Errorf("rule change not audited: %s", raw)
	}
}

func keysOf(m map[string]any) []string {
	out := make([]string, 0, len(m))
	for k := range m {
		out = append(out, k)
	}
	return out
}
