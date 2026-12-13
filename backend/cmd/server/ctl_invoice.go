package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log/slog"
	"math"

	"aiworkforce/backend/internal/config"
	"aiworkforce/backend/internal/contract"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/procurement"
)

// runCtlInvoice is how the platform's operator registers the invoices of a corporate customer (the company reads them in
// Finanzas; there is no route in the app to write them), like the contract.
//
//	server ctl invoice-add  -org ID -number F-2027-001 -issue 2027-01-31 -amount 120000.00 -tax 19200.00 \
//	    -legal-name "Acme SA de CV" [-tax-id XAXX010101000] [-address "..."] [-country MX] [-po PO-123] \
//	    [-terms-days 60] [-due 2027-04-01] [-period-from 2027-01-01 -period-to 2027-12-31] [-notes "..."]
//	server ctl invoice-paid -org ID -id inv_... [-ref "SPEI 123"]
//	server ctl invoice-void -org ID -id inv_... -reason "emitida por error"
//	server ctl invoice-list -org ID
//
// The currency, the PO number, the tax id and the payment terms come from the contract (contract-set) unless given here.
func runCtlInvoice(log *slog.Logger, cmd string, args []string) error {
	cfg := config.Load()
	fs := flag.NewFlagSet(cmd, flag.ContinueOnError)
	org := fs.String("org", cfg.App.OrgID, "organization id")
	number := fs.String("number", "", "invoice number")
	issue := fs.String("issue", "", "issue date, YYYY-MM-DD")
	due := fs.String("due", "", "due date, YYYY-MM-DD (default: issue date + payment terms)")
	amount := fs.Float64("amount", 0, "amount before tax, in the contract currency")
	tax := fs.Float64("tax", 0, "tax, in the contract currency")
	legal := fs.String("legal-name", "", "legal name of the buyer")
	taxID := fs.String("tax-id", "", "tax id of the buyer (default: the contract's)")
	addr := fs.String("address", "", "fiscal address of the buyer")
	country := fs.String("country", "", "country of the buyer")
	po := fs.String("po", "", "purchase order (default: the contract's)")
	terms := fs.Int("terms-days", 0, "payment terms in days (default: the contract's)")
	from := fs.String("period-from", "", "billed period start, YYYY-MM-DD")
	to := fs.String("period-to", "", "billed period end, YYYY-MM-DD")
	notes := fs.String("notes", "", "notes")
	id := fs.String("id", "", "invoice id (invoice-paid, invoice-void)")
	ref := fs.String("ref", "", "payment reference (invoice-paid)")
	reason := fs.String("reason", "", "why (invoice-void)")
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
	svc := &procurement.Service{Store: &procurement.PG{DB: pg}, Contracts: &contract.PG{DB: pg},
		Audit: func(ctx context.Context, org, action, entity, id string, d map[string]any) {
			_ = pg.AddAudit(ctx, org, domain.AuditLog{Actor: "ctl", Action: action, Entity: entity, EntityID: id, Details: d})
		}}
	switch cmd {
	case "invoice-add":
		inv, err := svc.Issue(ctx, *org, procurement.IssueInput{Number: *number, PONumber: *po, IssueDate: *issue, DueDate: *due, PaymentTermsDays: *terms,
			PeriodFrom: *from, PeriodTo: *to, AmountCents: toCents(*amount), TaxCents: toCents(*tax), LegalName: *legal, TaxID: *taxID,
			FiscalAddress: *addr, Country: *country, Notes: *notes}, "ctl")
		if err != nil {
			return err
		}
		fmt.Printf("ok: invoice %s (%s) total %.2f %s, due %s\n", inv.Number, inv.ID, float64(inv.TotalCents)/100, inv.Currency, inv.DueDate)
	case "invoice-paid":
		if _, err := svc.MarkPaid(ctx, *org, *id, *ref, "ctl"); err != nil {
			return err
		}
		fmt.Println("ok: invoice paid")
	case "invoice-void":
		if _, err := svc.Void(ctx, *org, *id, *reason, "ctl"); err != nil {
			return err
		}
		fmt.Println("ok: invoice cancelled")
	case "invoice-list":
		list, err := svc.Invoices(ctx, *org)
		if err != nil {
			return err
		}
		for _, i := range list {
			fmt.Printf("%s  %s  %s  %.2f %s  due %s  %s overdue=%v\n", i.ID, i.Number, i.IssueDate, float64(i.TotalCents)/100, i.Currency, i.DueDate, i.Status, i.Overdue)
		}
	}
	log.Info("invoice command", "cmd", cmd, "org", *org)
	return nil
}

func toCents(f float64) int64 { return int64(math.Round(f * 100)) }
