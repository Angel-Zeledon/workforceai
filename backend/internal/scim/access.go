package scim

import (
	"context"
	"slices"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/offices"
)

// OfficeAccess is what a SCIM group grants (the Access of this package): membership of an office of the organization and the
// direction functions of an administrator. Every call is scoped to the organization it names; an office id of another
// organization does not exist in its model.
type OfficeAccess struct {
	Offices *offices.Service
	Auth    auth.Store
}

func (a OfficeAccess) OfficeOK(ctx context.Context, org, id string) bool {
	m, err := a.Offices.Fresh(ctx, org)
	if err != nil {
		return false
	}
	o, ok := m.Office(id)
	return ok && !o.General
}

func (a OfficeAccess) AddToOffice(ctx context.Context, org, actor, id, user string) (bool, error) {
	m, err := a.Offices.Fresh(ctx, org)
	if err != nil {
		return false, err
	}
	if slices.Contains(m.MemberOfficesOf(user), id) || slices.Contains(m.ExplicitLeads(id), user) {
		return false, nil // already in it (a leader keeps their role): nothing for the group to take back later
	}
	if _, err := a.Offices.AddMember(ctx, org, offices.Viewer{UserID: actor, Admin: true}, id, user, offices.RoleMember); err != nil {
		return false, err
	}
	return true, nil
}

func (a OfficeAccess) RemoveFromOffice(ctx context.Context, org, actor, id, user string) error {
	_, err := a.Offices.RemoveMember(ctx, org, offices.Viewer{UserID: actor, Admin: true}, id, user)
	return err
}

func (a OfficeAccess) Functions(ctx context.Context, org, user string) (auth.Role, []auth.Function, error) {
	m, err := a.Auth.GetMembership(ctx, org, user)
	if err != nil {
		return "", nil, err
	}
	return m.Role, auth.EffectiveFunctions(m.Role, m.Functions), nil
}

func (a OfficeAccess) SetFunctions(ctx context.Context, org, _, user string, fns []auth.Function) error {
	norm, err := auth.NormalizeFunctions(fns)
	if err != nil {
		return err
	}
	return a.Auth.SetMemberFunctions(ctx, org, user, norm)
}
