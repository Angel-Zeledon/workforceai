package offices

import (
	"slices"
	"sort"
	"strings"
)

// The department tree seen by the offices (docs/superpowers/specs/2026-12-07-arbol-de-departamentos-y-escala.md §3).
//
// General is the root. Every department has an optional parent; the offices follow the tree of the org chart. «Leader of
// X» (IsLead, CanManage, CanAdminister) covers X and every office under it; a private office stays sealed for its
// CONTENT even to the leader above it (CanSeeWork), exactly like a private department today, and a child of a private
// office is private (the strictest visibility along the path wins).

// MaxTreeDepth is how many levels of departments an organization may have under General.
const MaxTreeDepth = 6

// PathSep joins the names of a path: «Finanzas › Cuentas por pagar».
const PathSep = " › "

// ancestorDepts returns the departments above dept, nearest first. A cycle or a missing parent ends the walk.
func (m *Model) ancestorDepts(dept string) []string {
	var out []string
	seen := map[string]bool{dept: true}
	for p := m.dparent[dept]; p != "" && !seen[p] && len(out) < maxTreeDepth; p = m.dparent[p] {
		if _, ok := m.ddepth[p]; !ok {
			break
		}
		seen[p] = true
		out = append(out, p)
	}
	return out
}

// Ancestors returns the offices above an office, nearest first (General is not listed: it is the root of everything).
func (m *Model) Ancestors(office string) []string {
	var out []string
	for _, a := range m.ancestorDepts(office) {
		if _, ok := m.byID[a]; ok {
			out = append(out, a)
		}
	}
	return out
}

// Parent returns the nearest office above the office ("" for a top-level office and for General).
func (m *Model) Parent(office string) string {
	if a := m.Ancestors(office); len(a) > 0 {
		return a[0]
	}
	return ""
}

// Children returns the offices directly under an office (under General: the top-level ones), sorted by name.
func (m *Model) Children(office string) []string {
	if office == GeneralID {
		office = ""
	}
	return slices.Clone(m.kids[office])
}

// Descendants returns every office under the office (all offices but General for General), in tree order.
func (m *Model) Descendants(office string) []string {
	if office == GeneralID {
		office = ""
	}
	var out []string
	var walk func(id string, hops int)
	walk = func(id string, hops int) {
		if hops > maxTreeDepth {
			return
		}
		for _, c := range m.kids[id] {
			out = append(out, c)
			walk(c, hops+1)
		}
	}
	walk(office, 0)
	return out
}

// IsAncestor reports whether anc is above office in the tree (General is above every other office).
func (m *Model) IsAncestor(anc, office string) bool {
	if office == GeneralID || anc == office {
		return false
	}
	if anc == GeneralID {
		_, ok := m.byID[office]
		return ok
	}
	return slices.Contains(m.Ancestors(office), anc)
}

// IsDirectLead reports whether user is a responsible of THAT office (the admins when it has none, and of General).
// IsLead is wider: it also covers the offices below.
func (m *Model) IsDirectLead(user, office string) bool {
	o, ok := m.byID[office]
	// the leaders an office borrows from above lead it as a branch (IsLead), not as its own members
	return ok && !m.leadsFromAbove[office] && slices.Contains(o.Leads, user)
}

// leadsAbove reports whether user is an explicit leader of an office above the given one. The fallback of an office
// without leaders to the admins does not count here: the admins already pass by being admins.
func (m *Model) leadsAbove(user, office string) bool {
	for _, a := range m.Ancestors(office) {
		if m.lead[a][user] {
			return true
		}
	}
	return false
}

// LeadsAbove returns the leaders of the offices above the office (nearest first, without repeating anybody): the
// people who answer for a branch without being in it.
func (m *Model) LeadsAbove(office string) []string {
	var out []string
	for _, a := range m.Ancestors(office) {
		for _, u := range keys(m.lead[a]) {
			if !slices.Contains(out, u) {
				out = append(out, u)
			}
		}
	}
	return out
}

// IsWorkLead reports whether user leads the office AND may see what happens inside it: the leader of the office itself,
// or the leader of an office above it when this one is open. It is what the content of a department (its requests, its
// outcomes) asks for; IsLead alone is for its structure.
func (m *Model) IsWorkLead(user, office string) bool {
	if m.IsDirectLead(user, office) {
		return true
	}
	o, ok := m.byID[office]
	return ok && o.Visibility != Private && m.leadsAbove(user, office)
}

// OfficesLedBy returns the offices the person leads, the ones under them included, in the order of Offices().
func (m *Model) OfficesLedBy(user string) []string {
	var out []string
	for _, o := range m.offices {
		if !o.General && m.IsLead(user, o.ID) {
			out = append(out, o.ID)
		}
	}
	return out
}

// OwnVisibility is the visibility the office was given itself (Office.Visibility is the effective one, which a private
// office above makes private).
func (m *Model) OwnVisibility(office string) string { return m.ownVis[office] }

// PrivateAbove returns the nearest private office above the office ("" when none).
func (m *Model) PrivateAbove(office string) string {
	for _, a := range m.Ancestors(office) {
		if m.ownVis[a] == Private {
			return a
		}
	}
	return ""
}

// Depth returns the level of a department under General (1 = top level; 0 = unknown).
func (m *Model) Depth(dept string) int { return m.ddepth[dept] }

// buildTree fills the tree of the model: parent of each department, depth, path and children of each office. It must
// run once the offices exist.
func (m *Model) buildTree(depts []Dept) {
	m.dparent, m.ddepth, m.ownVis, m.kids = map[string]string{}, map[string]int{}, map[string]string{}, map[string][]string{}
	m.leadsFromAbove = map[string]bool{}
	names := map[string]string{}
	for _, d := range depts {
		names[d.ID] = d.Name
	}
	for _, d := range depts {
		m.dparent[d.ID] = d.ParentID
		if _, ok := names[d.ParentID]; !ok {
			m.dparent[d.ID] = "" // a parent that does not exist: a top-level department
		}
	}
	for id := range m.dparent {
		m.ddepth[id] = len(m.ancestorDeptsRaw(id)) + 1
	}
	for i := range m.offices {
		o := &m.offices[i]
		m.ownVis[o.ID] = o.Visibility
	}
	for i := range m.offices {
		o := &m.offices[i]
		if o.General {
			continue
		}
		if o.Visibility != Private && m.PrivateAbove(o.ID) != "" {
			o.Visibility = Private
		}
		o.Depth = max(m.ddepth[o.ID], 1)
		o.ParentID = m.Parent(o.ID)
		var parts []string
		anc := m.ancestorDeptsRaw(o.ID)
		for j := len(anc) - 1; j >= 0; j-- {
			parts = append(parts, names[anc[j]])
		}
		o.Path = strings.Join(append(parts, o.Name), PathSep)
		if len(m.lead[o.ID]) == 0 {
			// an office without a leader falls to the nearest leader above it, and only then to the direction
			for _, a := range m.Ancestors(o.ID) {
				if l := keys(m.lead[a]); len(l) > 0 {
					o.Leads = l
					m.leadsFromAbove[o.ID] = true
					break
				}
			}
		}
		m.kids[o.ParentID] = append(m.kids[o.ParentID], o.ID)
	}
	for _, ids := range m.kids {
		sort.SliceStable(ids, func(a, b int) bool {
			return strings.ToLower(m.byID[ids[a]].Name) < strings.ToLower(m.byID[ids[b]].Name)
		})
	}
	if g, ok := m.byID[GeneralID]; ok {
		g.Path = g.Name
	}
}

// ancestorDeptsRaw is ancestorDepts before the depths are known (used to compute them).
func (m *Model) ancestorDeptsRaw(dept string) []string {
	var out []string
	seen := map[string]bool{dept: true}
	for p := m.dparent[dept]; p != "" && !seen[p] && len(out) < maxTreeDepth; p = m.dparent[p] {
		seen[p] = true
		out = append(out, p)
	}
	return out
}
