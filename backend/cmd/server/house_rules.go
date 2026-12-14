package main

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/doctemplate"
	"aiworkforce/backend/internal/glossary"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/infrastructure/runtime"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/piimode"
)

// wireHouseRules builds "Cómo trabajamos": Postgres (migration 890) when there is a database, memory otherwise. The
// orchestrator hands every agent the company's instructions and those of the office it works for. It also builds the
// personal-data mode of each office (migration 1180): it travels with the house rules of a task or a chat reply and, for
// every other call (plan, review, split...), with the request office of the context.
func wireHouseRules(pg *postgres.Store, officesSvc *offices.Service, orch *application.Orchestrator, rt *runtime.Client, orgID string) (*houserules.Service, *piimode.Service, *doctemplate.Service, *glossary.Service) {
	var st houserules.Store = houserules.NewMemStore()
	var pst piimode.Store = piimode.NewMemStore()
	var tst doctemplate.Store = doctemplate.NewMemStore()
	var gst glossary.Store = glossary.NewMemStore()
	if pg != nil {
		st = pg.HouseRules()
		pst = pg.PIIModes()
		tst = pg.DocTemplates()
		gst = pg.Glossary()
	}
	svc := &houserules.Service{Store: st, Offices: officesSvc}
	pii := &piimode.Service{Store: pst, Offices: officesSvc}
	gloss := &glossary.Service{Store: gst, Offices: officesSvc}
	tpls := &doctemplate.Service{Store: tst, Offices: officesSvc, Terms: gloss}
	orch.SetHouseRules(houseRulesSource{svc: svc, pii: pii, gloss: gloss, tpls: tpls})
	rt.WithPIIMode(func(ctx context.Context) string {
		return pii.ModeFor(ctx, application.OrgFrom(ctx, orgID), application.RequestOfficeFrom(ctx))
	})
	docHook.set(tpls, gloss) // the drive tool (fs.templates, fs.fill_template) and its glossary check
	return svc, pii, tpls, gloss
}

// wireDLPToRuntime makes the department's data-protection rules (internal/dlp) also apply to what goes to the model:
// every runtime call carries the compiled rules of the request's office (its own and the ones it inherits), and a call
// whose rules cannot be read is not made.
func wireDLPToRuntime(rt *runtime.Client, svc *dlp.Service, orgID string) {
	if rt == nil || svc == nil {
		return
	}
	rt.WithDLPRules(func(ctx context.Context) (map[string]any, bool) {
		return svc.RuntimeRulesFor(ctx, application.OrgFrom(ctx, orgID), application.RequestOfficeFrom(ctx))
	})
}

type houseRulesSource struct {
	svc *houserules.Service
	pii *piimode.Service
	// gloss and tpls (optional) add the department's glossary and its model files to what an agent receives.
	gloss *glossary.Service
	tpls  *doctemplate.Service
}

func (h houseRulesSource) ForOffice(ctx context.Context, org, office string) application.HouseRules {
	t := h.svc.Effective(ctx, org, office)
	hr := application.HouseRules{Company: t.Company, Office: t.Office, OfficeName: t.OfficeName, PIIMode: h.pii.ModeFor(ctx, org, office)}
	if h.gloss != nil {
		hr.Glossary = h.gloss.Prompt(ctx, org, office)
	}
	if h.tpls != nil {
		hr.Templates = h.tpls.Describe(ctx, org, office, "")
	}
	return hr
}
