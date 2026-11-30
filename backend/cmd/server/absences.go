package main

import (
	"aiworkforce/backend/internal/absences"
	"aiworkforce/backend/internal/infrastructure/postgres"
)

// wireAbsences builds the substitute approver ("suplente"): Postgres (migration 837) when there is a database, memory
// otherwise. wireApprovers gives it the eligibility rule and installs its active windows on the approver policy.
func wireAbsences(pg *postgres.Store) *absences.Service {
	if pg != nil {
		return &absences.Service{Store: pg}
	}
	return &absences.Service{Store: absences.NewMemStore()}
}
