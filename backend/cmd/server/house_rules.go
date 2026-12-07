package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
)

// wireHouseRules builds "Cómo trabajamos": Postgres (migration 890) when there is a database, memory otherwise. The
// orchestrator hands every agent the company's instructions and those of the office it works for.
func wireHouseRules(pg *postgres.Store, officesSvc *offices.Service, orch *application.Orchestrator) *houserules.Service {
	var st houserules.Store = houserules.NewMemStore()
	if pg != nil {
		st = pg.HouseRules()
	}
	svc := &houserules.Service{Store: st, Offices: officesSvc}
	orch.SetHouseRules(houseRulesSource{svc})
	return svc
}

type houseRulesSource struct{ svc *houserules.Service }

func (h houseRulesSource) ForOffice(ctx context.Context, org, office string) application.HouseRules {
	t := h.svc.Effective(ctx, org, office)
	return application.HouseRules{Company: t.Company, Office: t.Office, OfficeName: t.OfficeName}
}
