package branch

import (
	"context"
	"math"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/offices"
)

// Budget split by branch: the monthly limit of a department is allocated to its children (a share each, in percent);
// a child never gets more than the department above it allows, and the shares of one department add up to at most
// 100 %. A department without a limit of its own counts against the nearest limited department above it, so an
// unlimited middle level cannot be used to go around the cap. What happens when a department spends past its limit is
// NOT decided here: it follows the cap behavior of that department (warn, ask for approval of the excess by default,
// or stop: budget_cap_modes) in the budget guard, which already checks every limit along the path.

// SplitChild is one child in the split.
type SplitChild struct {
	Office   Ref     `json:"office"`
	Pct      float64 `json:"pct"`       // its share (0 = none)
	LimitUSD float64 `json:"limit_usd"` // what its limit is now (0 = none)
	// InSync: its limit is what the share says today (the limit of the parent may have changed, or somebody set the
	// limit by hand).
	InSync bool `json:"in_sync"`
}

// SplitView is the split of the budget of one department.
type SplitView struct {
	Office       Ref          `json:"office"`
	LimitUSD     float64      `json:"limit_usd"`     // the limit of this department (0 = none: nothing to split)
	AboveUSD     float64      `json:"above_usd"`     // the limit it lives under (the strictest above), 0 = none
	AllocatedUSD float64      `json:"allocated_usd"` // what its limited children add up to
	FreeUSD      float64      `json:"free_usd"`
	Pct          float64      `json:"pct"` // shares given (at most 100)
	Children     []SplitChild `json:"children"`
	CanSplit     bool         `json:"can_split"`
}

// Split returns the split of the budget of a department.
func (s *Service) Split(ctx context.Context, a Actor, id string) (SplitView, error) {
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Model(ctx, org)
	if err != nil {
		return SplitView{}, err
	}
	o, err := visibleOffice(m, a.viewer(), id)
	if err != nil || o.General {
		return SplitView{}, notFound("department")
	}
	limits, err := s.loadLimits(ctx, org)
	if err != nil {
		return SplitView{}, err
	}
	shares, err := s.cfg.Store.Shares(ctx, org)
	if err != nil {
		return SplitView{}, err
	}
	t := treeOf(m)
	v := SplitView{Office: Ref{ID: id, Name: o.Name, Path: o.Path}, LimitUSD: limits[id], Children: []SplitChild{}}
	v.AboveUSD, _ = tightest(t.Above(id), limits)
	v.AllocatedUSD = t.Allocated(limits, id)
	if v.LimitUSD > 0 {
		v.FreeUSD = math.Max(0, v.LimitUSD-v.AllocatedUSD)
	}
	pct := map[string]float64{}
	for _, sh := range shares {
		if sh.ParentID == id {
			pct[sh.ChildID] = sh.Pct
			v.Pct += sh.Pct
		}
	}
	for _, c := range m.Children(id) {
		ch := SplitChild{Office: Ref{ID: c, Name: s.nameOf(m, c)}, Pct: pct[c], LimitUSD: limits[c]}
		ch.InSync = ch.Pct == 0 || math.Abs(math.Round(v.LimitUSD*ch.Pct)/100-ch.LimitUSD) < eps
		v.Children = append(v.Children, ch)
	}
	v.CanSplit = a.Open || a.Admin || m.CanManage(a.viewer(), id)
	return v, nil
}

// SplitInput is one share asked for.
type SplitInput struct {
	ChildID string  `json:"child_id"`
	Pct     float64 `json:"pct"`
}

// SetSplit gives each child of the department a share of its monthly limit and writes the limits of the children. The
// children not listed lose their share (their limit stays as it is, and counts). It refuses a split that adds up to more
// than 100 %, a department that is not a child, a department without a limit to split, and any limit that would leave a
// department with more allocated under it than it has. dryRun checks and returns what would be written.
func (s *Service) SetSplit(ctx context.Context, a Actor, id string, in []SplitInput, dryRun bool) (SplitView, error) {
	if err := person(a); err != nil {
		return SplitView{}, err
	}
	org := s.org(ctx)
	ctx = application.WithOrg(ctx, org)
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return SplitView{}, err
	}
	o, err := visibleOffice(m, a.viewer(), id)
	if err != nil || o.General {
		return SplitView{}, notFound("department")
	}
	if !a.Open && !a.Admin && !m.CanManage(a.viewer(), id) {
		return SplitView{}, forbidden("not_your_branch", "only the leader of the department or of one above it, or the direction, splits its budget")
	}
	limits, err := s.loadLimits(ctx, org)
	if err != nil {
		return SplitView{}, err
	}
	if limits[id] <= 0 {
		return SplitView{}, conflict("no_limit_to_split", "the department has no monthly limit to split: set one first")
	}
	kids := set(m.Children(id))
	shares := make([]Share, 0, len(in))
	for _, x := range in {
		if !kids[x.ChildID] {
			return SplitView{}, invalid("not_a_child", "only the departments directly under it receive a share")
		}
		if math.IsNaN(x.Pct) || math.IsInf(x.Pct, 0) {
			return SplitView{}, invalid("share_invalid", "a share is a percentage between 0 and 100")
		}
		shares = append(shares, Share{ParentID: id, ChildID: x.ChildID, Pct: math.Round(x.Pct*10000) / 10000})
	}
	if err := ValidateShares(id, shares); err != nil {
		code := "share_invalid"
		if TotalPct(shares) > 100+1e-6 {
			code = "over_100"
		}
		e := invalid(code, "%s", err.Error())
		e.Details = map[string]any{"total_pct": TotalPct(shares)}
		return SplitView{}, e
	}
	all, err := s.cfg.Store.Shares(ctx, org)
	if err != nil {
		return SplitView{}, err
	}
	t := treeOf(m)
	next := []Share{}
	for _, sh := range all {
		if sh.ParentID != id {
			next = append(next, sh)
		}
	}
	next = append(next, shares...)
	after := t.ApplyShares(limits, next, "")
	if viol := NewViolations(t.Violations(limits), t.Violations(after)); len(viol) > 0 {
		e := conflict("over_allocated", "the split leaves %s with more allocated than its limit", s.nameOf(m, viol[0].Department))
		e.Details = map[string]any{"department": viol[0].Department, "limit_usd": viol[0].Limit, "allocated_usd": viol[0].Allocated}
		return SplitView{}, e
	}
	if !dryRun {
		if err := s.cfg.Store.SetShares(ctx, org, id, shares, a.UserID); err != nil {
			return SplitView{}, err
		}
		changed := s.writeLimits(ctx, org, a, limits, after)
		s.audit(ctx, org, a, "branch.budget_split", id, map[string]any{"limit_usd": limits[id], "shares": shares, "limits_written": changed})
	}
	v, err := s.splitWith(m, t, id, after, next, a)
	return v, err
}

func (s *Service) splitWith(m *offices.Model, t Tree, id string, limits map[string]float64, shares []Share, a Actor) (SplitView, error) {
	o, _ := m.Office(id)
	v := SplitView{Office: Ref{ID: id, Name: o.Name, Path: o.Path}, LimitUSD: limits[id], Children: []SplitChild{}}
	v.AboveUSD, _ = tightest(t.Above(id), limits)
	v.AllocatedUSD = t.Allocated(limits, id)
	if v.LimitUSD > 0 {
		v.FreeUSD = math.Max(0, v.LimitUSD-v.AllocatedUSD)
	}
	pct := map[string]float64{}
	for _, sh := range shares {
		if sh.ParentID == id {
			pct[sh.ChildID] = sh.Pct
			v.Pct += sh.Pct
		}
	}
	for _, c := range m.Children(id) {
		v.Children = append(v.Children, SplitChild{Office: Ref{ID: c, Name: s.nameOf(m, c)}, Pct: pct[c], LimitUSD: limits[c], InSync: true})
	}
	v.CanSplit = a.Open || a.Admin || m.CanManage(a.viewer(), id)
	return v, nil
}

// writeLimits writes the limits that differ between before and after (departments with a share only) and wakes the guard.
func (s *Service) writeLimits(ctx context.Context, org string, a Actor, before, after map[string]float64) int {
	if s.cfg.Limits == nil {
		return 0
	}
	n := 0
	for id, l := range after {
		if math.Abs(before[id]-l) < eps/10 {
			continue
		}
		if err := s.cfg.Limits.SetDepartmentLimit(ctx, org, id, l, a.UserID); err == nil {
			n++
		}
	}
	if n > 0 && s.cfg.OnLimitChange != nil {
		s.cfg.OnLimitChange()
	}
	return n
}

// CheckLimit says whether setting the monthly limit of a department to usd (0 = remove) keeps the allocation of the
// tree: a department never gets more than the nearest limited department above it has left, and a department
// is never left with less than what is allocated under it. Limits derived from a split are recomputed first, so
// raising or lowering a department that splits its budget moves its children with it. It is the guard of the budget
// console (governance PUT /departments/limit).
func (s *Service) CheckLimit(ctx context.Context, org, dept string, usd float64) error {
	ctx = application.WithOrg(ctx, org)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return err
	}
	if _, ok := m.Office(dept); !ok {
		return nil // not an office: nothing in the tree to protect
	}
	limits, err := s.loadLimits(ctx, org)
	if err != nil {
		return err
	}
	shares, err := s.cfg.Store.Shares(ctx, org)
	if err != nil {
		return err
	}
	t := treeOf(m)
	next := map[string]float64{}
	for k, v := range limits {
		next[k] = v
	}
	if usd <= 0 {
		delete(next, dept)
	} else {
		next[dept] = usd
	}
	next = t.ApplyShares(next, shares, dept) // the limit asked for stays: a child set by hand leaves its share
	if viol := NewViolations(t.Violations(limits), t.Violations(next)); len(viol) > 0 {
		e := conflict("over_allocated", "the limit does not fit: %s would have more allocated than its limit", s.nameOf(m, viol[0].Department))
		e.Details = map[string]any{"department": viol[0].Department, "limit_usd": viol[0].Limit, "allocated_usd": viol[0].Allocated}
		return e
	}
	return nil
}

// Rebalance runs after the limit of dept was set: a department that had a share leaves it (its limit is now by hand),
// and the children of a department that splits its budget are rewritten from its new limit.
func (s *Service) Rebalance(ctx context.Context, org, dept, actor string) {
	ctx = application.WithOrg(ctx, org)
	_ = s.cfg.Store.DropShare(ctx, org, dept)
	m, err := s.cfg.Offices.Fresh(ctx, org)
	if err != nil {
		return
	}
	limits, err := s.loadLimits(ctx, org)
	if err != nil {
		return
	}
	shares, err := s.cfg.Store.Shares(ctx, org)
	if err != nil || len(shares) == 0 {
		return
	}
	after := treeOf(m).ApplyShares(limits, shares, "")
	s.writeLimits(ctx, org, Actor{UserID: actor, Admin: true}, limits, after)
}
