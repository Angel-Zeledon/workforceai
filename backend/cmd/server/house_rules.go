package main

import (
	"context"
	"os"
	"strings"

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
	return application.HouseRules{Company: t.Company, Office: t.Office, OfficeName: t.OfficeName, PIIMode: piiModeFor(office)}
}

// piiModeFor is the personal-data mode of an office. Default: masked (the runtime's default too, so "" is sent).
// PII_ALLOW_OFFICES lists the offices (ids, comma separated) whose task needs the identifiers as they are (payroll:
// RFC, CURP, CLABE); PII_STRICT_OFFICES the ones whose answers must keep the markers. Only the platform operator sets
// them (environment): no screen and no agent can lower the protection by itself. docs/seguridad-datos-y-retencion.md.
func piiModeFor(office string) string {
	if office == "" {
		return ""
	}
	in := func(env string) bool {
		for _, id := range strings.Split(os.Getenv(env), ",") {
			if strings.TrimSpace(id) == office {
				return true
			}
		}
		return false
	}
	switch {
	case in("PII_STRICT_OFFICES"):
		return "strict"
	case in("PII_ALLOW_OFFICES"):
		return "allow"
	}
	return ""
}
