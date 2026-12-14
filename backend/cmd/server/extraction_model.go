package main

import (
	"context"
	"errors"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/extractions"
)

// extractionReader builds the reader of the watched folders: rules first (invoices never leave the platform); any other
// document goes to the platform's runtime (POST /v1/extract), which applies the same policy as every model call: the
// company's own keys, allowed providers, model tiers, region, zero retention, personal-data masking and the department's
// DLP rules, plus the budget and usage accounting (Orchestrator.Extract). A refusal of those rules becomes data_policy on
// the file; nothing is sent. The only check made here is the company's kill switch / read-only mode.
func extractionReader(orch *application.Orchestrator, cw connWiring) extractions.Extractor {
	if orch == nil {
		return extractions.InvoiceReader{}
	}
	paused := func(ctx context.Context, org, _ string) string {
		if cw.ctl == nil {
			return ""
		}
		s, err := cw.ctl.State(ctx, org)
		if err != nil || s.KillSwitchLevel != "" && s.KillSwitchLevel != controls.LevelNone || s.Mode == controls.ModeReadOnly {
			return "paused"
		}
		return ""
	}
	call := func(ctx context.Context, org, office string, fields []extractions.FieldDef, pages []string) ([]extractions.Value, error) {
		in := application.ExtractRequest{Pages: pages, Fields: make([]application.ExtractField, 0, len(fields))}
		for _, f := range fields {
			in.Fields = append(in.Fields, application.ExtractField{Key: f.Key, Type: f.Type, Label: f.Label, Hint: f.Hint})
		}
		// the policy of the department travels from the context (organization and department of the file)
		ctx = application.WithOrg(ctx, org)
		ctx = application.WithRequestOffice(application.WithoutRequestOffice(ctx), officeOrEmpty(office))
		out, err := orch.Extract(ctx, in)
		if errors.Is(err, application.ErrExtractBlocked) {
			return nil, extractions.ErrDataPolicy
		}
		if err != nil {
			return nil, err
		}
		vals := make([]extractions.Value, 0, len(out.Values))
		for _, v := range out.Values {
			vals = append(vals, extractions.Value{Key: v.Key, Value: v.Value, Confidence: v.Confidence, Page: v.Page, Quote: v.Quote})
		}
		return vals, nil
	}
	return extractions.Hybrid{Rules: extractions.InvoiceReader{}, Model: extractions.RuntimeReader{Call: call}, Allowed: paused}
}
