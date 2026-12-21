package offices

import "context"

// AccountOffices answers which department each account of the organization is of, for the rules that follow the account (the
// models it may use, its monthly limit): its place in the org chart, where a department without an office of its own counts as
// the nearest one above that has it; without a place, the offices it is a member of. Empty = none: it follows General.
// The org chart is read every time, so a person who is moved follows the new rules from their next message.
func (s *Service) AccountOffices(ctx context.Context, org string) (func(user string) []string, error) {
	m, err := s.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	place := map[string]string{}
	if s.cfg.Placements != nil {
		if place, err = s.cfg.Placements(ctx, org); err != nil {
			return nil, err
		}
	}
	return func(user string) []string {
		if d := place[user]; d != "" {
			if _, ok := m.byID[d]; ok {
				return []string{d}
			}
			if up := m.Ancestors(d); len(up) > 0 {
				return up[:1]
			}
		}
		return m.MemberOfficesOf(user)
	}, nil
}

// AccountBranches is AccountOffices with every department above, the nearest first; General for an account without one.
func (s *Service) AccountBranches(ctx context.Context, org string) (func(user string) []string, error) {
	of, err := s.AccountOffices(ctx, org)
	if err != nil {
		return nil, err
	}
	m, err := s.Model(ctx, org)
	if err != nil {
		return nil, err
	}
	return func(user string) []string {
		var out []string
		for _, o := range of(user) {
			out = append(append(out, o), m.Ancestors(o)...)
		}
		if len(out) == 0 {
			return []string{GeneralID}
		}
		return out
	}, nil
}
