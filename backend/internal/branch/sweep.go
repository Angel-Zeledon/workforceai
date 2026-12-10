package branch

import (
	"context"
	"sort"

	"aiworkforce/backend/internal/application"
)

// SweepReport is what one pass of the janitor did.
type SweepReport struct {
	Purged  int // closed branches permanently closed
	Held    int // branches past their period that stay because a legal hold covers them
	Errors  int
	Batches []string
}

// SweepAll sweeps each organization in turn (each one under its own context, so what is read and written never crosses
// organizations) and adds the reports up. A failing organization does not stop the others.
func (s *Service) SweepAll(ctx context.Context, orgs []string) SweepReport {
	var total SweepReport
	seen := map[string]bool{}
	for _, org := range application.WithDefaultOrg(orgs, s.cfg.OrgID) {
		if org == "" || seen[org] {
			continue
		}
		seen[org] = true
		if ctx.Err() != nil {
			break
		}
		r := s.Sweep(application.WithOrg(ctx, org))
		total.Purged += r.Purged
		total.Held += r.Held
		total.Errors += r.Errors
		total.Batches = append(total.Batches, r.Batches...)
	}
	return total
}

// Sweep permanently closes the closed branches whose recovery period has ended. "Permanently" means they can no longer be
// restored or listed: nothing is physically deleted (their rows and everything keyed to their ids stay), and a branch
// covered by a legal hold (the branch itself, anything above it or under it) is left as it is, closed and past its
// period, until the hold ends. Each branch closed for good is audited. It is safe to run any number of times.
func (s *Service) Sweep(ctx context.Context) SweepReport {
	var rep SweepReport
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	if s.cfg.Holds == nil { // without the legal holds there is no way to know what must be kept: nothing is closed for good
		rep.Errors++
		return rep
	}
	rows, err := s.cfg.Chart.Archived(ctx)
	if err != nil {
		rep.Errors++
		return rep
	}
	now := s.now()
	type group struct {
		ids     []string
		parent  string // the department above the root of the batch
		expired bool
	}
	groups := map[string]*group{}
	byID := map[string]string{} // closed department -> its parent
	for _, r := range rows {
		byID[r.ID] = r.ParentID
	}
	for _, r := range rows {
		g := groups[r.Batch]
		if g == nil {
			g = &group{expired: true}
			groups[r.Batch] = g
		}
		g.ids = append(g.ids, r.ID)
		if !now.After(r.RecoverUntil) {
			g.expired = false
		}
		if r.Root {
			g.parent = r.ParentID
		}
	}
	batches := make([]string, 0, len(groups))
	for b := range groups {
		batches = append(batches, b)
	}
	sort.Strings(batches)
	for _, b := range batches {
		g := groups[b]
		if !g.expired {
			continue
		}
		if s.sweepHeld(ctx, org, g.ids, g.parent, byID) {
			rep.Held++
			continue
		}
		ids, err := s.cfg.Chart.PurgeBatch(ctx, b)
		if err != nil {
			rep.Errors++
			continue
		}
		if len(ids) == 0 {
			continue
		}
		for _, id := range ids {
			_ = s.cfg.Store.DropShares(ctx, org, id)
			_ = s.cfg.Store.SetCeiling(ctx, org, id, "", "system")
		}
		rep.Purged++
		rep.Batches = append(rep.Batches, b)
		s.audit(ctx, org, Actor{UserID: "system"}, "branch.purged", ids[0], map[string]any{"batch": b, "departments": ids, "retention": "recovery period ended"})
	}
	return rep
}

// sweepHeld: a legal hold covers the batch or a department above it (open or closed). When the holds cannot be read it
// counts as held (fails closed).
func (s *Service) sweepHeld(ctx context.Context, org string, ids []string, parent string, closedParent map[string]string) bool {
	all := append([]string{}, ids...)
	for p, hops := parent, 0; p != "" && hops < maxHops; hops++ {
		all = append(all, p)
		next, closed := closedParent[p]
		if !closed {
			// a live department: its own ancestors come from the model
			if m, err := s.cfg.Offices.Model(ctx, org); err == nil {
				all = append(all, treeOf(m).Chain(p)...)
			}
			break
		}
		p = next
	}
	return s.cfg.Holds.Covers(ctx, org, all...)
}
