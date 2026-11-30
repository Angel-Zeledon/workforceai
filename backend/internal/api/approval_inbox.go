package api

import (
	"context"
	"net/http"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

// getApprovalInbox: GET /approvals/inbox (approvals:read), the cross-project inbox of B17
// (docs/architecture/approvals-inbox.md). Read-only: deciding stays on POST /approvals/{id}/decision and
// POST /approvals/batch. The devil's advocate summary is only read from its cache, never generated here.
func (s *server) getApprovalInbox(w http.ResponseWriter, r *http.Request) {
	ctx, org := r.Context(), s.org(r)
	pending, err := s.Store.ListApprovals(ctx, org, string(domain.ApprovalPending))
	if err != nil {
		s.fail(w, err)
		return
	}
	history, err := s.Store.ListApprovals(ctx, org, "")
	if err == nil { // D3: a private department's approvals are its members'
		if pending, err = s.visibleApprovals(r, pending); err == nil {
			history, err = s.visibleApprovals(r, history)
		}
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	tasks := map[string]domain.Task{}
	for i := range pending {
		pending[i].Context = s.approvalContext(pending[i].ID)
		if _, seen := tasks[pending[i].TaskID]; seen || pending[i].TaskID == "" {
			continue
		}
		if t, err := s.Store.GetTask(ctx, org, pending[i].TaskID); err == nil {
			tasks[t.ID] = t
		}
	}
	s.addRecipientHistory(r, pending)
	in := application.InboxInput{Pending: pending, History: history, Tasks: tasks, Now: time.Now().UTC()}
	// E0 "my approvals": ?mine=requested (the ones I asked for) or ?mine=decidable (the ones I can decide)
	switch mine := r.URL.Query().Get("mine"); mine {
	case "", application.InboxMineRequested, application.InboxMineDecidable:
		in.Mine = mine
	default:
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "mine must be requested or decidable"})
		return
	}
	if p, ok := auth.PrincipalFrom(ctx); ok {
		in.Viewer, in.ViewerRole, in.ViewerCanDecide = p.UserID, string(p.Role), p.Can(auth.PermApprovalsDecide)
	} else if !s.AuthEnabled {
		// the demo without accounts acts as its owner: everything is decidable, nothing was "asked by me"
		in.Viewer, in.ViewerRole, in.ViewerCanDecide = "demo", string(auth.RoleOwner), true
	}
	s.inboxOffices(r, &in) // D3: an office's approvals are decided by its responsibles
	if s.Projects != nil {
		in.ProjectOf = func(requestID string) string { return s.Projects.ProjectIDForRequest(ctx, org, requestID) }
		var names map[string]string
		in.ProjectName = func(id string) string {
			if names == nil {
				names = projectNames(ctx, s)
			}
			return names[id]
		}
	}
	if s.DevilsAdvocate != nil {
		in.Counter = func(id string) (domain.Counterargument, bool) {
			c, err := s.DevilsAdvocate.Get(ctx, id)
			return c, err == nil
		}
	}
	writeJSON(w, http.StatusOK, application.BuildApprovalInbox(in))
}

func projectNames(ctx context.Context, s *server) map[string]string {
	out := map[string]string{}
	list, err := s.Projects.List(ctx)
	if err != nil {
		return out
	}
	for _, p := range list {
		out[p.ID] = p.Name
	}
	return out
}
