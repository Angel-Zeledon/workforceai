package api

import (
	"errors"
	"io"
	"net/http"
	"os"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/license"
	"aiworkforce/backend/internal/onprem"
)

// On-premise license and offline-mode endpoints (docs/onprem/licencias.md, docs/onprem/sin-conexion.md).
//
//	GET  /api/v1/license/status   any signed-in person: is the product read-only, and until when (no customer details)
//	GET  /api/v1/license          org:manage: the license, what it covers, usage against its limits
//	POST /api/v1/license          org:manage: upload a license file (body = the file); verified before it is stored
//	GET  /api/v1/system/offline   org:manage: every configured endpoint outside the perimeter (modo sin conexion)
//
// Hosted installs answer mode "hosted" and never need a file. The gate (licenseGate) refuses writes while the license is
// read-only; these routes stay open so the way out is one upload away.

// licenseGate is the read-only mode of an expired or missing license: reads and exports pass, writes get 423.
func (s *server) licenseGate(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if s.License != nil && !s.License.Allowed(r.Method, r.URL.Path) {
			codeErr(w, http.StatusLocked, "license_read_only", "the license is expired or missing: the product is read-only")
			return
		}
		next.ServeHTTP(w, r)
	})
}

func (s *server) mountLicense(r chi.Router) {
	if s.License == nil {
		return
	}
	r.Get("/license/status", s.licenseStatusBrief)
	manage := s.can(auth.PermOrgManage)
	r.With(manage).Get("/license", s.getLicense)
	r.With(manage).Post("/license", s.postLicense)
	r.With(manage).Get("/system/offline", s.getOffline)
}

type licenseBrief struct {
	Mode     string        `json:"mode"`
	State    license.State `json:"state"`
	ReadOnly bool          `json:"read_only"`
	DaysLeft int           `json:"days_left"`
	// Warn is true when a person should hear about it (expiring, grace, read-only, invalid, clock rollback).
	Warn bool `json:"warn"`
}

func briefOf(mode string, st license.Status) licenseBrief {
	warn := st.State == license.StateExpiring || st.State == license.StateGrace || st.State == license.StateExpired ||
		st.State == license.StateInvalid || st.State == license.StateMissing || st.ClockRollback || st.MaintenanceExpired
	if mode != license.ModeOnPrem {
		warn = false
	}
	return licenseBrief{Mode: mode, State: st.State, ReadOnly: st.ReadOnly, DaysLeft: st.DaysLeft, Warn: warn}
}

func (s *server) licenseStatusBrief(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, briefOf(s.License.Mode, s.License.Status()))
}

type licenseView struct {
	Mode   string         `json:"mode"`
	Status license.Status `json:"status"`
	// Usage is how much of each limit is in use (-1 = unknown).
	Usage struct {
		Seats       int `json:"seats"`
		Departments int `json:"departments"`
	} `json:"usage"`
	Modules []moduleView `json:"modules"`
}

type moduleView struct {
	ID      string `json:"id"`
	Covered bool   `json:"covered"`
}

func (s *server) licenseView(r *http.Request) licenseView {
	st := s.License.Status()
	v := licenseView{Mode: s.License.Mode, Status: st}
	v.Usage.Seats, v.Usage.Departments = -1, -1
	if s.LicenseUsage != nil {
		v.Usage.Seats, v.Usage.Departments = s.LicenseUsage(r.Context(), s.org(r))
	}
	for _, m := range license.KnownModules {
		v.Modules = append(v.Modules, moduleView{ID: m, Covered: s.License.Covers(m)})
	}
	return v
}

func (s *server) getLicense(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, s.licenseView(r))
}

func (s *server) postLicense(w http.ResponseWriter, r *http.Request) {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
	raw, err := io.ReadAll(r.Body)
	if err != nil || len(raw) == 0 {
		codeErr(w, http.StatusBadRequest, "license_malformed", "the file is empty or too large")
		return
	}
	by := s.actor(r)
	if _, err := s.License.Upload(r.Context(), raw, by); err != nil {
		code, status := "license_invalid", http.StatusUnprocessableEntity
		switch {
		case errors.Is(err, license.ErrBadSig):
			code = "license_bad_signature"
		case errors.Is(err, license.ErrNoKey):
			code = "license_unknown_key"
		case errors.Is(err, license.ErrMalformed):
			code = "license_malformed"
		case errors.Is(err, license.ErrWrongInstall):
			code = "license_other_install"
		case errors.Is(err, license.ErrOlder):
			code = "license_older"
		case s.License.Mode != license.ModeOnPrem:
			code, status = "license_not_needed", http.StatusConflict
		default:
			s.fail(w, err)
			return
		}
		codeErr(w, status, code, "the license file was refused")
		return
	}
	if s.Rec != nil {
		st := s.License.Status()
		s.Rec.Audit(r.Context(), domain.AuditLog{OrgID: s.org(r), Actor: by, Action: "license.uploaded", Entity: "license", EntityID: st.LicenseID,
			Details: map[string]any{"state": st.State, "customer": st.Customer, "edition": st.Edition}})
	}
	writeJSON(w, http.StatusOK, s.licenseView(r))
}

func (s *server) getOffline(w http.ResponseWriter, r *http.Request) {
	var extra []onprem.Endpoint
	if s.RuntimeEndpoints != nil {
		extra = s.RuntimeEndpoints(r.Context())
	}
	writeJSON(w, http.StatusOK, onprem.Audit(os.Getenv, extra...))
}
