package extractions

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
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

// GeminiText is a text Completer over the Gemini generateContent endpoint (the company's provider by default).
// BaseURL is replaceable for tests. Output is bounded; the call is never logged with its content.
type GeminiText struct {
	Key     string
	Model   string
	BaseURL string
	Client  *http.Client
}

// Provider is the name the data rules know this provider by.
func (GeminiText) Provider() string { return "gemini" }

// Complete sends system + user and returns the model's text.
func (g GeminiText) Complete(ctx context.Context, _, _, system, user string) (string, error) {
	base := g.BaseURL
	if base == "" {
		base = "https://generativelanguage.googleapis.com"
	}
	model := g.Model
	if model == "" {
		model = "gemini-3.6-flash"
	}
	cl := g.Client
	if cl == nil {
		cl = &http.Client{Timeout: 60 * time.Second}
	}
	body, _ := json.Marshal(map[string]any{
		"systemInstruction": map[string]any{"parts": []any{map[string]any{"text": system}}},
		"contents":          []any{map[string]any{"role": "user", "parts": []any{map[string]any{"text": user}}}},
		"generationConfig":  map[string]any{"temperature": 0, "responseMimeType": "application/json", "maxOutputTokens": 4096},
	})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, fmt.Sprintf("%s/v1beta/models/%s:generateContent", base, model), bytes.NewReader(body))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("x-goog-api-key", g.Key)
	resp, err := cl.Do(req)
	if err != nil {
		return "", fmt.Errorf("the model is unavailable")
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("the model refused the call")
	}
	var out struct {
		Candidates []struct {
			Content struct {
				Parts []struct {
					Text string `json:"text"`
				} `json:"parts"`
			} `json:"content"`
		} `json:"candidates"`
	}
	if json.Unmarshal(raw, &out) != nil || len(out.Candidates) == 0 {
		return "", fmt.Errorf("unreadable answer")
	}
	var sb strings.Builder
	for _, p := range out.Candidates[0].Content.Parts {
		sb.WriteString(p.Text)
	}
	return sb.String(), nil
}
