package budgetcaps

import (
	"context"
	"errors"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/domain"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PgStore is the Store on Postgres (migrations 1060 and 1061).
type PgStore struct{ DB OrgTx }

var _ Store = (*PgStore)(nil)

func (p *PgStore) Load(ctx context.Context, org string) (Snapshot, error) {
	sn := Snapshot{Modes: map[string]domain.CapMode{}, Extras: map[string]float64{}, Alerts: map[string][]int{}, Period: domain.BudgetPeriod{Kind: domain.PeriodMonthly, StartMonth: 1}}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT scope, scope_id, mode, alert_pcts FROM budget_cap_modes WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		for rows.Next() {
			var sc, id, mode string
			var pcts []int32
			if err := rows.Scan(&sc, &id, &mode, &pcts); err != nil {
				rows.Close()
				return err
			}
			sn.Modes[modeKey(domain.BudgetScope(sc), id)] = domain.CapMode(mode)
			if len(pcts) > 0 {
				l := make([]int, len(pcts))
				for i, v := range pcts {
					l[i] = int(v)
				}
				sn.Alerts[modeKey(domain.BudgetScope(sc), id)] = l
			}
		}
		rows.Close()
		if err := rows.Err(); err != nil {
			return err
		}
		var kind string
		var start int
		switch e := tx.QueryRow(ctx, `SELECT kind, start_month FROM budget_period_settings WHERE org_id=$1`, org).Scan(&kind, &start); {
		case e == nil:
			sn.Period = domain.BudgetPeriod{Kind: domain.BudgetPeriodKind(kind), StartMonth: start}
		case !errors.Is(e, pgx.ErrNoRows):
			return e
		}
		er, err := tx.Query(ctx, `SELECT scope, scope_id, period_start, sum(extra_usd) FROM budget_overage_requests
			WHERE org_id=$1 AND status='approved' GROUP BY scope, scope_id, period_start`, org)
		if err != nil {
			return err
		}
		defer er.Close()
		for er.Next() {
			var o Overage
			var sum float64
			var sc string
			if err := er.Scan(&sc, &o.ScopeID, &o.PeriodStart, &sum); err != nil {
				return err
			}
			sn.Extras[extraKey(domain.BudgetScope(sc), o.ScopeID, o.PeriodStart)] += sum
		}
		return er.Err()
	})
	return sn, err
}

func (p *PgStore) SetMode(ctx context.Context, org string, scope domain.BudgetScope, id string, mode domain.CapMode, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO budget_cap_modes (org_id, scope, scope_id, mode, updated_by, updated_at) VALUES ($1,$2,$3,$4,$5,now())
			ON CONFLICT (org_id, scope, scope_id) DO UPDATE SET mode=EXCLUDED.mode, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, string(scope), id, string(mode), by)
		return err
	})
}

func (p *PgStore) SetAlerts(ctx context.Context, org string, scope domain.BudgetScope, id string, pcts []int, by string) error {
	l := make([]int32, len(pcts))
	for i, v := range pcts {
		l[i] = int32(v)
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO budget_cap_modes (org_id, scope, scope_id, mode, alert_pcts, updated_by, updated_at) VALUES ($1,$2,$3,'approve',$4,$5,now())
			ON CONFLICT (org_id, scope, scope_id) DO UPDATE SET alert_pcts=EXCLUDED.alert_pcts, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, string(scope), id, l, by)
		return err
	})
}

// ClaimAlert inserts the notice into the ledger: exactly one of the instances that race for the same key gets true.
func (p *PgStore) ClaimAlert(ctx context.Context, org, key string) (bool, error) {
	var first bool
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO budget_alerts_sent (org_id, alert_key) VALUES ($1,$2) ON CONFLICT (org_id, alert_key) DO NOTHING`, org, key)
		first = err == nil && tag.RowsAffected() == 1
		return err
	})
	return first, err
}

func (p *PgStore) SetPeriod(ctx context.Context, org string, per domain.BudgetPeriod, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO budget_period_settings (org_id, kind, start_month, updated_by, updated_at) VALUES ($1,$2,$3,$4,now())
			ON CONFLICT (org_id) DO UPDATE SET kind=EXCLUDED.kind, start_month=EXCLUDED.start_month, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, string(per.Kind), per.StartMonth, by)
		return err
	})
}

const ovCols = `id, scope, scope_id, label, office_id, agent_id, period_start, cap_usd, spent_usd, needed_usd, suggested_usd, extra_usd, status, resolved_by, created_at, resolved_at`

func scanOv(row pgx.Row) (Overage, error) {
	var o Overage
	var sc string
	err := row.Scan(&o.ID, &sc, &o.ScopeID, &o.Label, &o.OfficeID, &o.AgentID, &o.PeriodStart, &o.CapUSD, &o.SpentUSD, &o.NeededUSD, &o.SuggestedUSD,
		&o.ExtraUSD, &o.Status, &o.ResolvedBy, &o.CreatedAt, &o.ResolvedAt)
	o.Scope = domain.BudgetScope(sc)
	return o, err
}

func (p *PgStore) CreateOverage(ctx context.Context, org string, o Overage) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO budget_overage_requests (id, org_id, scope, scope_id, label, office_id, agent_id, period_start, cap_usd, spent_usd,
			needed_usd, suggested_usd, status, created_at) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)`,
			o.ID, org, string(o.Scope), o.ScopeID, o.Label, o.OfficeID, o.AgentID, o.PeriodStart, o.CapUSD, o.SpentUSD, o.NeededUSD, o.SuggestedUSD, o.Status, o.CreatedAt)
		return err
	})
}

func (p *PgStore) GetOverage(ctx context.Context, org, id string) (Overage, error) {
	var o Overage
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var e error
		o, e = scanOv(tx.QueryRow(ctx, `SELECT `+ovCols+` FROM budget_overage_requests WHERE org_id=$1 AND id=$2`, org, id))
		return e
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Overage{}, ErrNotFound
	}
	return o, err
}

func (p *PgStore) ListOverages(ctx context.Context, org, status string) ([]Overage, error) {
	var out []Overage
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+ovCols+` FROM budget_overage_requests WHERE org_id=$1 AND ($2='' OR status=$2) ORDER BY created_at`, org, status)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			o, e := scanOv(rows)
			if e != nil {
				return e
			}
			out = append(out, o)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PgStore) UpdateOverage(ctx context.Context, org string, o Overage) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `UPDATE budget_overage_requests SET status=$3, extra_usd=$4, resolved_by=$5, resolved_at=$6 WHERE org_id=$1 AND id=$2`,
			org, o.ID, o.Status, o.ExtraUSD, o.ResolvedBy, o.ResolvedAt)
		return err
	})
}
