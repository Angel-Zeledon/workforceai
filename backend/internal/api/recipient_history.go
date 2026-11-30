package api

import (
	"net/http"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/gateway"
)

// addRecipientHistory adds context.recipient_history to the pending approvals that write to someone: per address, how
// many sends were already approved (case-insensitive) and when the last one was, counting only approvals the viewer
// sees (D3: a private department's approvals stay out). One query of recent approved sends plus the approved
// approvals, and only when some pending approval has recipients. Evidence only: nothing about what needs approval
// changes.
func (s *server) addRecipientHistory(r *http.Request, aps []domain.Approval) {
	if s.Gateway == nil {
		return
	}
	var idx []int
	for i := range aps {
		if aps[i].Status == domain.ApprovalPending && len(contextRecipients(aps[i].Context)) > 0 {
			idx = append(idx, i)
		}
	}
	if len(idx) == 0 {
		return
	}
	ctx, org := r.Context(), s.org(r)
	holds, err := s.Gateway.RecentApprovedHolds(ctx, org)
	if err != nil {
		return
	}
	approved, err := s.Store.ListApprovals(ctx, org, string(domain.ApprovalApproved))
	if err == nil {
		approved, err = s.visibleApprovals(r, approved)
	}
	if err != nil {
		return
	}
	ok := make(map[string]bool, len(approved))
	for _, a := range approved {
		ok[a.ID] = true
	}
	for _, i := range idx {
		aps[i].Context["recipient_history"] = gateway.RecipientHistoryOf(holds, func(id string) bool { return ok[id] }, contextRecipients(aps[i].Context))
	}
}

func contextRecipients(c map[string]any) []string {
	switch v := c["recipients"].(type) {
	case []string:
		return v
	case []any:
		out := make([]string, 0, len(v))
		for _, x := range v {
			if s, ok := x.(string); ok {
				out = append(out, s)
			}
		}
		return out
	}
	return nil
}
