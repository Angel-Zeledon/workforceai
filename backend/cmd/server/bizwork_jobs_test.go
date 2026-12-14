package main

import (
	"context"
	"io"
	"log/slog"
	"strings"
	"testing"
	"time"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/bizrec"
	"aiworkforce/backend/internal/bizrec/biztest"
	"aiworkforce/backend/internal/contentops"
	"aiworkforce/backend/internal/directionops"
	"aiworkforce/backend/internal/legalhold"
)

type holdStore struct{ holds []legalhold.Hold }

func (h *holdStore) Insert(_ context.Context, _ string, x legalhold.Hold) error {
	h.holds = append(h.holds, x)
	return nil
}
func (h *holdStore) List(_ context.Context, _ string, _ bool) ([]legalhold.Hold, error) {
	return h.holds, nil
}
func (h *holdStore) Close(context.Context, string, string, string, string, time.Time) error {
	return nil
}

// The board-pack purge respects a legal hold on the secretary, and the AI legend of the exports follows the policy.
func TestBizJobsPurgeRespectsLegalHold(t *testing.T) {
	now := time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC)
	core := biztest.Core(t, &now)
	dir := directionops.New(core, nil)
	ctx := context.Background()
	secretary := bizrec.Actor{ID: biztest.Dir.ID}
	p, err := dir.CreatePack(ctx, biztest.Org, secretary, directionops.PackInput{Title: "Consejo", Members: []string{biztest.Owner.ID}, Sections: []directionops.Section{{Title: "Resultados", Body: "Ventas +12 %"}}}, 30)
	if err != nil {
		t.Fatal(err)
	}
	hs := &holdStore{}
	j := &bizJobs{log: slog.New(slog.NewTextHandler(io.Discard, nil)), dir: dir, holds: &legalhold.Service{Store: hs}}
	now = now.Add(40 * 24 * time.Hour) // past the 30 days of an unreleased draft

	hs.holds = []legalhold.Hold{{ID: "h1", Scope: legalhold.ScopePerson, Target: p.Secretary}}
	if n := j.purge(ctx, biztest.Org); n != 0 {
		t.Fatalf("a draft of a person under legal hold was erased (%d)", n)
	}
	if got, err := dir.GetPack(ctx, biztest.Org, secretary, p.ID); err != nil || len(got.Sections) == 0 {
		t.Fatalf("the draft lost its content under a hold: %+v %v", got, err)
	}
	hs.holds = nil
	if n := j.purge(ctx, biztest.Org); n != 1 {
		t.Fatalf("expired draft not erased (%d)", n)
	}
	if got, _ := dir.GetPack(ctx, biztest.Org, secretary, p.ID); len(got.Sections) != 0 || got.Status != directionops.PackExpired {
		t.Fatalf("after the purge: %+v", got)
	}
}

func TestExportLabelFollowsThePolicy(t *testing.T) {
	now := time.Date(2026, 12, 14, 9, 0, 0, 0, time.UTC)
	core := biztest.Core(t, &now)
	c := contentops.New(core, nil)
	ctx := context.Background()
	if got := c.ExportLabel(ctx, biztest.Org, "es", true); got == "" {
		t.Fatal("the default policy labels what an agent made")
	}
	if got := c.ExportLabel(ctx, biztest.Org, "es", false); got != "" {
		t.Fatalf("a document made by a person is labeled by default: %q", got)
	}
	admin := bizrec.Actor{ID: biztest.Owner.ID, Admin: true}
	pol := contentops.DefaultLabelPolicy()
	pol.Mode = "never"
	if _, err := c.SetLabelPolicy(ctx, biztest.Org, admin, pol); err != nil {
		t.Fatal(err)
	}
	if got := c.ExportLabel(ctx, biztest.Org, "es", true); got != "" {
		t.Fatalf("policy never still labels: %q", got)
	}
	pol.Mode = "always"
	if _, err := c.SetLabelPolicy(ctx, biztest.Org, admin, pol); err != nil {
		t.Fatal(err)
	}
	if got := c.ExportLabel(ctx, biztest.Org, "en", false); !strings.Contains(got, "artificial intelligence") {
		t.Fatalf("policy always, english: %q", got)
	}
}

// The data behind a key result is read with the permissions of the person: without departments nobody reads the results of
// the agents, and a database connection is for the administrators only.
func TestOKRSourcesNeedPermission(t *testing.T) {
	s := okrSources{}
	person := bizrec.Actor{ID: "u-1"}
	admin := bizrec.Actor{ID: "u-2", Admin: true}
	for _, src := range []directionops.Source{
		{Kind: directionops.SrcOutcome, Ref: "on_time_pct"}, {Kind: directionops.SrcUsage, Ref: "tasks_done"},
		{Kind: directionops.SrcConnector, Ref: "c1", Query: "select 1"}, {Kind: directionops.SrcDriveCell, Ref: "/a.xlsx", Cell: "A1"},
	} {
		if s.Can(context.Background(), "org", person, src) || s.Can(context.Background(), "org", admin, src) {
			t.Fatalf("%s readable with nothing wired", src.Kind)
		}
		if _, err := s.Read(context.Background(), "org", admin, src); err != directionops.ErrNoAccess {
			t.Fatalf("%s read = %v", src.Kind, err)
		}
	}
	_ = auth.RoleMember
}
