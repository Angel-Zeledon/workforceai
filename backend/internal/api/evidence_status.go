package api

import (
	"context"
	"fmt"
	"net/http"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evidence"
	"aiworkforce/backend/internal/status"
)

// EvidenceBuilder is what the evidence export needs (internal/evidence.Builder).
type EvidenceBuilder interface {
	Build(ctx context.Context, org, actor string, p evidence.Period) (evidence.Result, error)
}

// Audit evidence for SOC 2 / ISO 27001 reviews, and the public status page.
//
//	POST /compliance/evidence-export   {from, to}  -> application/zip (manifest + signature). Compliance or platform function.
//	GET  /status                       public, cached: health of the app, the API, the runtime and the database, and the
//	                                   incidents the operator published. No tenant data and no internal detail.

func (s *server) mountEvidence(r chi.Router) {
	if s.Evidence == nil {
		return
	}
	r.With(s.requireRole(auth.RoleAdmin), s.requireFunction(auth.FuncCompliance, auth.FuncPlatform)).Post("/compliance/evidence-export", s.exportEvidence)
}

func (s *server) exportEvidence(w http.ResponseWriter, r *http.Request) {
	var in struct {
		From string `json:"from"`
		To   string `json:"to"`
	}
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	from, err := parseTime(in.From)
	if err == nil && from == nil {
		err = fmt.Errorf("%w: from is required", domain.ErrInvalid)
	}
	var to *time.Time
	if err == nil {
		if to, err = parseTime(in.To); err == nil && to == nil {
			err = fmt.Errorf("%w: to is required", domain.ErrInvalid)
		}
	}
	if err == nil && (!from.Before(*to) || to.Sub(*from) > 400*24*time.Hour) {
		err = fmt.Errorf("%w: the period must start before it ends and cover at most 400 days", domain.ErrInvalid)
	}
	if err != nil {
		s.fail(w, err)
		return
	}
	actor := "anonymous"
	if p, ok := auth.PrincipalFrom(r.Context()); ok {
		actor = p.UserID
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(10 * time.Minute))
	res, err := s.Evidence.Build(r.Context(), s.org(r), actor, evidence.Period{From: *from, To: *to})
	if err != nil {
		s.fail(w, err)
		return
	}
	h := w.Header()
	h.Set("Content-Type", "application/zip")
	h.Set("Content-Disposition", fmt.Sprintf(`attachment; filename="evidencia-%s.zip"`, time.Now().UTC().Format("20060102T150405Z")))
	h.Set("Cache-Control", "no-store")
	h.Set("X-Content-Type-Options", "nosniff")
	h.Set("X-Evidence-Key-Fingerprint", res.Manifest.Signature.Fingerprint)
	_, _ = w.Write(res.Zip)
}

// mountStatusPublic serves the public status page data. It is outside authentication on purpose.
func (s *server) mountStatusPublic(r chi.Router) {
	if s.Status == nil {
		return
	}
	r.Get("/status", func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "public, max-age=15")
		writeJSON(w, http.StatusOK, s.Status.Snapshot(r.Context()))
	})
}

var _ = status.Operational
