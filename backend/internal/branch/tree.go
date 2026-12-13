// Package branch is the second half of the department tree (Ola B): what a reorganization of a BRANCH changes and how to
// do it safely. It holds
//   - the preview of moving a branch (what changes for people, agents, inherited rules, limits, budgets and approvals in
//     flight) and the move that needs the confirmation of that preview,
//   - the soft delete (closing) and the restore of a branch, with the legal hold respected,
//   - the autonomy ceilings a department sets for its whole branch (the strictest along the path wins),
//   - the split of the budget of a department among its children (a child never gets more than its parent allows).
//
// The tree itself (parent, depth, leaders of a branch) is the offices model (internal/offices); the atomic writes of the
// tree are the orgchart's (internal/orgchart TreeStore). This package only decides and explains.
package branch

import (
	"math"
	"sort"

	"aiworkforce/backend/internal/roles"
)

// maxHops bounds every walk up the tree: a loop in the data ends the walk instead of hanging.
const maxHops = 64

// Tree is the department tree as a map child -> parent ("" = top level). Departments only (General is the root and is
// not in it).
type Tree map[string]string

// Chain returns the department and the ones above it, nearest first.
func (t Tree) Chain(id string) []string {
	out := []string{}
	seen := map[string]bool{}
	for cur, n := id, 0; cur != "" && !seen[cur] && n < maxHops; n++ {
		if _, ok := t[cur]; !ok {
			break
		}
		seen[cur] = true
		out = append(out, cur)
		cur = t[cur]
	}
	return out
}

// Above returns the departments above id, nearest first.
func (t Tree) Above(id string) []string {
	c := t.Chain(id)
	if len(c) == 0 {
		return nil
	}
	return c[1:]
}

// Branch returns id and every department under it (id first, the rest sorted by id).
func (t Tree) Branch(id string) []string {
	kids := map[string][]string{}
	for c, p := range t {
		kids[p] = append(kids[p], c)
	}
	out := []string{}
	if _, ok := t[id]; !ok {
		return out
	}
	out = append(out, id)
	rest := []string{}
	stack := []string{id}
	seen := map[string]bool{id: true}
	for len(stack) > 0 {
		n := stack[len(stack)-1]
		stack = stack[:len(stack)-1]
		for _, k := range kids[n] {
			if !seen[k] {
				seen[k] = true
				rest = append(rest, k)
				stack = append(stack, k)
			}
		}
	}
	sort.Strings(rest)
	return append(out, rest...)
}

// With returns a copy of the tree where id hangs from parent.
func (t Tree) With(id, parent string) Tree {
	out := make(Tree, len(t))
	for k, v := range t {
		out[k] = v
	}
	out[id] = parent
	return out
}

// Height is how many levels the branch of id has (a department without children is 1).
func (t Tree) Height(id string) int {
	kids := map[string][]string{}
	for c, p := range t {
		kids[p] = append(kids[p], c)
	}
	var walk func(n string, hops int) int
	walk = func(n string, hops int) int {
		best := 0
		if hops > maxHops {
			return 0
		}
		for _, k := range kids[n] {
			best = max(best, walk(k, hops+1))
		}
		return best + 1
	}
	return walk(id, 0)
}

// ---- autonomy ceilings ----

// Strictest is the lower of two autonomy ceilings ("" = none never wins over a real one).
func Strictest(a, b string) string {
	switch {
	case a == "":
		return b
	case b == "":
		return a
	}
	if roles.AutonomyRank(b) < roles.AutonomyRank(a) {
		return b
	}
	return a
}

// EffectiveCeiling is the strictest ceiling along the path of id (its own and every department above it); "" = none.
func (t Tree) EffectiveCeiling(ceilings map[string]string, id string) string {
	c := ""
	for _, n := range t.Chain(id) {
		c = Strictest(c, ceilings[n])
	}
	return c
}

// CeilingAbove is the strictest ceiling set by the departments above id (not its own).
func (t Tree) CeilingAbove(ceilings map[string]string, id string) string {
	c := ""
	for _, n := range t.Above(id) {
		c = Strictest(c, ceilings[n])
	}
	return c
}

// ---- budgets ----

const eps = 0.005

// Violation is a department whose limit is smaller than what is allocated under it.
type Violation struct {
	Department string
	Limit      float64
	Allocated  float64
}

// nearestLimited is the department above id (not id) that has a limit; "" = none.
func (t Tree) nearestLimited(limits map[string]float64, id string) string {
	for _, n := range t.Above(id) {
		if limits[n] > 0 {
			return n
		}
	}
	return ""
}

// Allocated is what the limited departments directly under a limited department A add up to: those whose nearest
// limited department above is A. A department without a limit counts against the one above it, so an unlimited middle
// level does not hide anything.
func (t Tree) Allocated(limits map[string]float64, a string) float64 {
	var sum float64
	for id, l := range limits {
		if l > 0 && id != a {
			if _, ok := t[id]; ok && t.nearestLimited(limits, id) == a {
				sum += l
			}
		}
	}
	return sum
}

// Violations lists every limited department whose children's limits add up to more than its own.
func (t Tree) Violations(limits map[string]float64) []Violation {
	var out []Violation
	for a, l := range limits {
		if _, ok := t[a]; !ok || l <= 0 {
			continue
		}
		if al := t.Allocated(limits, a); al > l+eps {
			out = append(out, Violation{Department: a, Limit: l, Allocated: al})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Department < out[j].Department })
	return out
}

// NewViolations are the violations of after that were not in before.
func NewViolations(before, after []Violation) []Violation {
	had := map[string]bool{}
	for _, v := range before {
		had[v.Department] = true
	}
	var out []Violation
	for _, v := range after {
		if !had[v.Department] {
			out = append(out, v)
		}
	}
	return out
}

// Share is the part (percent) of the limit of a department that one of its children receives.
type Share struct {
	ParentID string  `json:"parent_id"`
	ChildID  string  `json:"child_id"`
	Pct      float64 `json:"pct"`
}

// ApplyShares returns the limits after every share is applied top-down: a child with a share gets
// parent_limit * pct / 100 (cents), and its own children are computed from that. Departments without a share keep
// what they have, and so does the pinned one (the department whose limit somebody just set by hand).
func (t Tree) ApplyShares(limits map[string]float64, shares []Share, pinned string) map[string]float64 {
	out := make(map[string]float64, len(limits))
	for k, v := range limits {
		out[k] = v
	}
	byParent := map[string][]Share{}
	for _, s := range shares {
		if _, ok := t[s.ChildID]; ok && t[s.ChildID] == s.ParentID && s.ChildID != pinned {
			byParent[s.ParentID] = append(byParent[s.ParentID], s)
		}
	}
	parents := make([]string, 0, len(byParent))
	for p := range byParent {
		parents = append(parents, p)
	}
	// parents nearer the top first: their limit is final before their children are computed
	sort.Slice(parents, func(i, j int) bool {
		di, dj := len(t.Chain(parents[i])), len(t.Chain(parents[j]))
		if di != dj {
			return di < dj
		}
		return parents[i] < parents[j]
	})
	for _, p := range parents {
		if out[p] <= 0 {
			continue
		}
		for _, s := range byParent[p] {
			out[s.ChildID] = math.Round(out[p]*s.Pct) / 100
		}
	}
	return out
}

// TotalPct adds up the percentages of the shares of one parent.
func TotalPct(shares []Share) float64 {
	var s float64
	for _, x := range shares {
		s += x.Pct
	}
	return s
}
