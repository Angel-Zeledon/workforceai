package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/dataguard"
)

// Zero retention and residency settings (migration 1280).

type dataGuard struct{ s *Store }

// DataGuard adapts the Store to dataguard.Store.
func (s *Store) DataGuard() dataguard.Store { return dataGuard{s} }

func scanGuardOrg(r scanner) (dataguard.OrgSettings, error) {
	var v dataguard.OrgSettings
	var att, allowed, regions []byte
	var at time.Time
	var attAt *time.Time
	if err := r.Scan(&v.ZeroRetention, &att, &v.ZDRAttestedBy, &attAt, &v.HomeRegion, &allowed, &regions, &v.UpdatedBy, &at); err != nil {
		return v, err
	}
	_ = json.Unmarshal(att, &v.ZDRAttested)
	_ = json.Unmarshal(allowed, &v.AllowedRegions)
	_ = json.Unmarshal(regions, &v.ProviderRegions)
	if v.ZDRAttested == nil {
		v.ZDRAttested = []string{}
	}
	if v.AllowedRegions == nil {
		v.AllowedRegions = []string{}
	}
	if v.ProviderRegions == nil {
		v.ProviderRegions = map[string]string{}
	}
	if attAt != nil {
		u := attAt.UTC()
		v.ZDRAttestedAt = &u
	}
	u := at.UTC()
	v.UpdatedAt = &u
	return v, nil
}

func (p dataGuard) Org(ctx context.Context, org string) (dataguard.OrgSettings, bool, error) {
	v, err := one(ctx, p.s, org, scanGuardOrg, `SELECT zero_retention, zdr_attested, zdr_attested_by, zdr_attested_at, home_region,
		allowed_regions, provider_regions, updated_by, updated_at FROM org_data_guard WHERE org_id=$1`, org)
	if errors.Is(err, pgx.ErrNoRows) {
		return dataguard.OrgSettings{}, false, nil
	}
	return v, err == nil, err
}

func (p dataGuard) PutOrg(ctx context.Context, org string, v dataguard.OrgSettings) error {
	when := time.Now().UTC()
	if v.UpdatedAt != nil {
		when = *v.UpdatedAt
	}
	return p.s.exec(ctx, org, `INSERT INTO org_data_guard (org_id, zero_retention, zdr_attested, zdr_attested_by, zdr_attested_at,
			home_region, allowed_regions, provider_regions, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
		ON CONFLICT (org_id) DO UPDATE SET zero_retention=EXCLUDED.zero_retention, zdr_attested=EXCLUDED.zdr_attested,
			zdr_attested_by=EXCLUDED.zdr_attested_by, zdr_attested_at=EXCLUDED.zdr_attested_at, home_region=EXCLUDED.home_region,
			allowed_regions=EXCLUDED.allowed_regions, provider_regions=EXCLUDED.provider_regions,
			updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		org, v.ZeroRetention, jb(v.ZDRAttested), v.ZDRAttestedBy, v.ZDRAttestedAt, v.HomeRegion, jb(v.AllowedRegions),
		jb(v.ProviderRegions), v.UpdatedBy, when)
}

func scanGuardOffice(r scanner) (dataguard.OfficeRule, error) {
	var v dataguard.OfficeRule
	err := r.Scan(&v.OfficeID, &v.ZeroRetention, &v.UpdatedBy, &v.UpdatedAt)
	v.UpdatedAt = v.UpdatedAt.UTC()
	return v, err
}

func (p dataGuard) Office(ctx context.Context, org, office string) (dataguard.OfficeRule, bool, error) {
	v, err := one(ctx, p.s, org, scanGuardOffice, `SELECT office_id, required, updated_by, updated_at FROM office_zero_retention
		WHERE org_id=$1 AND office_id=$2`, org, office)
	if errors.Is(err, pgx.ErrNoRows) {
		return dataguard.OfficeRule{}, false, nil
	}
	return v, err == nil, err
}

func (p dataGuard) PutOffice(ctx context.Context, org string, v dataguard.OfficeRule) error {
	return p.s.exec(ctx, org, `INSERT INTO office_zero_retention (org_id, office_id, required, updated_by, updated_at)
		VALUES ($1,$2,$3,$4,$5)
		ON CONFLICT (org_id, office_id) DO UPDATE SET required=EXCLUDED.required, updated_by=EXCLUDED.updated_by, updated_at=EXCLUDED.updated_at`,
		org, v.OfficeID, v.ZeroRetention, v.UpdatedBy, v.UpdatedAt)
}

func (p dataGuard) Offices(ctx context.Context, org string) ([]dataguard.OfficeRule, error) {
	return many(ctx, p.s, org, scanGuardOffice, `SELECT office_id, required, updated_by, updated_at FROM office_zero_retention
		WHERE org_id=$1 ORDER BY office_id`, org)
}
