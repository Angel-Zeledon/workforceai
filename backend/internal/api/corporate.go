package api

import (
	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/approvalsla"
	"aiworkforce/backend/internal/procurement"
	"aiworkforce/backend/internal/rollout"
)

// CorporateDeps groups what the corporate purchase and rollout features need; each one is optional (nil leaves its
// routes off).
type CorporateDeps struct {
	Rollout     *rollout.Service     // deployment by waves (rollout.go)
	Procurement *procurement.Service // invoices and the annual budget (procurement.go)
	ApprovalSLA *approvalsla.Service // plazos of the approvals (approval_sla.go)
}

// mountCorporate mounts the corporate features.
func (s *server) mountCorporate(r chi.Router) {
	if s.Corporate == nil {
		return
	}
	s.mountRollout(r)
	s.mountProcurement(r)
	s.mountApprovalSLA(r)
}
