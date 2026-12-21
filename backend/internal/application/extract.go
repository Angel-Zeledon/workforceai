package application

import (
	"context"
	"errors"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// UsageExtract is the field-extraction call of the watched folders (POST /v1/extract): output-capped like the runtime's
// cost_control.py and recorded in the ledger as a chat-sized call.
const UsageExtract domain.UsageKind = "extract"

// ExtractField is one field of the schema the runtime must read.
type ExtractField struct {
	Key   string `json:"key"`
	Type  string `json:"type"`
	Label string `json:"label"`
	Hint  string `json:"hint,omitempty"`
}

// ExtractRequest is a document (its pages' text) and the schema to read out of it. The runtime treats the document as
// data; the provider policy (own keys, allowed providers, region, zero retention, masking, DLP) rides along from the
// context like any other call.
type ExtractRequest struct {
	Fields []ExtractField `json:"fields"`
	Pages  []string       `json:"pages"`
	Locale string         `json:"locale,omitempty"`
}

// ExtractedValue is one value with the quote it comes from.
type ExtractedValue struct {
	Key        string  `json:"key"`
	Value      string  `json:"value"`
	Confidence float64 `json:"confidence"`
	Page       int     `json:"page"`
	Quote      string  `json:"quote"`
}

// ExtractResponse is the values and what the call cost.
type ExtractResponse struct {
	Values []ExtractedValue `json:"values"`
	Usage  Usage            `json:"usage"`
}

// ExtractRuntime is the runtime capability behind POST /v1/extract.
type ExtractRuntime interface {
	Extract(ctx context.Context, in ExtractRequest) (ExtractResponse, error)
}

// ErrExtractUnavailable: the runtime cannot extract (not configured).
var ErrExtractUnavailable = errors.New("extract: the runtime cannot read documents")

// ErrExtractBlocked: the department's data rules (zero retention, region, allowed providers, DLP) or the company's own
// key policy do not allow the call. Nothing was sent to a model.
var ErrExtractBlocked = errors.New("extract: the data rules do not allow this call")

var extractBlockCodes = map[string]bool{
	"zero_retention_unavailable": true, "region_blocked": true, "no_allowed_provider": true, FailDeptModel: true, "data_policy_blocked": true,
}

// Extract reads the schema's values out of a document through the active LLM like any other chat call: the budget is
// reserved first (an *Exceeded error when there is no money) and the usage goes to the ledger. The caller puts the
// organization and the department in ctx (WithOrg, WithRequestOffice): the runtime policy is built from them.
func (o *Orchestrator) Extract(ctx context.Context, in ExtractRequest) (ExtractResponse, error) {
	er, ok := o.rt.(ExtractRuntime)
	if !ok {
		return ExtractResponse{}, ErrExtractUnavailable
	}
	res, ex := o.chatReserve(ctx, assistantID, UsageExtract, in)
	if ex != nil {
		return ExtractResponse{}, ex
	}
	cctx, cancel := context.WithTimeout(ctx, 4*o.chatTimeout())
	defer cancel()
	resp, err := er.Extract(cctx, in)
	if err != nil {
		res.Release()
		var re *RuntimeError
		if errors.As(err, &re) && extractBlockCodes[strings.TrimSpace(re.Code)] {
			return ExtractResponse{}, ErrExtractBlocked
		}
		return ExtractResponse{}, err
	}
	o.chatRecordUsage(ctx, assistantID, resp.Usage, res)
	return resp, nil
}
