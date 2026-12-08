package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/trust"
)

// bindResponsible tells the trust ladder and the permissions who answers for each agent (the offices are built after
// both): the person who can never accept the promotion of that agent nor an exception that raises its autonomy.
func bindResponsible(svc *offices.Service, trustSvc *trust.Service, perms *application.PermissionsService) {
	if svc == nil {
		return
	}
	responsible := func(ctx context.Context, org, agentID string) string {
		m, err := svc.Model(ctx, org)
		if err != nil || m == nil {
			return ""
		}
		return m.ResponsibleOf(agentID).UserID
	}
	if trustSvc != nil {
		trustSvc.SetResponsible(responsible)
	}
	if perms != nil {
		perms.Responsible = responsible
	}
}
