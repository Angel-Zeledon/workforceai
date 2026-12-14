package main

import (
	"context"
	"sync"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/docassets"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
)

// The clause playbook and the PowerPoint template of each department (internal/docassets). One service per process:
// the drive (templates for write_document), the playbook tool and the API all use it; the department tree is plugged
// in once the offices exist (wireDocAssetsOffices).
var (
	docAssetsOnce sync.Once
	docAssetsSvc  *docassets.Service
)

func docAssets(pg *postgres.Store) *docassets.Service {
	docAssetsOnce.Do(func() {
		if pg != nil {
			docAssetsSvc = docassets.New(&postgres.DocAssetsStore{S: pg})
		} else {
			docAssetsSvc = docassets.New(docassets.NewMemStore())
		}
	})
	return docAssetsSvc
}

// wireDocAssetsOffices plugs the department tree: inheritance goes up the branch and an agent's department is the one
// it works for (never another).
func wireDocAssetsOffices(svc *docassets.Service, off *offices.Service) {
	if svc == nil || off == nil {
		return
	}
	ao := agentOffices{svc: off}
	svc.SetOffices(func(ctx context.Context, org, dept string) []string {
		m, err := off.Model(ctx, org)
		if err != nil || m == nil {
			return nil
		}
		return m.Ancestors(dept)
	}, ao.AgentOffice)
}

// agentNameFor is the name that signs the tracked changes of an agent.
func agentNameFor(store application.Store) func(ctx context.Context, org, agentID string) string {
	return func(ctx context.Context, org, agentID string) string {
		a, err := store.GetAgent(application.WithOrg(ctx, org), org, agentID)
		if err != nil {
			return ""
		}
		return a.Name
	}
}
