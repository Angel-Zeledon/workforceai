package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"time"

	"github.com/jackc/pgx/v5"

	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/policy"
)

// runCtlContract is how the platform's operator sets the Corporativo plan of an organization (there is no route in the
// app for it: the company only reads its contract). It writes the plan, the limits (org_limits) and the contract data
// (org_contracts) in one go and records an audit entry in the organization's chain.
//
//	server ctl contract-set -org ID -seats 500 -agents 300 -departments 40 -concurrency 60 \
//	    -pool-annual 120000 -currency USD -rate 2.5 -overage bill_excess|warn_and_approve \
//	    -term-start 2027-01-01 -term-end 2027-12-31 -billing-contact "Ana Pérez" -po PO-123 \
//	    -invoice-email facturas@empresa.com -tax-id XAXX010101000 -terms-days 60
//	server ctl contract-show -org ID
//
// -rate is how many units of the contract's currency one USD of the model's cost is worth for the customer; it never
// leaves the platform. A limit left at 0 means no limit (the Corporativo plan has none of its own).
func runCtlContract(log *slog.Logger, cmd string, args []string) error {
	cfg := config.Load()
	fs := flag.NewFlagSet(cmd, flag.ContinueOnError)
	org := fs.String("org", cfg.App.OrgID, "organization id")
	seats := fs.Int("seats", 0, "people (members plus pending invitations); 0 = no limit")
	agents := fs.Int("agents", 0, "agents; 0 = no limit")
	depts := fs.Int("departments", 0, "departments; 0 = no limit")
	conc := fs.Int("concurrency", 0, "agent runs at the same time; 0 = no limit")
	poolM := fs.Float64("pool-monthly", 0, "AI pool per month, in the contract currency")
	poolA := fs.Float64("pool-annual", 0, "AI pool per contract year, in the contract currency (wins over the monthly one)")
	currency := fs.String("currency", "USD", "contract currency")
	rate := fs.Float64("rate", 1, "contract currency per 1 USD of the model's cost")
	overage := fs.String("overage", contract.RuleBillExcess, "bill_excess (se factura el excedente) or warn_and_approve (se avisa y se pide aprobación)")
	start := fs.String("term-start", "", "term start, YYYY-MM-DD")
	end := fs.String("term-end", "", "term end, YYYY-MM-DD")
	contact := fs.String("billing-contact", "", "billing contact")
	po := fs.String("po", "", "purchase order number")
	invoice := fs.String("invoice-email", "", "e-mail invoices go to")
	tax := fs.String("tax-id", "", "tax id of the buyer")
	terms := fs.Int("terms-days", 30, "payment terms in days")
	if err := fs.Parse(args); err != nil {
		return err
	}
	if cfg.DatabaseURL == "" {
		return errors.New("DATABASE_URL is required")
	}
	ctx := context.Background()
	pg, err := postgres.Open(ctx, postgres.Options{URL: cfg.DatabaseURL, MigrateURL: cfg.MigrateURL, AppRole: cfg.DBAppRole})
	if err != nil {
		return err
	}
	defer pg.Close()
	st := &contract.PG{DB: pg}
	if cmd == "contract-show" {
		c, ok, err := st.GetContract(ctx, *org)
		if err != nil {
			return err
		}
		if !ok {
			fmt.Println("organization", *org, "has no contract")
			return nil
		}
		l, _, _ := st.GetLimits(ctx, *org)
		fmt.Printf("contract %+v\nlimits %+v\n", c, l)
		return nil
	}
	c := contract.Contract{OrgID: *org, Currency: *currency, RatePerCostUSD: *rate, OverageRule: *overage, BillingContact: *contact,
		PONumber: *po, InvoiceEmail: *invoice, TaxID: *tax, PaymentTermsDays: *terms, UpdatedBy: "ctl"}
	if c.TermStart, err = parseDay(*start); err != nil {
		return err
	}
	if c.TermEnd, err = parseDay(*end); err != nil {
		return err
	}
	if err := c.Validate(); err != nil {
		return err
	}
	l := policy.OrgLimits{Seats: *seats, Agents: *agents, Departments: *depts, Concurrency: *conc, PoolMonthly: *poolM, PoolAnnual: *poolA}
	if l.Seats < 0 || l.Agents < 0 || l.Departments < 0 || l.Concurrency < 0 || l.PoolMonthly < 0 || l.PoolAnnual < 0 {
		return errors.New("limits cannot be negative")
	}
	if err := st.PutLimits(ctx, *org, l, "ctl"); err != nil {
		return err
	}
	if err := st.PutContract(ctx, c); err != nil {
		return err
	}
	if err := pg.WithOrgTx(ctx, *org, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, `INSERT INTO org_plans (org_id, plan, cap_usd, updated_by) VALUES ($1,$2,0,'ctl')
			ON CONFLICT (org_id) DO UPDATE SET plan=EXCLUDED.plan, cap_usd=0, updated_by='ctl', updated_at=now()`, *org, policy.PlanCorporate)
		return err
	}); err != nil {
		return err
	}
	if err := pg.AddAudit(ctx, *org, domain.AuditLog{Actor: "ctl", Action: "contract.set", Entity: "contract", EntityID: *org,
		Details: map[string]any{"plan": policy.PlanCorporate, "limits": l, "currency": c.Currency, "overage_rule": c.OverageRule,
			"po_number": c.PONumber, "term_start": *start, "term_end": *end}}); err != nil {
		return err
	}
	log.Info("contract set", "org", *org)
	fmt.Printf("ok: organization %s is now on the Corporativo plan\n", *org)
	return nil
}

func parseDay(s string) (*time.Time, error) {
	if s == "" {
		return nil, nil
	}
	t, err := time.Parse("2006-01-02", s)
	if err != nil {
		return nil, fmt.Errorf("date %q must be YYYY-MM-DD", s)
	}
	return &t, nil
}
