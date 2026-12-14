package application

import (
	"context"
	"fmt"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/policy"
)

// DepartmentTiers are the authority rows a department has added for itself (policy/dept_authority.go).
func (s *SoD) DepartmentTiers(ctx context.Context, dept string) []policy.AuthorityRow {
	if s.Store == nil {
		return nil
	}
	st, err := s.Store.GetOrgSettings(ctx, s.org(ctx))
	if err != nil || st.Rules.Governance == nil {
		return nil
	}
	return st.Rules.Governance.DeptAuthority[dept]
}

// OrgAuthorityCurrency is the currency the department's amounts are written in by default.
func (s *SoD) OrgAuthorityCurrency(ctx context.Context) string {
	if c := s.OrgCurrency(ctx); c != "" {
		return c
	}
	return policy.NormalizeCurrency("")
}

// SetDepartmentTiers stores the rows of a department (they replace its previous ones; no rows removes them). The
// direction sets anything; with tightenOnly (a leader) the rows must only ask for more than what already applies from
// the company's matrix and the departments above (deptPath: root down to this department). Every change is audited.
func (s *SoD) SetDepartmentTiers(ctx context.Context, by, dept, deptName string, deptPath []string, rows []policy.AuthorityRow, tightenOnly bool) ([]policy.AuthorityRow, error) {
	if s.Store == nil {
		return nil, fmt.Errorf("%w: las reglas de la empresa no están disponibles", domain.ErrInvalid)
	}
	org := s.org(ctx)
	st, err := s.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return nil, err
	}
	if st.Rules.Governance == nil {
		st.Rules.Governance = &policy.Governance{}
	}
	g := st.Rules.Governance
	clean, err := policy.CleanDeptRows(dept, deptName, rows, g.OrgCurrency())
	if err != nil {
		return nil, fmt.Errorf("%w: %v", domain.ErrInvalid, err)
	}
	if tightenOnly {
		others := *g
		others.DeptAuthority = map[string][]policy.AuthorityRow{}
		for d, r := range g.DeptAuthority {
			if d != dept {
				others.DeptAuthority[d] = r
			}
		}
		if err := policy.TightenOnly(others.EffectiveAuthority(), deptPath, clean, g.OrgCurrency()); err != nil {
			return nil, fmt.Errorf("%w: %v", domain.ErrForbidden, err)
		}
	}
	before := len(g.DeptAuthority[dept])
	if len(clean) == 0 {
		delete(g.DeptAuthority, dept)
		if len(g.DeptAuthority) == 0 {
			g.DeptAuthority = nil
		}
	} else {
		if g.DeptAuthority == nil {
			g.DeptAuthority = map[string][]policy.AuthorityRow{}
		}
		g.DeptAuthority[dept] = clean
	}
	if err := g.Validate(); err != nil {
		return nil, fmt.Errorf("%w: %v", domain.ErrInvalid, err)
	}
	if err := s.Store.PutOrgSettings(ctx, org, st); err != nil {
		return nil, err
	}
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: "authority.department_tiers_changed", Entity: "office", EntityID: dept,
			Details: map[string]any{"rows": len(clean), "previous_rows": before, "tighten_only": tightenOnly}})
	}
	return clean, nil
}
