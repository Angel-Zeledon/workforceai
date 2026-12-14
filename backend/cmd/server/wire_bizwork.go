package main

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"strings"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/contentops"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/sanitize"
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
	var src directionops.SourceReader
	if dr != nil {
		src = driveSources{dr: dr}
	}
	deps.Direction = directionops.New(core, src)
}

// driveSources reads the data behind a key result under the permissions of the person: a cell of a spreadsheet of the
// drive, only where the person may read that path. The other kinds (outcomes, usage, connections) are not wired yet:
// Can answers false, so a key result cannot be attached to them and nothing is read.
type driveSources struct{ dr *drive.Service }

func (d driveSources) Can(ctx context.Context, _, person string, s directionops.Source) bool {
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

func (d driveSources) Read(ctx context.Context, org, person string, s directionops.Source) (float64, error) {
	if !d.Can(ctx, org, person, s) {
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
