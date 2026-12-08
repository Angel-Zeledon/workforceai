package api

import (
	"errors"
	"net/http"
	"time"

	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// GET /contract: the contract of the organization on the Corporativo plan, READ ONLY, for its direction and finance
// (permission contract:read; whoever holds the Finanzas function gets it). Amounts are in the unit the customer pays
// (the pool, in the contract's currency); the model's cost for us never appears. The platform's operator sets the
// contract (server ctl contract-set); there is no route to write it from the app.
func (s *server) getContract(w http.ResponseWriter, r *http.Request) {
	if s.Contracts == nil || !policy.IsContractPlan(s.planLimits(r.Context(), s.org(r)).ID) {
		writeJSON(w, http.StatusOK, contract.View{Active: false})
		return
	}
	v, err := contract.ViewOf(r.Context(), s.Contracts, s.org(r), time.Now())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, v)
}

// guardNotContract refuses a plan change by the owner (card, self-serve) on an organization whose plan is a contract:
// only the platform's operator changes it. It reports whether the request may go on.
func (s *server) guardNotContract(w http.ResponseWriter, r *http.Request) bool {
	if policy.IsContractPlan(s.planLimits(r.Context(), s.org(r)).ID) {
		s.fail(w, errors.Join(domain.ErrForbidden, errors.New("the plan of this organization is a contract: contact your account manager")))
		return false
	}
	return true
}
