package chargeback

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1140).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)

func (p *PG) Centres(ctx context.Context, org string) (map[string]Centre, error) {
	out := map[string]Centre{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT department_id, code, gl_account FROM chargeback_centres WHERE org_id=$1`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var c Centre
			if err := rows.Scan(&c.DepartmentID, &c.Code, &c.GLAccount); err != nil {
				return err
			}
			out[c.DepartmentID] = c
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) PutCentre(ctx context.Context, org string, c Centre, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		if c.Code == "" {
			_, err := tx.Exec(ctx, `DELETE FROM chargeback_centres WHERE org_id=$1 AND department_id=$2`, org, c.DepartmentID)
			return err
		}
		_, err := tx.Exec(ctx, `INSERT INTO chargeback_centres (org_id, department_id, code, gl_account, updated_by) VALUES ($1,$2,$3,$4,$5)
			ON CONFLICT (org_id, department_id) DO UPDATE SET code=EXCLUDED.code, gl_account=EXCLUDED.gl_account,
				updated_by=EXCLUDED.updated_by, updated_at=now()`, org, c.DepartmentID, c.Code, c.GLAccount, by)
		return err
	})
}

func (p *PG) Rule(ctx context.Context, org string) (SharedRule, error) {
	rule := RuleNone
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var s string
		switch err := tx.QueryRow(ctx, `SELECT shared_rule FROM chargeback_settings WHERE org_id=$1`, org).Scan(&s); {
		case err == nil:
			rule = SharedRule(s)
		case !errors.Is(err, pgx.ErrNoRows):
			return err
		}
		return nil
	})
	return rule, err
}

func (p *PG) PutRule(ctx context.Context, org string, r SharedRule, by string) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO chargeback_settings (org_id, shared_rule, updated_by) VALUES ($1,$2,$3)
			ON CONFLICT (org_id) DO UPDATE SET shared_rule=EXCLUDED.shared_rule, updated_by=EXCLUDED.updated_by, updated_at=now()`,
			org, string(r), by)
		return err
	})
}

func (p *PG) Closed(ctx context.Context, org, period string) (Report, bool, error) {
	var r Report
	found := true
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var b []byte
		err := tx.QueryRow(ctx, `SELECT snapshot, rate FROM chargeback_periods WHERE org_id=$1 AND period=$2`, org, period).Scan(&b, &r.Rate)
		if errors.Is(err, pgx.ErrNoRows) {
			found = false
			return nil
		}
		if err != nil {
			return err
		}
		rate := r.Rate
		if err := json.Unmarshal(b, &r); err != nil {
			return err
		}
		r.Rate = rate
		return nil
	})
	return r, found, err
}

func (p *PG) ClosedPeriods(ctx context.Context, org string) ([]Report, error) {
	out := []Report{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT period, currency, total, closed_by, closed_at FROM chargeback_periods WHERE org_id=$1 ORDER BY period`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			r := Report{Status: StatusClosed}
			var at time.Time
			if err := rows.Scan(&r.Period, &r.Currency, &r.Total, &r.ClosedBy, &at); err != nil {
				return err
			}
			r.ClosedAt = &at
			out = append(out, r)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) Close(ctx context.Context, org string, r Report, by string, e LogEntry) error {
	b, err := json.Marshal(r)
	if err != nil {
		return err
	}
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `INSERT INTO chargeback_periods (org_id, period, currency, total, snapshot, closed_by, closed_at, rate)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8) ON CONFLICT (org_id, period) DO NOTHING`, org, r.Period, r.Currency, r.Total, b, by, e.At, r.Rate)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return ErrAlreadyClosed
		}
		return addLog(ctx, tx, org, e)
	})
}

func (p *PG) Reopen(ctx context.Context, org, period string, e LogEntry) error {
	return p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `DELETE FROM chargeback_periods WHERE org_id=$1 AND period=$2`, org, period)
		if err != nil {
			return err
		}
		if tag.RowsAffected() == 0 {
			return ErrNotClosed
		}
		return addLog(ctx, tx, org, e)
	})
}

func addLog(ctx context.Context, tx pgx.Tx, org string, e LogEntry) error {
	_, err := tx.Exec(ctx, `INSERT INTO chargeback_log (id, org_id, period, action, actor, reason, total, currency, ts) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9)`,
		e.ID, org, e.Period, e.Action, e.Actor, e.Reason, e.Total, e.Currency, e.At)
	return err
}

func (p *PG) Log(ctx context.Context, org string) ([]LogEntry, error) {
	out := []LogEntry{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT id, period, action, actor, reason, total, currency, ts FROM chargeback_log WHERE org_id=$1 ORDER BY ts DESC, id LIMIT 200`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			var e LogEntry
			if err := rows.Scan(&e.ID, &e.Period, &e.Action, &e.Actor, &e.Reason, &e.Total, &e.Currency, &e.At); err != nil {
				return err
			}
			out = append(out, e)
		}
		return rows.Err()
	})
	return out, err
}

// UsageSQL reads the ledger of a period straight from usage_entries (a Source helper).
func UsageSQL(ctx context.Context, db OrgTx, org string, from, to time.Time) ([]Use, error) {
	out := []Use{}
	err := db.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT u.agent_id, COALESCE(u.office_id,''), u.cost_usd, COALESCE(u.request_id,'') FROM usage_entries u WHERE u.org_id=$1 AND u.ts >= $2 AND u.ts < $3 AND u.cost_usd > 0 AND NOT EXISTS (SELECT 1 FROM requests r WHERE r.org_id = u.org_id AND r.id = u.request_id AND r.practice)`, org, from, to)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			u := Use{Class: KindAgents}
			if err := rows.Scan(&u.AgentID, &u.OfficeID, &u.CostUSD, &u.RequestID); err != nil {
				return err
			}
			out = append(out, u)
		}
		return rows.Err()
	})
	return out, err
}
