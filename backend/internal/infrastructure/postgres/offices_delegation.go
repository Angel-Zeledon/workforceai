package postgres

import (
	"context"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

var _ offices.DelegationStore = (*OfficesStore)(nil)

// GetDelegation reads what the direction delegated to the responsibles (migration 842); no row = nothing.
func (o *OfficesStore) GetDelegation(ctx context.Context, org string) (offices.Delegation, error) {
	d, err := one(ctx, o.S, org, func(r scanner) (offices.Delegation, error) {
		var x offices.Delegation
		err := r.Scan(&x.LeadsInvite, &x.LeadsHire)
		return x, err
	}, `SELECT leads_invite, leads_hire FROM lead_delegation WHERE org_id=$1`, org)
	if err != nil {
		if mapErr(err) == domain.ErrNotFound {
			return offices.Delegation{}, nil
		}
		return offices.Delegation{}, err
	}
	return d, nil
}

// PutDelegation saves the delegation of the organization.
func (o *OfficesStore) PutDelegation(ctx context.Context, org string, d offices.Delegation) error {
	return o.S.exec(ctx, org, `INSERT INTO lead_delegation (org_id, leads_invite, leads_hire) VALUES ($1,$2,$3)
		ON CONFLICT (org_id) DO UPDATE SET leads_invite=EXCLUDED.leads_invite, leads_hire=EXCLUDED.leads_hire, updated_at=now()`,
		org, d.LeadsInvite, d.LeadsHire)
}
