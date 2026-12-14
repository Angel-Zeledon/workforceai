package scim

import (
	"context"
	"errors"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/auth"
	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

// Groups beyond the three role groups (docs/architecture/identity.md). The identity provider pushes any group it likes;
// what a group MEANS is decided here, by an administrator:
//
//   - unmapped (the default): the group and its members are stored and nothing is granted. It sits in the review queue.
//   - mapped to a department: its members are members of that office (an office of THIS organization; General cannot
//     be a target because everybody is in it already).
//   - mapped to a direction function: its members hold that function. Only the owner maps or unmaps a function (an
//     administrator who could map a group to "compliance" would be handing themselves a function), and a function
//     works for administrators (internal/auth/functions.go), so a member who is not one is held back until they are.
//   - marked "no access": reviewed, grants nothing, leaves the queue.
//
// A membership row remembers whether the group is what CREATED the access (Added). Taking a person out of a group takes
// back exactly that and only that: an office they were already in, or a function the owner gave them by hand, stays.
// When two groups map to the same target the access stays until the last of them lets go.

// TargetKind says what a custom group is mapped to.
type TargetKind string

const (
	TargetUnmapped TargetKind = ""         // waiting in the review queue
	TargetIgnored  TargetKind = "none"     // reviewed: no access
	TargetOffice   TargetKind = "office"   // members of a department
	TargetFunction TargetKind = "function" // holders of a direction function
)

// CustomGroup is a group the identity provider pushed (not one of the role groups).
type CustomGroup struct {
	OrgID       string
	ID          string
	ExternalID  string
	DisplayName string
	Kind        TargetKind
	Target      string // office id or function name
	MappedBy    string
	MappedAt    time.Time
	CreatedAt   time.Time
	UpdatedAt   time.Time
}

// Mapped reports whether the group grants anything.
func (g CustomGroup) Mapped() bool { return g.Kind == TargetOffice || g.Kind == TargetFunction }

// GroupMember is one person in one group.
type GroupMember struct {
	OrgID     string
	GroupID   string
	UserID    string
	Applied   bool // the access of the group's target is in force for this person
	Added     bool // ...and this group is what created it
	CreatedAt time.Time
}

// GroupStore is the persistence port of the custom groups (the stores of this package implement it).
type GroupStore interface {
	ListGroups(ctx context.Context, org string) ([]CustomGroup, error)
	GetGroup(ctx context.Context, org, id string) (CustomGroup, error) // ErrNotFound
	FindGroupByName(ctx context.Context, org, name string) (CustomGroup, error)
	PutGroup(ctx context.Context, g CustomGroup) error
	DeleteGroup(ctx context.Context, org, id string) error // and its members
	ListGroupMembers(ctx context.Context, org, groupID string) ([]GroupMember, error)
	MembershipsOf(ctx context.Context, org, userID string) ([]GroupMember, error)
	PutGroupMember(ctx context.Context, m GroupMember) error
	DeleteGroupMember(ctx context.Context, org, groupID, userID string) error
}

// Access is what the groups grant (cmd/server adapts the offices and the memberships to it). Every call names the
// organization: an office id of another organization does not exist for it.
type Access interface {
	// OfficeOK reports whether the id is an office of this organization that a group may be mapped to (not General).
	OfficeOK(ctx context.Context, org, officeID string) bool
	// AddToOffice makes the person a member; created is false when they already were (in any role).
	AddToOffice(ctx context.Context, org, actor, officeID, userID string) (created bool, err error)
	RemoveFromOffice(ctx context.Context, org, actor, officeID, userID string) error
	// Functions returns the role and the functions the person holds now (effective).
	Functions(ctx context.Context, org, userID string) (auth.Role, []auth.Function, error)
	SetFunctions(ctx context.Context, org, actor, userID string, fns []auth.Function) error
}

// SetAccess installs what groups grant (call it before serving: the offices are built after the identity stack).
func (s *Service) SetAccess(a Access) { s.access = a }

// GroupsEnabled says whether custom groups are available (a store that supports them).
func (s *Service) GroupsEnabled() bool { return s.groups != nil }

var errGroupsOff = errf(400, "invalidValue", "groups are the roles admin, member and viewer")

// GroupView is a custom group with its members, for the SCIM answer.
type GroupView struct {
	CustomGroup
	Members []View
}

func (s *Service) groupView(ctx context.Context, g CustomGroup) (GroupView, error) {
	ms, err := s.groups.ListGroupMembers(ctx, g.OrgID, g.ID)
	if err != nil {
		return GroupView{}, err
	}
	v := GroupView{CustomGroup: g}
	for _, m := range ms {
		if u, err := s.o.Store.GetUser(ctx, g.OrgID, m.UserID); err == nil {
			v.Members = append(v.Members, s.view(ctx, u))
		}
	}
	return v, nil
}

// CustomGroups lists the custom groups of the organization.
func (s *Service) CustomGroups(ctx context.Context, org string) ([]GroupView, error) {
	if s.groups == nil {
		return nil, nil
	}
	gs, err := s.groups.ListGroups(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]GroupView, 0, len(gs))
	for _, g := range gs {
		v, err := s.groupView(ctx, g)
		if err != nil {
			return nil, err
		}
		out = append(out, v)
	}
	return out, nil
}

func (s *Service) groupOf(ctx context.Context, org, id string) (CustomGroup, error) {
	if s.groups == nil {
		return CustomGroup{}, errNotFound
	}
	return s.groups.GetGroup(ctx, org, id)
}

// CustomGroup returns one custom group.
func (s *Service) CustomGroup(ctx context.Context, org, id string) (GroupView, error) {
	if s.groups == nil {
		return GroupView{}, errNotFound
	}
	g, err := s.groups.GetGroup(ctx, org, id)
	if err != nil {
		return GroupView{}, errNotFound
	}
	return s.groupView(ctx, g)
}

// IsRoleGroup reports whether the name or id is one of the fixed role groups.
func IsRoleGroup(name string) bool {
	return validRole(auth.Role(strings.ToLower(strings.TrimSpace(name))))
}

func validGroupName(name string) (string, error) {
	name = strings.TrimSpace(name)
	if name == "" || len(name) > 128 {
		return "", errf(400, "invalidValue", "displayName is required (up to 128 characters)")
	}
	if IsRoleGroup(name) || strings.EqualFold(name, string(auth.RoleOwner)) { // SCIM never reaches the owner role, not even by name
		return "", errf(400, "invalidValue", "that name is one of the role groups")
	}
	return name, nil
}

// CreateGroup stores a group the identity provider pushed. It is unmapped: it grants nothing until it is mapped.
func (s *Service) CreateGroup(ctx context.Context, org, actor, name, externalID string, members []string) (GroupView, error) {
	if s.groups == nil {
		return GroupView{}, errGroupsOff
	}
	name, err := validGroupName(name)
	if err != nil {
		return GroupView{}, err
	}
	if _, err := s.groups.FindGroupByName(ctx, org, name); err == nil {
		return GroupView{}, errf(409, "uniqueness", "a group with that displayName already exists")
	}
	now := s.o.Now().UTC()
	g := CustomGroup{OrgID: org, ID: uuid.NewString(), ExternalID: strings.TrimSpace(externalID), DisplayName: name, CreatedAt: now, UpdatedAt: now}
	if err := s.groups.PutGroup(ctx, g); err != nil {
		return GroupView{}, err
	}
	s.o.Audit(ctx, org, actor, "scim.group_created", map[string]any{"group": g.ID, "name": name, "review": true})
	if err := s.AddGroupMembers(ctx, org, actor, g.ID, members); err != nil {
		return GroupView{}, err
	}
	return s.CustomGroup(ctx, org, g.ID)
}

// RenameGroup changes the display name (the mapping follows the group, not the name).
func (s *Service) RenameGroup(ctx context.Context, org, actor, id, name string) error {
	g, err := s.groups.GetGroup(ctx, org, id)
	if err != nil {
		return errNotFound
	}
	name, err = validGroupName(name)
	if err != nil {
		return err
	}
	if strings.EqualFold(name, g.DisplayName) {
		g.DisplayName = name
	} else {
		if other, err := s.groups.FindGroupByName(ctx, org, name); err == nil && other.ID != g.ID {
			return errf(409, "uniqueness", "a group with that displayName already exists")
		}
		g.DisplayName = name
	}
	g.UpdatedAt = s.o.Now().UTC()
	return s.groups.PutGroup(ctx, g)
}

// AddGroupMembers puts people (provisioned users of THIS organization) in the group.
func (s *Service) AddGroupMembers(ctx context.Context, org, actor, id string, userIDs []string) error {
	g, err := s.groups.GetGroup(ctx, org, id)
	if err != nil {
		return errNotFound
	}
	have, err := s.groups.ListGroupMembers(ctx, org, id)
	if err != nil {
		return err
	}
	in := map[string]bool{}
	for _, m := range have {
		in[m.UserID] = true
	}
	for _, uid := range userIDs {
		u, err := s.o.Store.GetUser(ctx, org, uid)
		if err != nil {
			return errf(400, "invalidValue", "a member of the group is not a provisioned user of this organization")
		}
		if in[uid] {
			continue
		}
		in[uid] = true
		m := s.applyRow(ctx, actor, g, u, GroupMember{OrgID: org, GroupID: id, UserID: uid, CreatedAt: s.o.Now().UTC()})
		if err := s.groups.PutGroupMember(ctx, m); err != nil {
			return err
		}
		s.o.Audit(ctx, org, actor, "scim.group_member_added", map[string]any{"group": id, "name": g.DisplayName, "user_id": uid,
			"target_kind": string(g.Kind), "target": g.Target, "applied": m.Applied})
	}
	return nil
}

// RemoveGroupMembers takes people out of the group and takes back what the group gave them.
func (s *Service) RemoveGroupMembers(ctx context.Context, org, actor, id string, userIDs []string) error {
	g, err := s.groups.GetGroup(ctx, org, id)
	if err != nil {
		return errNotFound
	}
	have, err := s.groups.ListGroupMembers(ctx, org, id)
	if err != nil {
		return err
	}
	row := map[string]GroupMember{}
	for _, m := range have {
		row[m.UserID] = m
	}
	for _, uid := range userIDs {
		m, ok := row[uid]
		if !ok {
			continue
		}
		s.revokeRow(ctx, actor, g, m)
		if err := s.groups.DeleteGroupMember(ctx, org, id, uid); err != nil {
			return err
		}
		s.o.Audit(ctx, org, actor, "scim.group_member_removed", map[string]any{"group": id, "name": g.DisplayName, "user_id": uid,
			"target_kind": string(g.Kind), "target": g.Target, "was_applied": m.Applied})
	}
	return nil
}

// ReplaceGroupMembersOf makes the members of a custom group exactly userIDs.
func (s *Service) ReplaceGroupMembersOf(ctx context.Context, org, actor, id string, userIDs []string) error {
	have, err := s.groups.ListGroupMembers(ctx, org, id)
	if err != nil {
		return err
	}
	want := map[string]bool{}
	for _, u := range userIDs {
		want[u] = true
	}
	var drop []string
	for _, m := range have {
		if !want[m.UserID] {
			drop = append(drop, m.UserID)
		}
	}
	if err := s.AddGroupMembers(ctx, org, actor, id, userIDs); err != nil {
		return err
	}
	return s.RemoveGroupMembers(ctx, org, actor, id, drop)
}

// DeleteGroup removes a custom group and what it granted.
func (s *Service) DeleteGroup(ctx context.Context, org, actor, id string) error {
	if s.groups == nil {
		return errNotFound
	}
	g, err := s.groups.GetGroup(ctx, org, id)
	if err != nil {
		return errNotFound
	}
	ms, err := s.groups.ListGroupMembers(ctx, org, id)
	if err != nil {
		return err
	}
	for _, m := range ms {
		s.revokeRow(ctx, actor, g, m)
		_ = s.groups.DeleteGroupMember(ctx, org, id, m.UserID)
	}
	if err := s.groups.DeleteGroup(ctx, org, id); err != nil {
		return err
	}
	s.o.Audit(ctx, org, actor, "scim.group_deleted", map[string]any{"group": id, "name": g.DisplayName, "members": len(ms)})
	return nil
}

// ---- the mapping (administrator) ----

// ErrBadTarget is a mapping target that does not exist in the organization (or one that cannot be a target).
var ErrBadTarget = errors.New("scim: that department or function cannot be a target of a group")

// SetGroupMapping maps a group to a department or a function, marks it as reviewed with no access, or sends it back to
// the queue. What the old mapping granted is taken back first, then what the new one grants is given to the members.
func (s *Service) SetGroupMapping(ctx context.Context, org, actor, id string, kind TargetKind, target string) (GroupSummary, error) {
	if s.groups == nil {
		return GroupSummary{}, errNotFound
	}
	g, err := s.groups.GetGroup(ctx, org, id)
	if err != nil {
		return GroupSummary{}, ErrNotFound
	}
	target = strings.TrimSpace(target)
	switch kind {
	case TargetUnmapped, TargetIgnored:
		target = ""
	case TargetOffice:
		if s.access == nil || !s.access.OfficeOK(ctx, org, target) {
			return GroupSummary{}, ErrBadTarget
		}
	case TargetFunction:
		if !auth.Function(target).Valid() || s.access == nil {
			return GroupSummary{}, ErrBadTarget
		}
	default:
		return GroupSummary{}, ErrBadTarget
	}
	if g.Kind == kind && g.Target == target {
		return s.summary(ctx, g)
	}
	ms, err := s.groups.ListGroupMembers(ctx, org, id)
	if err != nil {
		return GroupSummary{}, err
	}
	for i, m := range ms { // the old mapping lets go first
		s.revokeRow(ctx, actor, g, m)
		ms[i].Applied, ms[i].Added = false, false
	}
	from := map[string]any{"kind": string(g.Kind), "target": g.Target}
	g.Kind, g.Target, g.MappedBy, g.MappedAt, g.UpdatedAt = kind, target, actor, s.o.Now().UTC(), s.o.Now().UTC()
	if err := s.groups.PutGroup(ctx, g); err != nil {
		return GroupSummary{}, err
	}
	applied, held := 0, 0
	for _, m := range ms {
		u, err := s.o.Store.GetUser(ctx, org, m.UserID)
		if err == nil {
			m = s.applyRow(ctx, actor, g, u, m)
		}
		if err := s.groups.PutGroupMember(ctx, m); err != nil {
			return GroupSummary{}, err
		}
		if m.Applied {
			applied++
		} else if g.Mapped() {
			held++
		}
	}
	s.o.Audit(ctx, org, actor, "scim.group_mapped", map[string]any{"group": id, "name": g.DisplayName, "from": from,
		"to": map[string]any{"kind": string(kind), "target": target}, "members": len(ms), "applied": applied, "held_back": held})
	return s.summary(ctx, g)
}

// GroupSummary is what the administrator's screen shows for each group.
type GroupSummary struct {
	ID          string     `json:"id"`
	ExternalID  string     `json:"external_id"`
	DisplayName string     `json:"display_name"`
	Kind        TargetKind `json:"kind"`
	Target      string     `json:"target"`
	Members     int        `json:"members"`
	Applied     int        `json:"applied"`
	HeldBack    int        `json:"held_back"` // mapped, but the person cannot hold it yet (not active, or not an administrator for a function)
	Review      bool       `json:"review"`    // unmapped: waiting for an administrator
	MappedBy    string     `json:"mapped_by,omitempty"`
	MappedAt    time.Time  `json:"mapped_at,omitempty"`
}

func (s *Service) summary(ctx context.Context, g CustomGroup) (GroupSummary, error) {
	ms, err := s.groups.ListGroupMembers(ctx, g.OrgID, g.ID)
	if err != nil {
		return GroupSummary{}, err
	}
	out := GroupSummary{ID: g.ID, ExternalID: g.ExternalID, DisplayName: g.DisplayName, Kind: g.Kind, Target: g.Target, Members: len(ms),
		Review: g.Kind == TargetUnmapped, MappedBy: g.MappedBy, MappedAt: g.MappedAt}
	for _, m := range ms {
		if m.Applied {
			out.Applied++
		} else if g.Mapped() {
			out.HeldBack++
		}
	}
	return out, nil
}

// GroupSummaries lists the groups for the administrator, the unmapped ones (the review queue) first.
func (s *Service) GroupSummaries(ctx context.Context, org string) ([]GroupSummary, error) {
	if s.groups == nil {
		return nil, nil
	}
	gs, err := s.groups.ListGroups(ctx, org)
	if err != nil {
		return nil, err
	}
	out := make([]GroupSummary, 0, len(gs))
	for _, g := range gs {
		sm, err := s.summary(ctx, g)
		if err != nil {
			return nil, err
		}
		out = append(out, sm)
	}
	sort.SliceStable(out, func(i, j int) bool {
		if out[i].Review != out[j].Review {
			return out[i].Review
		}
		return strings.ToLower(out[i].DisplayName) < strings.ToLower(out[j].DisplayName)
	})
	return out, nil
}

// ---- applying and taking back ----

// applyRow gives a member the access of the group's target (idempotent: a row already applied is returned as it is).
func (s *Service) applyRow(ctx context.Context, actor string, g CustomGroup, u User, m GroupMember) GroupMember {
	if m.Applied || !g.Mapped() || !u.Active || s.access == nil {
		return m
	}
	switch g.Kind {
	case TargetOffice:
		created, err := s.access.AddToOffice(ctx, g.OrgID, actor, g.Target, u.UserID)
		if err != nil {
			s.o.Audit(ctx, g.OrgID, actor, "scim.group_apply_failed", map[string]any{"group": g.ID, "user_id": u.UserID, "kind": "office"})
			return m
		}
		m.Applied, m.Added = true, created
	case TargetFunction:
		role, fns, err := s.access.Functions(ctx, g.OrgID, u.UserID)
		if err != nil {
			s.o.Audit(ctx, g.OrgID, actor, "scim.group_apply_failed", map[string]any{"group": g.ID, "user_id": u.UserID, "kind": "function"})
			return m
		}
		switch {
		case role == auth.RoleOwner:
			m.Applied, m.Added = true, false // the owner holds every function already
		case role != auth.RoleAdmin:
			s.o.Audit(ctx, g.OrgID, actor, "scim.group_held_back", map[string]any{"group": g.ID, "user_id": u.UserID, "function": g.Target, "reason": "needs_admin"})
		case hasFn(fns, auth.Function(g.Target)):
			m.Applied, m.Added = true, false
		default:
			if err := s.access.SetFunctions(ctx, g.OrgID, actor, u.UserID, append(append([]auth.Function{}, fns...), auth.Function(g.Target))); err != nil {
				s.o.Audit(ctx, g.OrgID, actor, "scim.group_apply_failed", map[string]any{"group": g.ID, "user_id": u.UserID, "kind": "function"})
				return m
			}
			m.Applied, m.Added = true, true
		}
	}
	return m
}

func hasFn(fns []auth.Function, f auth.Function) bool {
	for _, x := range fns {
		if x == f {
			return true
		}
	}
	return false
}

// revokeRow takes back what the group created for this person. Access that existed before the group, or that another
// group of the same target also holds, stays.
func (s *Service) revokeRow(ctx context.Context, actor string, g CustomGroup, m GroupMember) {
	if !m.Applied || !m.Added || s.access == nil {
		return
	}
	if other, ok := s.otherHolder(ctx, g, m.UserID); ok {
		other.Added = true // the access now belongs to the other group
		_ = s.groups.PutGroupMember(ctx, other)
		return
	}
	switch g.Kind {
	case TargetOffice:
		if err := s.access.RemoveFromOffice(ctx, g.OrgID, actor, g.Target, m.UserID); err != nil {
			s.o.Audit(ctx, g.OrgID, actor, "scim.group_revoke_failed", map[string]any{"group": g.ID, "user_id": m.UserID, "kind": "office"})
		}
	case TargetFunction:
		_, fns, err := s.access.Functions(ctx, g.OrgID, m.UserID)
		if err == nil {
			keep := []auth.Function{}
			for _, f := range fns {
				if f != auth.Function(g.Target) {
					keep = append(keep, f)
				}
			}
			err = s.access.SetFunctions(ctx, g.OrgID, actor, m.UserID, keep)
		}
		if err != nil {
			s.o.Audit(ctx, g.OrgID, actor, "scim.group_revoke_failed", map[string]any{"group": g.ID, "user_id": m.UserID, "kind": "function"})
		}
	}
}

// otherHolder finds another group with the same target in which the person holds the access too.
func (s *Service) otherHolder(ctx context.Context, g CustomGroup, userID string) (GroupMember, bool) {
	rows, err := s.groups.MembershipsOf(ctx, g.OrgID, userID)
	if err != nil {
		return GroupMember{}, false
	}
	for _, r := range rows {
		if r.GroupID == g.ID || !r.Applied {
			continue
		}
		og, err := s.groups.GetGroup(ctx, g.OrgID, r.GroupID)
		if err == nil && og.Kind == g.Kind && og.Target == g.Target {
			return r, true
		}
	}
	return GroupMember{}, false
}

// groupsOnLeave: a person who was deactivated lost every office and function with their membership (the leaver flow
// and the account removal do that); the rows say so, so that re-activating them grants exactly the current mapping.
func (s *Service) groupsOnLeave(ctx context.Context, org, actor, userID string) {
	if s.groups == nil {
		return
	}
	rows, err := s.groups.MembershipsOf(ctx, org, userID)
	if err != nil {
		return
	}
	for _, r := range rows {
		if r.Applied || r.Added {
			if og, err := s.groups.GetGroup(ctx, org, r.GroupID); err == nil && og.Kind == TargetOffice {
				s.revokeRow(ctx, actor, og, r) // belt and braces: the leaver flow removed the office rows already
			}
			r.Applied, r.Added = false, false
			_ = s.groups.PutGroupMember(ctx, r)
		}
	}
}

// groupsReapply gives an active person what their groups map to now (on activation, and when they become an
// administrator and a function that was held back can apply).
func (s *Service) groupsReapply(ctx context.Context, org, actor, userID string) {
	if s.groups == nil {
		return
	}
	u, err := s.o.Store.GetUser(ctx, org, userID)
	if err != nil || !u.Active {
		return
	}
	rows, err := s.groups.MembershipsOf(ctx, org, userID)
	if err != nil {
		return
	}
	for _, r := range rows {
		if r.Applied {
			continue
		}
		g, err := s.groups.GetGroup(ctx, org, r.GroupID)
		if err != nil {
			continue
		}
		if n := s.applyRow(ctx, actor, g, u, r); n.Applied {
			_ = s.groups.PutGroupMember(ctx, n)
			s.o.Audit(ctx, org, actor, "scim.group_member_applied", map[string]any{"group": g.ID, "user_id": userID, "target_kind": string(g.Kind), "target": g.Target})
		}
	}
}

// groupsOnDemote: a function only works for an administrator; when the person stops being one the grant is taken back
// (it is applied again, from the same row, if they become one again).
func (s *Service) groupsOnDemote(ctx context.Context, org, actor, userID string) {
	if s.groups == nil {
		return
	}
	rows, err := s.groups.MembershipsOf(ctx, org, userID)
	if err != nil {
		return
	}
	for _, r := range rows {
		if !r.Applied {
			continue
		}
		g, err := s.groups.GetGroup(ctx, org, r.GroupID)
		if err != nil || g.Kind != TargetFunction {
			continue
		}
		s.revokeRow(ctx, actor, g, r)
		r.Applied, r.Added = false, false
		_ = s.groups.PutGroupMember(ctx, r)
		s.o.Audit(ctx, org, actor, "scim.group_held_back", map[string]any{"group": g.ID, "user_id": userID, "function": g.Target, "reason": "no_longer_admin"})
	}
}

// ---- stores ----

// MemStore group tables live next to the users (see store.go).
type memGroups struct {
	mu      sync.Mutex
	groups  map[[2]string]CustomGroup
	members map[[3]string]GroupMember
}

func (m *MemStore) g() *memGroups {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.groupData == nil {
		m.groupData = &memGroups{groups: map[[2]string]CustomGroup{}, members: map[[3]string]GroupMember{}}
	}
	return m.groupData
}

func (m *MemStore) ListGroups(_ context.Context, org string) ([]CustomGroup, error) {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	var out []CustomGroup
	for k, g := range d.groups {
		if k[0] == org {
			out = append(out, g)
		}
	}
	sort.Slice(out, func(i, j int) bool { return strings.ToLower(out[i].DisplayName) < strings.ToLower(out[j].DisplayName) })
	return out, nil
}

func (m *MemStore) GetGroup(_ context.Context, org, id string) (CustomGroup, error) {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	g, ok := d.groups[[2]string{org, id}]
	if !ok {
		return CustomGroup{}, ErrNotFound
	}
	return g, nil
}

func (m *MemStore) FindGroupByName(_ context.Context, org, name string) (CustomGroup, error) {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	for k, g := range d.groups {
		if k[0] == org && strings.EqualFold(g.DisplayName, name) {
			return g, nil
		}
	}
	return CustomGroup{}, ErrNotFound
}

func (m *MemStore) PutGroup(_ context.Context, g CustomGroup) error {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	d.groups[[2]string{g.OrgID, g.ID}] = g
	return nil
}

func (m *MemStore) DeleteGroup(_ context.Context, org, id string) error {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	delete(d.groups, [2]string{org, id})
	for k := range d.members {
		if k[0] == org && k[1] == id {
			delete(d.members, k)
		}
	}
	return nil
}

func (m *MemStore) ListGroupMembers(_ context.Context, org, gid string) ([]GroupMember, error) {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	var out []GroupMember
	for k, v := range d.members {
		if k[0] == org && k[1] == gid {
			out = append(out, v)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].UserID < out[j].UserID })
	return out, nil
}

func (m *MemStore) MembershipsOf(_ context.Context, org, uid string) ([]GroupMember, error) {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	var out []GroupMember
	for k, v := range d.members {
		if k[0] == org && k[2] == uid {
			out = append(out, v)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].GroupID < out[j].GroupID })
	return out, nil
}

func (m *MemStore) PutGroupMember(_ context.Context, gm GroupMember) error {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	if _, ok := d.groups[[2]string{gm.OrgID, gm.GroupID}]; !ok {
		return ErrNotFound
	}
	d.members[[3]string{gm.OrgID, gm.GroupID, gm.UserID}] = gm
	return nil
}

func (m *MemStore) DeleteGroupMember(_ context.Context, org, gid, uid string) error {
	d := m.g()
	d.mu.Lock()
	defer d.mu.Unlock()
	delete(d.members, [3]string{org, gid, uid})
	return nil
}

var (
	_ GroupStore = (*MemStore)(nil)
	_ GroupStore = (*PGStore)(nil)
)

const groupCols = `id, external_id, display_name, target_kind, target_id, mapped_by, mapped_at, created_at, updated_at`

func scanGroup(org string, r pgx.Row) (CustomGroup, error) {
	g := CustomGroup{OrgID: org}
	var kind string
	var mapped *time.Time
	err := r.Scan(&g.ID, &g.ExternalID, &g.DisplayName, &kind, &g.Target, &g.MappedBy, &mapped, &g.CreatedAt, &g.UpdatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return CustomGroup{}, ErrNotFound
	}
	g.Kind = TargetKind(kind)
	if mapped != nil {
		g.MappedAt = *mapped
	}
	return g, err
}

func (s *PGStore) oneGroup(ctx context.Context, org, q string, args ...any) (CustomGroup, error) {
	var g CustomGroup
	err := auth.WithOrgTx(ctx, s.db, org, func(tx pgx.Tx) error {
		var e error
		g, e = scanGroup(org, tx.QueryRow(ctx, q, args...))
		return e
	})
	return g, err
}

func (s *PGStore) ListGroups(ctx context.Context, org string) ([]CustomGroup, error) {
	var out []CustomGroup
	err := auth.WithOrgTx(ctx, s.db, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+groupCols+` FROM scim_groups WHERE org_id = $1 ORDER BY lower(display_name)`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			g, err := scanGroup(org, rows)
			if err != nil {
				return err
			}
			out = append(out, g)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGStore) GetGroup(ctx context.Context, org, id string) (CustomGroup, error) {
	return s.oneGroup(ctx, org, `SELECT `+groupCols+` FROM scim_groups WHERE org_id = $1 AND id = $2`, org, id)
}

func (s *PGStore) FindGroupByName(ctx context.Context, org, name string) (CustomGroup, error) {
	return s.oneGroup(ctx, org, `SELECT `+groupCols+` FROM scim_groups WHERE org_id = $1 AND lower(display_name) = lower($2)`, org, name)
}

func (s *PGStore) PutGroup(ctx context.Context, g CustomGroup) error {
	var mapped *time.Time
	if !g.MappedAt.IsZero() {
		mapped = &g.MappedAt
	}
	return auth.WithOrgTx(ctx, s.db, g.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO scim_groups (org_id, id, external_id, display_name, target_kind, target_id, mapped_by, mapped_at, created_at, updated_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
			ON CONFLICT (org_id, id) DO UPDATE SET external_id=EXCLUDED.external_id, display_name=EXCLUDED.display_name, target_kind=EXCLUDED.target_kind,
			  target_id=EXCLUDED.target_id, mapped_by=EXCLUDED.mapped_by, mapped_at=EXCLUDED.mapped_at, updated_at=EXCLUDED.updated_at`,
			g.OrgID, g.ID, g.ExternalID, g.DisplayName, string(g.Kind), g.Target, g.MappedBy, mapped, g.CreatedAt, g.UpdatedAt)
		return err
	})
}

func (s *PGStore) DeleteGroup(ctx context.Context, org, id string) error {
	return auth.WithOrgTx(ctx, s.db, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM scim_groups WHERE org_id = $1 AND id = $2`, org, id)
		return err
	})
}

func (s *PGStore) members(ctx context.Context, org, q string, args ...any) ([]GroupMember, error) {
	var out []GroupMember
	err := auth.WithOrgTx(ctx, s.db, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, q, args...)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			m := GroupMember{OrgID: org}
			if err := rows.Scan(&m.GroupID, &m.UserID, &m.Applied, &m.Added, &m.CreatedAt); err != nil {
				return err
			}
			out = append(out, m)
		}
		return rows.Err()
	})
	return out, err
}

func (s *PGStore) ListGroupMembers(ctx context.Context, org, gid string) ([]GroupMember, error) {
	return s.members(ctx, org, `SELECT group_id, user_id, applied, added, created_at FROM scim_group_members WHERE org_id = $1 AND group_id = $2 ORDER BY user_id`, org, gid)
}

func (s *PGStore) MembershipsOf(ctx context.Context, org, uid string) ([]GroupMember, error) {
	return s.members(ctx, org, `SELECT group_id, user_id, applied, added, created_at FROM scim_group_members WHERE org_id = $1 AND user_id = $2 ORDER BY group_id`, org, uid)
}

func (s *PGStore) PutGroupMember(ctx context.Context, m GroupMember) error {
	return auth.WithOrgTx(ctx, s.db, m.OrgID, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO scim_group_members (org_id, group_id, user_id, applied, added, created_at) VALUES ($1,$2,$3,$4,$5,$6)
			ON CONFLICT (org_id, group_id, user_id) DO UPDATE SET applied=EXCLUDED.applied, added=EXCLUDED.added`,
			m.OrgID, m.GroupID, m.UserID, m.Applied, m.Added, m.CreatedAt)
		return err
	})
}

func (s *PGStore) DeleteGroupMember(ctx context.Context, org, gid, uid string) error {
	return auth.WithOrgTx(ctx, s.db, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `DELETE FROM scim_group_members WHERE org_id = $1 AND group_id = $2 AND user_id = $3`, org, gid, uid)
		return err
	})
}
