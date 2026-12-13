package procurement

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// OrgTx runs fn in a transaction bound to one organization (RLS). postgres.Store.WithOrgTx has this shape.
type OrgTx interface {
	WithOrgTx(ctx context.Context, orgID string, fn func(tx pgx.Tx) error) error
}

// PG is the Store on Postgres (migration 1321).
type PG struct{ DB OrgTx }

var _ Store = (*PG)(nil)

const invCols = `id, number, po_number, currency, to_char(issue_date,'YYYY-MM-DD'), to_char(due_date,'YYYY-MM-DD'), payment_terms_days,
	COALESCE(to_char(period_from,'YYYY-MM-DD'),''), COALESCE(to_char(period_to,'YYYY-MM-DD'),''), amount_cents, tax_cents,
	legal_name, tax_id, fiscal_address, country, status, paid_at, payment_ref, void_reason, notes, created_by, created_at`

func scanInvoice(row pgx.Row) (Invoice, error) {
	var i Invoice
	err := row.Scan(&i.ID, &i.Number, &i.PONumber, &i.Currency, &i.IssueDate, &i.DueDate, &i.PaymentTermsDays, &i.PeriodFrom, &i.PeriodTo,
		&i.AmountCents, &i.TaxCents, &i.LegalName, &i.TaxID, &i.FiscalAddress, &i.Country, &i.Status, &i.PaidAt, &i.PaymentRef, &i.VoidReason,
		&i.Notes, &i.CreatedBy, &i.CreatedAt)
	i.TotalCents = i.AmountCents + i.TaxCents
	return i, err
}

func nullDay(s string) any {
	if s == "" {
		return nil
	}
	return s
}

func (p *PG) AddInvoice(ctx context.Context, org string, in Invoice) error {
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO org_invoices (org_id, id, number, po_number, currency, issue_date, due_date, payment_terms_days, period_from, period_to,
			amount_cents, tax_cents, legal_name, tax_id, fiscal_address, country, status, notes, created_by, created_at)
			VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17,$18,$19,$20)`,
			org, in.ID, in.Number, in.PONumber, in.Currency, in.IssueDate, in.DueDate, in.PaymentTermsDays, nullDay(in.PeriodFrom), nullDay(in.PeriodTo),
			in.AmountCents, in.TaxCents, in.LegalName, in.TaxID, in.FiscalAddress, in.Country, in.Status, in.Notes, in.CreatedBy, in.CreatedAt)
		return err
	})
	var pe *pgconn.PgError
	if errors.As(err, &pe) && pe.Code == "23505" {
		return ErrDuplicate
	}
	return err
}

func (p *PG) Invoices(ctx context.Context, org string) ([]Invoice, error) {
	out := []Invoice{}
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `SELECT `+invCols+` FROM org_invoices WHERE org_id=$1 ORDER BY issue_date DESC, created_at DESC`, org)
		if err != nil {
			return err
		}
		defer rows.Close()
		for rows.Next() {
			i, err := scanInvoice(rows)
			if err != nil {
				return err
			}
			out = append(out, i)
		}
		return rows.Err()
	})
	return out, err
}

func (p *PG) GetInvoice(ctx context.Context, org, id string) (Invoice, error) {
	var inv Invoice
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var err error
		inv, err = scanInvoice(tx.QueryRow(ctx, `SELECT `+invCols+` FROM org_invoices WHERE org_id=$1 AND id=$2`, org, id))
		return err
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return Invoice{}, ErrNotFound
	}
	return inv, err
}

func (p *PG) SetInvoiceStatus(ctx context.Context, org, id, from string, to Invoice) (bool, error) {
	moved := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		tag, err := tx.Exec(ctx, `UPDATE org_invoices SET status=$4, paid_at=$5, payment_ref=$6, void_reason=$7 WHERE org_id=$1 AND id=$2 AND status=$3`,
			org, id, from, to.Status, to.PaidAt, to.PaymentRef, to.VoidReason)
		moved = err == nil && tag.RowsAffected() == 1
		return err
	})
	return moved, err
}

func (p *PG) loadPlans(ctx context.Context, tx pgx.Tx, org string, year int) ([]Plan, error) {
	q := `SELECT fiscal_year, start_month, currency, total_cents, status, updated_by, updated_at, approved_by, approved_at FROM annual_budgets WHERE org_id=$1`
	args := []any{org}
	if year != 0 {
		q += ` AND fiscal_year=$2`
		args = append(args, year)
	}
	rows, err := tx.Query(ctx, q+` ORDER BY fiscal_year`, args...)
	if err != nil {
		return nil, err
	}
	var plans []Plan
	for rows.Next() {
		var pl Plan
		if err := rows.Scan(&pl.FiscalYear, &pl.StartMonth, &pl.Currency, &pl.TotalCents, &pl.Status, &pl.UpdatedBy, &pl.UpdatedAt, &pl.ApprovedBy, &pl.ApprovedAt); err != nil {
			rows.Close()
			return nil, err
		}
		plans = append(plans, pl)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	for i := range plans {
		lr, err := tx.Query(ctx, `SELECT department_id, annual_cents, months_cents FROM annual_budget_lines WHERE org_id=$1 AND fiscal_year=$2 ORDER BY department_id`, org, plans[i].FiscalYear)
		if err != nil {
			return nil, err
		}
		for lr.Next() {
			var l Line
			var months []int64
			if err := lr.Scan(&l.DeptID, &l.AnnualCents, &months); err != nil {
				lr.Close()
				return nil, err
			}
			copy(l.MonthsCents[:], months)
			plans[i].Lines = append(plans[i].Lines, l)
		}
		lr.Close()
		if err := lr.Err(); err != nil {
			return nil, err
		}
	}
	return plans, nil
}

func (p *PG) Plan(ctx context.Context, org string, year int) (Plan, bool, error) {
	var out []Plan
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var err error
		out, err = p.loadPlans(ctx, tx, org, year)
		return err
	})
	if err != nil || len(out) == 0 {
		return Plan{}, false, err
	}
	return out[0], true, nil
}

func (p *PG) Plans(ctx context.Context, org string) ([]Plan, error) {
	var out []Plan
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		var err error
		out, err = p.loadPlans(ctx, tx, org, 0)
		return err
	})
	return out, err
}

func (p *PG) SavePlan(ctx context.Context, org string, pl Plan, from string) (bool, error) {
	saved := false
	err := p.DB.WithOrgTx(ctx, org, func(tx pgx.Tx) error {
		at := pl.UpdatedAt
		if at.IsZero() {
			at = time.Now().UTC()
		}
		if from == "" {
			tag, err := tx.Exec(ctx, `INSERT INTO annual_budgets (org_id, fiscal_year, start_month, currency, total_cents, status, updated_by, updated_at, approved_by, approved_at)
				VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) ON CONFLICT DO NOTHING`,
				org, pl.FiscalYear, pl.StartMonth, pl.Currency, pl.TotalCents, pl.Status, pl.UpdatedBy, at, pl.ApprovedBy, pl.ApprovedAt)
			if err != nil || tag.RowsAffected() != 1 {
				return err
			}
		} else {
			tag, err := tx.Exec(ctx, `UPDATE annual_budgets SET start_month=$4, currency=$5, total_cents=$6, status=$7, updated_by=$8, updated_at=$9, approved_by=$10, approved_at=$11
				WHERE org_id=$1 AND fiscal_year=$2 AND status=$3`,
				org, pl.FiscalYear, from, pl.StartMonth, pl.Currency, pl.TotalCents, pl.Status, pl.UpdatedBy, at, pl.ApprovedBy, pl.ApprovedAt)
			if err != nil || tag.RowsAffected() != 1 {
				return err
			}
			if _, err := tx.Exec(ctx, `DELETE FROM annual_budget_lines WHERE org_id=$1 AND fiscal_year=$2`, org, pl.FiscalYear); err != nil {
				return err
			}
		}
		for _, l := range pl.Lines {
			if _, err := tx.Exec(ctx, `INSERT INTO annual_budget_lines (org_id, fiscal_year, department_id, annual_cents, months_cents) VALUES ($1,$2,$3,$4,$5)`,
				org, pl.FiscalYear, l.DeptID, l.AnnualCents, l.MonthsCents[:]); err != nil {
				return err
			}
		}
		saved = true
		return nil
	})
	return saved, err
}
