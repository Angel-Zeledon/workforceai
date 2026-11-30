package gateway

import (
	"context"
	"strings"
	"time"

	"aiworkforce/backend/internal/connections"
)

// Recipient history: the evidence on an approval card for an outgoing message ("you already approved 4 sends to this
// address, the last 3 days ago" or "first time this address is written to"). Computed from the sends a human approved
// (holds with an approval id), so a new recipient is a caution signal and a known one lowers the fatigue. It never
// changes what needs approval.
const (
	RecipientHistoryDays  = 180
	RecipientHistoryLimit = 500
)

// RecipientHistory is how many sends to one address were approved and when the last one was (nil = never).
type RecipientHistory struct {
	Address       string     `json:"address"`
	ApprovedCount int        `json:"approved_count"`
	LastAt        *time.Time `json:"last_at"`
}

// RecipientHistoryOf counts, per requested address (case-insensitive), the holds whose approval `allowed` accepts (the
// approvals the viewer may see; nil = all). One entry per address, in the order given; a never-written address has
// count 0 and no last_at.
func RecipientHistoryOf(holds []connections.Hold, allowed func(approvalID string) bool, addrs []string) []RecipientHistory {
	byAddr := map[string]int{}
	out := make([]RecipientHistory, 0, len(addrs))
	for _, a := range addrs {
		k := strings.ToLower(strings.TrimSpace(a))
		if _, dup := byAddr[k]; k == "" || dup {
			continue
		}
		byAddr[k] = len(out)
		out = append(out, RecipientHistory{Address: k})
	}
	for _, h := range holds {
		if h.ApprovalID == "" || (allowed != nil && !allowed(h.ApprovalID)) {
			continue
		}
		seen := map[string]bool{}
		for _, r := range h.Recipients {
			k := strings.ToLower(strings.TrimSpace(r))
			i, ok := byAddr[k]
			if !ok || seen[k] {
				continue
			}
			seen[k] = true
			e := &out[i]
			e.ApprovedCount++
			if e.LastAt == nil || h.CreatedAt.After(*e.LastAt) {
				t := h.CreatedAt
				e.LastAt = &t
			}
		}
	}
	return out
}

// RecentApprovedHolds is the single query behind the history (capped by days and count).
func (g *Gateway) RecentApprovedHolds(ctx context.Context, org string) ([]connections.Hold, error) {
	return g.Conns.Store.ListRecentApprovedHolds(ctx, org, g.now().AddDate(0, 0, -RecipientHistoryDays), RecipientHistoryLimit)
}
