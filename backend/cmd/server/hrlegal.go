package main

import (
	"context"
	"io"
	"log/slog"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/directory"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/houserules"
	"aiworkforce/backend/internal/hrlegal"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/push"
	"aiworkforce/backend/internal/vault"
)

// wireHRLegal builds the work of RR. HH. and Legal (internal/hrlegal, migration 1490) and connects it to what already
// exists: the ficha of the agents (transparency pack, records of processing and the rollout gate through the rehearsal
// hold), the directory leaver flow (offboarding checklist), the chat (sensitive narrative goes to the company's own
// channel, nothing stored), the drive (contracts to read, signed copies to archive), the legal holds (a case holds the
// person) and push (reminders). The hourly scan sends the contract reminders.
func wireHRLegal(ctx context.Context, log *slog.Logger, pg *postgres.Store, store application.Store, rec *application.Recorder, deps *api.Deps,
	orch *application.Orchestrator, officesSvc *offices.Service, intakeSvc *intake.Service, rehearsal *application.RehearsalService,
	rules *houserules.Service, pushSvc *push.Service, v *vault.Vault, dr *drive.Service) {
	var st hrlegal.Store = hrlegal.NewMem()
	if pg != nil {
		st = &hrlegal.PG{DB: pg}
	}
	svc := &hrlegal.Service{Store: st, Send: &hrlegal.HTTPSender{},
		Audit: func(c context.Context, org, actor, action, entity, id string, d map[string]any) {
			rec.Audit(application.WithOrg(c, org), domain.AuditLog{Actor: actor, Action: action, Entity: entity, EntityID: id, Details: d})
		}}
	if v != nil {
		svc.Seal = v
	}
	if pushSvc != nil {
		svc.Notify = func(c context.Context, org string, n hrlegal.Notice) {
			title := n.Title
			if n.Body != "" {
				title += ": " + n.Body
			}
			pushSvc.NotifyUsers(c, org, push.Message{Type: "hrlegal.notice", Title: title, URL: n.URL}, n.To)
		}
	}
	if deps.Governance != nil && deps.Governance.Holds != nil {
		holds := deps.Governance.Holds
		svc.Hold = func(c context.Context, org, by, person, reason string) error {
			_, err := holds.Open(c, org, by, legalhold.OpenInput{Scope: legalhold.ScopePerson, Target: person, Reason: reason})
			return err
		}
	}
	if dr != nil {
		svc.Docs = hrDocs{dr}
	}
	svc.Facts = &hrFacts{store: store, off: officesSvc, intake: intakeSvc, rules: rules}
	deps.HRLegal = svc
	deps.HRRoster = func(c context.Context, org string, depts []string) []string {
		m, err := officesSvc.Model(c, org)
		if err != nil {
			return nil
		}
		seen := map[string]bool{}
		out := []string{}
		add := func(d string) {
			if o, ok := m.Office(d); ok {
				for _, u := range o.Members {
					if !seen[u] {
						seen[u] = true
						out = append(out, u)
					}
				}
			}
		}
		for _, d := range depts {
			add(d)
			for _, c := range m.Descendants(d) {
				add(c)
			}
		}
		return out
	}

	// an agent that affects employment stays in test until its pack was delivered (when the company asks for it)
	if rehearsal != nil && intakeSvc != nil {
		rehearsal.SetHold(func(c context.Context, org, agentID string) (bool, error) {
			if held, err := intakeSvc.Held(c, org, agentID); held || err != nil {
				return held, err
			}
			return svc.PackBlocks(c, org, agentID), nil
		})
	}
	if orch != nil {
		orch.SetSensitiveGuard(sensitiveGuard{svc: svc, deps: deps})
	}
	if deps.Directory != nil {
		deps.Directory.OnLeave = func(c context.Context, org, actor, user string, res directory.LeaveResult) {
			dept := ""
			if len(res.Offices) > 0 {
				dept = res.Offices[0]
			}
			if _, err := svc.OpenLeaver(c, org, actor, user, dept, res.HandedTo, res.SharesDropped); err != nil {
				log.Warn("hrlegal: the offboarding checklist could not be opened", "err", err)
			}
		}
	}
	if lister := orgLister(store); lister != nil {
		go func() {
			t := time.NewTicker(time.Hour)
			defer t.Stop()
			for {
				if ids, err := lister.ListOrgIDs(ctx); err == nil {
					for _, org := range ids {
						if n, err := svc.Scan(ctx, org); err != nil {
							log.Warn("hrlegal: contract reminders failed", "org", org, "err", err)
						} else if n > 0 {
							log.Info("hrlegal: contract reminders sent", "org", org, "n", n)
						}
					}
				}
				select {
				case <-ctx.Done():
					return
				case <-t.C:
				}
			}
		}()
	}
}

// sensitiveGuard routes a sensitive narrative to the company's own channel (application.SensitiveGuard).
type sensitiveGuard struct {
	svc  *hrlegal.Service
	deps *api.Deps
}

func (g sensitiveGuard) Route(ctx context.Context, org, office, person, locale, text string) (string, bool) {
	country := ""
	if g.deps.ChatRead != nil && person != "" {
		if e, err := g.deps.ChatRead.For(ctx, org, person); err == nil {
			country = e.Country
		}
	}
	r, hit := g.svc.RouteSensitive(ctx, org, office, country, locale, text)
	return r.Text, hit
}

// hrDocs is the access of hrlegal to the drive: to read the document to send and to archive the signed copy.
type hrDocs struct{ d *drive.Service }

func (h hrDocs) Read(ctx context.Context, _, path string) ([]byte, string, error) {
	f, err := h.d.FileByPath(ctx, path)
	if err != nil {
		return nil, "", err
	}
	rc, _, err := h.d.Open(ctx, f, 0)
	if err != nil {
		return nil, "", err
	}
	defer rc.Close()
	b, err := io.ReadAll(io.LimitReader(rc, 40<<20))
	return b, f.Name, err
}

func (h hrDocs) Text(ctx context.Context, _, path string) (string, error) {
	f, err := h.d.FileByPath(ctx, path)
	if err != nil {
		return "", err
	}
	t, err := h.d.ReadText(ctx, f, 0, 0, drive.MaxReadChars)
	return t.Text, err
}

func (h hrDocs) Save(ctx context.Context, _, folder, name string, data []byte, by string) (string, error) {
	p := strings.TrimRight(folder, "/") + "/" + name
	res, err := h.d.Write(ctx, drive.System(), drive.WriteInput{Path: p, Data: data, Message: "firma electrónica archivada", Source: "hrlegal"})
	if err != nil {
		return "", err
	}
	return res.File.Path, nil
}

// hrFacts reads what the platform knows about an agent: its ficha, department and the house rules that apply.
type hrFacts struct {
	store  application.Store
	off    *offices.Service
	intake *intake.Service
	rules  *houserules.Service
}

func (h *hrFacts) AllFacts(ctx context.Context, org string) ([]hrlegal.AgentFacts, error) {
	agents, err := h.store.ListAgents(ctx, org)
	if err != nil {
		return nil, err
	}
	var m *offices.Model
	if h.off != nil {
		m, _ = h.off.Model(ctx, org)
	}
	out := make([]hrlegal.AgentFacts, 0, len(agents))
	for _, a := range agents {
		out = append(out, h.build(ctx, org, a, m))
	}
	return out, nil
}

func (h *hrFacts) Facts(ctx context.Context, org, id string) (hrlegal.AgentFacts, bool, error) {
	all, err := h.AllFacts(ctx, org)
	if err != nil {
		return hrlegal.AgentFacts{}, false, err
	}
	for _, f := range all {
		if f.ID == id {
			return f, true, nil
		}
	}
	return hrlegal.AgentFacts{}, false, nil
}

func (h *hrFacts) build(ctx context.Context, org string, a domain.Agent, m *offices.Model) hrlegal.AgentFacts {
	f := hrlegal.AgentFacts{ID: a.ID, Name: a.Name, Role: a.Role, Description: a.Description, Autonomy: a.Autonomy,
		Providers: []string{"Proveedor del modelo de lenguaje que la empresa configuró"}, Data: []string{}, Actions: []string{}, Systems: []string{}}
	if m != nil {
		f.Dept = m.Agent(a.ID).OfficeID
		if o, ok := m.Office(f.Dept); ok {
			f.DeptName = o.Name
		}
	}
	if h.intake != nil {
		if v, err := h.intake.Get(ctx, org, a.ID); err == nil {
			f.Purpose, f.Data, f.Actions = v.Purpose, v.Data, v.Actions
			for _, s := range v.Systems {
				f.Systems = append(f.Systems, s.Label+" ("+s.Provider+")")
			}
			f.DecidesAboutPeople = slices.Contains(v.Data, intake.DataPeopleDecisions)
		}
	}
	if h.rules != nil {
		t := h.rules.Effective(ctx, org, f.Dept)
		for _, txt := range []string{t.Company, t.Office} {
			for _, line := range strings.Split(txt, "\n") {
				line = strings.TrimSpace(strings.TrimLeft(strings.TrimSpace(line), "-*•#0123456789. "))
				if line != "" && len(f.Rules) < 24 {
					if r := []rune(line); len(r) > 240 {
						line = string(r[:240])
					}
					f.Rules = append(f.Rules, line)
				}
			}
		}
	}
	return f
}
