package extractions

import (
	"context"
	"errors"
	"fmt"

	"aiworkforce/backend/internal/sanitize"
)

// ErrDataPolicy is returned by a model call the department's data rules do not allow (zero retention without an
// attested provider, a region outside the allowed ones, a DLP rule that blocks the content). The file fails with the
// reason data_policy: nothing was sent.
var ErrDataPolicy = errors.New("extractions: the data rules of the department do not allow this model call")

// Hybrid reads with rules first and only asks a model when the rules do not recognise the document (any document that is
// not a usual invoice). The rules never send anything out; the model path is gated by Allowed (zero retention, region,
// kill switch) every time, so a file that needs the model fails with data_policy instead of leaking.
type Hybrid struct {
	Rules   Extractor
	Model   Extractor
	Allowed func(ctx context.Context, org, office string) string // "" = the model may be used
}

// UsesModel is false: the gate is applied per document, inside Extract, so invoices keep working under zero retention.
func (Hybrid) UsesModel() bool { return false }

// recognised says whether the rules read enough of the schema to trust them: at least two values and half of the fields.
func recognised(vals []Value, fields []FieldDef) bool {
	return len(vals) >= 2 && len(vals)*2 >= len(fields)
}

func (h Hybrid) Extract(ctx context.Context, org, office string, doc Document, fields []FieldDef) ([]Value, error) {
	var ruled []Value
	if h.Rules != nil {
		var err error
		if ruled, err = h.Rules.Extract(ctx, org, office, doc, fields); err != nil {
			return nil, err
		}
		if recognised(ruled, fields) {
			return ruled, nil
		}
	}
	if h.Model == nil {
		return ruled, nil
	}
	if h.Allowed != nil && h.Allowed(ctx, org, office) != "" {
		if len(ruled) > 0 { // what the rules did read still goes to review; nothing is sent out
			return ruled, nil
		}
		return nil, ErrDataPolicy
	}
	vals, err := h.Model.Extract(ctx, org, office, doc, fields)
	if err != nil {
		if errors.Is(err, ErrDataPolicy) {
			return nil, err
		}
		if len(ruled) > 0 {
			return ruled, nil
		}
		return nil, err
	}
	return vals, nil
}

// RuntimeFn reads the values of a schema out of the pages of a document through the platform's runtime (the same
// provider policy, budget and usage accounting as every model call). It returns ErrDataPolicy when the department's data
// rules do not allow the call.
type RuntimeFn func(ctx context.Context, org, office string, fields []FieldDef, pages []string) ([]Value, error)

// RuntimeReader is the model reader of production: it asks the runtime (POST /v1/extract). The pages are capped and
// sanitized here; the runtime treats them as data; whatever comes back is checked by Assess (quote in the page, type).
type RuntimeReader struct{ Call RuntimeFn }

func (RuntimeReader) UsesModel() bool { return true }

func (r RuntimeReader) Extract(ctx context.Context, org, office string, doc Document, fields []FieldDef) ([]Value, error) {
	if r.Call == nil {
		return nil, fmt.Errorf("no model")
	}
	pages := make([]string, 0, len(doc.Pages))
	for _, p := range doc.Pages {
		o := sanitize.Sanitize(p, sanitize.Options{Profile: sanitize.DefaultProfile, MaxChars: MaxFileChars})
		pages = append(pages, o.Text)
	}
	vals, err := r.Call(ctx, org, office, fields, pages)
	if err != nil {
		return nil, err
	}
	allowed := map[string]bool{}
	for _, f := range fields {
		allowed[f.Key] = true
	}
	out := vals[:0:0]
	for _, v := range vals {
		if allowed[v.Key] { // a key the schema does not have is dropped, whatever the model says
			if v.Confidence < 0 || v.Confidence > 1 {
				v.Confidence = 0
			}
			out = append(out, v)
		}
	}
	return out, nil
}
