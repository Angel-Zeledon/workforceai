package main

import (
	"context"
	"log/slog"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/docretention"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
)

// wireDocRetention builds the retention of documents by type (internal/docretention): the compliance function sets periods per
// type and department, the janitor (off until compliance turns it on) moves what is over to the trash, and the legal hold
// vetoes every deletion. The departments come from the offices (the policies go down their tree).
func wireDocRetention(ctx context.Context, log *slog.Logger, pg *postgres.Store, rec *application.Recorder, officesSvc *offices.Service,
	holds *legalhold.Service, lister application.OrgLister, deps *api.Deps) {
	st := &docretention.PgStore{DB: pg}
	svc := &docretention.Service{Store: st, Files: st, Holds: holds, Logger: log, Protected: map[string]bool{domain.DemoOrgID: true},
		Audit: func(c context.Context, org, actor, action, id string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: "document_retention", EntityID: id, Details: d})
		}}
	if officesSvc != nil {
		svc.Tree = officeTree{svc: officesSvc}
	}
	if lister != nil {
		svc.OrgIDs = lister.ListOrgIDs
		svc.Start(ctx, 0)
	}
	deps.DocRetention = svc
}

// officeTree gives the janitor the branch of a department.
type officeTree struct{ svc *offices.Service }

func (t officeTree) Chain(ctx context.Context, org, office string) ([]string, error) {
	if office == "" || office == offices.GeneralID {
		return nil, nil
	}
	m, err := t.svc.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	anc := m.Ancestors(office) // nearest first
	out := make([]string, 0, len(anc)+1)
	for i := len(anc) - 1; i >= 0; i-- {
		out = append(out, anc[i])
	}
	return append(out, office), nil
}

func (t officeTree) Exists(ctx context.Context, org, office string) bool {
	if office == offices.GeneralID {
		return true
	}
	m, err := t.svc.Model(ctx, org)
	if err != nil {
		return false
	}
	_, ok := m.Office(office)
	return ok
}
