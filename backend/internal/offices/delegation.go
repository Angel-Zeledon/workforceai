package offices

import "context"

// Delegation is what the direction (owner and administrators) lets the responsible of a department do by themselves
// in their own department. Everything is off until the direction turns it on; only an owner or administrator changes it.
type Delegation struct {
	// LeadsInvite: a responsible invites people to their department (always as members, never as responsible or admin).
	LeadsInvite bool `json:"leads_invite"`
	// LeadsHire: a responsible hires agents for their department (the plan and agent limits still apply).
	LeadsHire bool `json:"leads_hire"`
}

// DelegationStore persists the delegation of an organization. The stores of this package implement it; the service
// treats a store without it as "nothing delegated".
type DelegationStore interface {
	GetDelegation(ctx context.Context, org string) (Delegation, error)
	PutDelegation(ctx context.Context, org string, d Delegation) error
}

// Delegation reads what is delegated to the responsibles of the organization.
func (s *Service) Delegation(ctx context.Context, org string) (Delegation, error) {
	ds, ok := s.cfg.Store.(DelegationStore)
	if !ok {
		return Delegation{}, nil
	}
	return ds.GetDelegation(ctx, org)
}

// SetDelegation changes the delegation. Only an administrator (the owner included) may; the change is audited.
func (s *Service) SetDelegation(ctx context.Context, org string, v Viewer, d Delegation) (Delegation, error) {
	if !v.Admin {
		return Delegation{}, forbidden("only the direction changes what the responsibles may do")
	}
	ds, ok := s.cfg.Store.(DelegationStore)
	if !ok {
		return Delegation{}, invalid("delegation is not available")
	}
	s.wmu.Lock()
	defer s.wmu.Unlock()
	old, err := ds.GetDelegation(ctx, org)
	if err != nil {
		return Delegation{}, err
	}
	if err := ds.PutDelegation(ctx, org, d); err != nil {
		return Delegation{}, err
	}
	s.audit(ctx, org, v, "delegation.changed", org, map[string]any{
		"leads_invite": map[string]any{"from": old.LeadsInvite, "to": d.LeadsInvite},
		"leads_hire":   map[string]any{"from": old.LeadsHire, "to": d.LeadsHire},
	})
	return d, nil
}

// leadOf: user is a responsible of a real department that is not General.
func (s *Service) leadOf(ctx context.Context, org, user, office string) bool {
	if user == "" || office == "" || office == GeneralID {
		return false
	}
	m, err := s.fresh(ctx, org)
	return err == nil && m.IsLead(user, office)
}

// LeadMayInvite: the direction delegated invitations and user leads the department.
func (s *Service) LeadMayInvite(ctx context.Context, org, user, office string) bool {
	d, err := s.Delegation(ctx, org)
	return err == nil && d.LeadsInvite && s.leadOf(ctx, org, user, office)
}

// LeadMayHire: the direction delegated hiring and user leads the department.
func (s *Service) LeadMayHire(ctx context.Context, org, user, office string) bool {
	d, err := s.Delegation(ctx, org)
	return err == nil && d.LeadsHire && s.leadOf(ctx, org, user, office)
}

// GetDelegation implements DelegationStore in memory.
func (m *MemStore) GetDelegation(_ context.Context, org string) (Delegation, error) {
	m.dmu.Lock()
	defer m.dmu.Unlock()
	return m.deleg[org], nil
}

// PutDelegation implements DelegationStore in memory.
func (m *MemStore) PutDelegation(_ context.Context, org string, d Delegation) error {
	m.dmu.Lock()
	defer m.dmu.Unlock()
	if m.deleg == nil {
		m.deleg = map[string]Delegation{}
	}
	m.deleg[org] = d
	return nil
}
