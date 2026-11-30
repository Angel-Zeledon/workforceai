package api_test

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/gateway"
)

// historyOf reads the recipient_history of a pending approval from GET /approvals as the given token.
func (p *officeApprovals) historyOf(token, approvalID string) []gateway.RecipientHistory {
	p.e.t.Helper()
	resp, raw := p.e.do("GET", api1+"/approvals?status=pending", token, nil, nil)
	if resp.StatusCode != 200 {
		p.e.t.Fatalf("GET /approvals = %d %s", resp.StatusCode, raw)
	}
	var list []struct {
		ID      string `json:"id"`
		Context struct {
			History []gateway.RecipientHistory `json:"recipient_history"`
		} `json:"context"`
	}
	if err := json.Unmarshal(raw, &list); err != nil {
		p.e.t.Fatal(err)
	}
	for _, a := range list {
		if a.ID == approvalID {
			return a.Context.History
		}
	}
	p.e.t.Fatalf("approval %s not listed for this reader: %s", approvalID, raw)
	return nil
}

// A draft nobody edited has no "original"; after a person edits it, the agent's first text stays (even through a
// second edit) so the card can show what changed.
func TestOutboxKeepsTheAgentsOriginalAfterAnEdit(t *testing.T) {
	var gw *gateway.Gateway
	p := newOfficeApprovals(t, withGateway(&gw))
	id, _ := p.outboxItem(gw, "sales")
	find := func() map[string]any {
		for _, it := range p.outbox(p.owner.AccessToken) {
			if it["id"] == id {
				return it
			}
		}
		t.Fatal("item missing")
		return nil
	}
	if _, has := find()["original"]; has {
		t.Fatal("an unedited draft already has an original")
	}
	for _, subj := range []string{"Hola 2", "Hola 3"} {
		p.e.json("PATCH", api1+"/outbox/"+id, p.owner.AccessToken, map[string]any{"subject": subj, "body": "Otro texto"}, 200)
	}
	o, _ := find()["original"].(map[string]any)
	if o == nil || o["subject"] != "Hola sales" || o["body"] != "Texto" {
		t.Fatalf("original = %v, want the agent's first text", o)
	}
}

// past records an approved send of agent to the addresses (an approved approval plus the hold it produced).
func (p *officeApprovals) past(gw *gateway.Gateway, id, agent, status string, ago time.Duration, rcpt ...string) {
	p.e.t.Helper()
	ctx, at := context.Background(), time.Now().UTC().Add(-ago)
	if err := p.e.store.CreateApproval(ctx, p.org, domain.Approval{ID: id, TaskID: "t-" + id, AgentID: agent, Action: "send", Title: id, Risk: "high",
		Status: domain.ApprovalApproved, CreatedAt: at, RequiredApprovals: 1, Decisions: []domain.ApprovalDecision{}}); err != nil {
		p.e.t.Fatal(err)
	}
	if err := gw.Conns.Store.PutHold(ctx, connections.Hold{ID: "hold-" + id, OrgID: p.org, AgentID: agent, ApprovalID: id, Tool: "email", Action: "send",
		Recipients: rcpt, Status: status, CreatedAt: at, HoldUntil: at}); err != nil {
		p.e.t.Fatal(err)
	}
}

// The history counts the sends already approved to the same address (case-insensitive), the last one's date, only the
// approvals the reader sees, and ignores cancelled sends and old ones.
func TestApprovalCarriesRecipientHistory(t *testing.T) {
	var gw *gateway.Gateway
	p := newOfficeApprovals(t, withGateway(&gw))
	_, pending := p.outboxItem(gw, "sales") // pending send to laura@acme.com
	p.past(gw, "h1", "sales", connections.HoldSent, 3*24*time.Hour, "Laura@Acme.com")
	p.past(gw, "h2", "sales", connections.HoldSent, 10*24*time.Hour, "laura@acme.com", "otro@acme.com")
	p.past(gw, "h3", "sales", connections.HoldCancelled, time.Hour, "laura@acme.com")                      // cancelled: not a send
	p.past(gw, "h4", "sales", connections.HoldSent, 400*24*time.Hour, "laura@acme.com")                    // beyond the lookback
	p.past(gw, "h5", "hr", connections.HoldSent, 2*24*time.Hour, "laura@acme.com")                         // a private office's
	for _, tc := range []struct {
		who   string
		token string
		want  int
	}{{"carla", p.carla, 3}, {"beto", p.beto, 2}} { // only the private office's head sees its send
		h := p.historyOf(tc.token, pending)
		if len(h) != 1 || h[0].Address != "laura@acme.com" || h[0].ApprovedCount != tc.want || h[0].LastAt == nil {
			t.Fatalf("%s: history = %+v, want 1 address with %d approved", tc.who, h, tc.want)
		}
	}
	if h := p.historyOf(p.beto, pending); time.Since(*h[0].LastAt) < 3*24*time.Hour-time.Minute || time.Since(*h[0].LastAt) > 3*24*time.Hour+time.Minute {
		t.Fatalf("beto's last_at = %v, want about 3 days ago", h[0].LastAt)
	}
}
