package main

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"strings"
	"sync/atomic"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/contentops"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/grcops"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/qehsops"
	"aiworkforce/backend/internal/sanitize"
	"aiworkforce/backend/internal/treasuryops"
)

// wireBizWork builds the services of Marketing/Comunicación and Dirección/PMO over one record store (migration 1500).
// Who sees a record is decided by bizrec.Guard with the departments model; texts people write are refused when they
// read like instructions for the agents, as in goals and memory notes.
func wireBizWork(deps *api.Deps, pg *postgres.Store, rec *application.Recorder, officesSvc *offices.Service, dr *drive.Service) {
	var st bizrec.Store = bizrec.NewMemStore()
	if pg != nil {
		st = &postgres.BizRecStore{S: pg}
	}
	core := bizrec.Core{Store: st,
		Audit: func(ctx context.Context, org, actor, action, id string, d map[string]any) {
			if rec != nil {
				rec.Audit(application.WithOrg(ctx, org), domain.AuditLog{Actor: actor, Action: action, Entity: "work_record", EntityID: id, Details: d})
			}
		},
		Accept: func(s string) bool {
			score, _ := sanitize.ScoreInjection(s)
			return score < sanitize.InjectionThreshold
		}}
	if officesSvc != nil {
		core.Guard.Offices = officesSvc.Model
	}
	legal := func(ctx context.Context, org string, a bizrec.Actor) bool {
		if officesSvc == nil {
			return a.Admin
		}
		m, err := officesSvc.Model(ctx, org)
		if err != nil || m == nil {
			return false
		}
		for _, o := range m.Offices() {
			n := bizrec.Fold(o.Name)
			if (strings.Contains(n, "legal") || strings.Contains(n, "juridic") || strings.Contains(n, "cumplimiento")) && !o.General && m.IsMember(a.ID, o.ID) {
				return true
			}
		}
		return false
	}
	deps.Content = contentops.New(core, legal)
	aiLabel.setOutbound(func(ctx context.Context, org, lang string) string { return deps.Content.OutboundLabel(ctx, org, lang) })
	aiLabel.set(func(ctx context.Context, org, lang string, agentMade bool) string {
		if lang == "" {
			lang = "es"
		}
		return deps.Content.ExportLabel(ctx, org, lang, agentMade)
	})
	var drv directionops.SourceReader
	if dr != nil {
		drv = driveSources{dr: dr}
	}
	deps.Direction = directionops.New(core, okrSources{drive: drv, store: deps.Store, offices: officesSvc, conns: deps.Conns})
	// the trades: Tesorería, Cumplimiento/Riesgos/Auditoría interna, Calidad y EHS (same record store, same guard)
	deps.Treasury = treasuryops.New(core)
	deps.Compliance = grcops.New(core)
	deps.QualityOps = qehsops.New(core)
	if dr != nil {
		// a photo of an incident or an inspection is a file the person can read, nothing else
		deps.QualityOps.CanAttach = func(ctx context.Context, org string, a bizrec.Actor, path string) bool {
			if a.ID == "" {
				return false
			}
			if lvl := dr.PersonAccess(ctx, a.ID, path); lvl != drive.AccessRead && lvl != drive.AccessEdit {
				return false
			}
			_, err := dr.FileByPath(ctx, path)
			return err == nil
		}
	}
}

// driveSources reads the data behind a key result under the permissions of the person: a cell of a spreadsheet of the
// drive, only where the person may read that path. The other kinds are read by okrSources (wire_okr_sources.go).
type driveSources struct{ dr *drive.Service }

func (d driveSources) Can(ctx context.Context, _ string, a bizrec.Actor, s directionops.Source) bool {
	person := a.ID
	if s.Kind != directionops.SrcDriveCell || person == "" {
		return false
	}
	lvl := d.dr.PersonAccess(ctx, person, s.Ref)
	if lvl != drive.AccessRead && lvl != drive.AccessEdit {
		return false
	}
	_, err := d.dr.FileByPath(ctx, s.Ref)
	return err == nil
}

func (d driveSources) Read(ctx context.Context, org string, a bizrec.Actor, s directionops.Source) (float64, error) {
	if !d.Can(ctx, org, a, s) {
		return 0, directionops.ErrNoAccess
	}
	f, err := d.dr.FileByPath(ctx, s.Ref)
	if err != nil {
		return 0, err
	}
	rc, _, err := d.dr.Open(ctx, f, 0)
	if err != nil {
		return 0, err
	}
	defer rc.Close()
	var buf bytes.Buffer
	if _, err := buf.ReadFrom(io.LimitReader(rc, 20<<20)); err != nil {
		return 0, err
	}
	x, err := excelize.OpenReader(&buf)
	if err != nil {
		return 0, domain.ErrInvalid
	}
	defer x.Close()
	sheet := s.Sheet
	if sheet == "" {
		if l := x.GetSheetList(); len(l) > 0 {
			sheet = l[0]
		}
	}
	raw, err := x.CalcCellValue(sheet, s.Cell)
	if err != nil || strings.TrimSpace(raw) == "" {
		raw, err = x.GetCellValue(sheet, s.Cell)
	}
	if err != nil {
		return 0, domain.ErrInvalid
	}
	v := strings.NewReplacer(",", "", "$", "", "%", "", " ", "").Replace(raw)
	var out float64
	if _, err := fmt.Sscanf(v, "%g", &out); err != nil {
		return 0, domain.ErrInvalid
	}
	return out, nil
}

// aiLabel is how the exports (Word files, presentations) learn the legend «generated with AI» the company configured.
// The artifacts and the drive are built before the marketing service exists, so they read it through this hook, which
// wireBizWork fills in (until then, and without the service, nothing is added).
var aiLabel aiLabelHook

type aiLabelHook struct {
	out atomic.Pointer[func(ctx context.Context, org, lang string) string]
	f atomic.Pointer[func(ctx context.Context, org, lang string, agentMade bool) string]
}

func (h *aiLabelHook) set(f func(ctx context.Context, org, lang string, agentMade bool) string) {
	h.f.Store(&f)
}

func (h *aiLabelHook) Doc(ctx context.Context, org, lang string, agentMade bool) string {
	if f := h.f.Load(); f != nil {
		return (*f)(ctx, org, lang, agentMade)
	}
	return ""
}

func (h *aiLabelHook) setOutbound(f func(ctx context.Context, org, lang string) string) { h.out.Store(&f) }

// Outbound is the legend of a message an agent sends out; empty until the service exists or when the company turned it off.
func (h *aiLabelHook) Outbound(ctx context.Context, org, lang string) string {
	if f := h.out.Load(); f != nil {
		return (*f)(ctx, org, lang)
	}
	return ""
}

// Deck is for a presentation an agent builds, so it is always agent-made.
func (h *aiLabelHook) Deck(ctx context.Context, org string) string { return h.Doc(ctx, org, "", true) }
