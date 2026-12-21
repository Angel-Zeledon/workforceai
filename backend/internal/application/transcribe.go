package application

import (
	"context"
	"errors"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// UsageTranscribe is the dictation call (POST /v1/transcribe): output-capped and recorded in the ledger like a chat call.
const UsageTranscribe domain.UsageKind = "transcribe"

// TranscribeRequest is a short audio (base64, in this request only) and the language expected. DryRun asks whether the
// department's rules allow any provider that can hear, without audio.
type TranscribeRequest struct {
	AudioB64 string `json:"audio_b64,omitempty"`
	Mime     string `json:"mime,omitempty"`
	Lang     string `json:"lang,omitempty"`
	DryRun   bool   `json:"dry_run,omitempty"`
}

// TranscribeResponse is the text and what the call cost.
type TranscribeResponse struct {
	Text      string `json:"text"`
	Available bool   `json:"available"`
	Usage     Usage  `json:"usage"`
}

// TranscribeRuntime is the runtime capability behind POST /v1/transcribe.
type TranscribeRuntime interface {
	Transcribe(ctx context.Context, in TranscribeRequest) (TranscribeResponse, error)
}

// ErrTranscribeUnavailable: the runtime cannot transcribe (not configured / an older runtime).
var ErrTranscribeUnavailable = errors.New("transcribe: the runtime cannot transcribe")

// TranscribeBlocked is a refusal by the department's data rules or the company's provider policy. Reason is one of
// zero_retention, region, no_provider, data_policy. Nothing was sent to a provider.
type TranscribeBlocked struct{ Reason string }

func (e *TranscribeBlocked) Error() string { return "transcribe: not allowed (" + e.Reason + ")" }

var transcribeBlockCodes = map[string]string{
	"zero_retention_unavailable": "zero_retention", "region_blocked": "region", "no_allowed_provider": "no_provider", FailDeptModel: "no_provider",
	"no_audio_provider": "no_provider", "data_policy_blocked": "data_policy",
}

func transcribeBlock(err error) error {
	var re *RuntimeError
	if errors.As(err, &re) {
		if r, ok := transcribeBlockCodes[strings.TrimSpace(re.Code)]; ok {
			return &TranscribeBlocked{Reason: r}
		}
	}
	return err
}

// TranscribeAvailable asks the runtime whether the department's rules (the policy rides along from ctx) leave a provider
// that can transcribe. "" = yes; otherwise the reason. An unreachable runtime counts as no provider.
func (o *Orchestrator) TranscribeAvailable(ctx context.Context) string {
	tr, ok := o.rt.(TranscribeRuntime)
	if !ok {
		return "no_provider"
	}
	_, err := tr.Transcribe(ctx, TranscribeRequest{DryRun: true})
	if err == nil {
		return ""
	}
	var b *TranscribeBlocked
	if errors.As(transcribeBlock(err), &b) {
		return b.Reason
	}
	return "no_provider"
}

// Transcribe turns the audio into text through the runtime like any other chat call: budget reserved first (an *Exceeded
// when there is no money), usage in the ledger. The caller puts the organization and the department in ctx.
func (o *Orchestrator) Transcribe(ctx context.Context, in TranscribeRequest, seconds int) (TranscribeResponse, error) {
	tr, ok := o.rt.(TranscribeRuntime)
	if !ok {
		return TranscribeResponse{}, ErrTranscribeUnavailable
	}
	res, ex := o.chatReserve(ctx, assistantID, UsageTranscribe, struct{ Seconds int }{seconds}) // the audio itself is not priced by size here
	if ex != nil {
		return TranscribeResponse{}, ex
	}
	cctx, cancel := context.WithTimeout(ctx, 4*o.chatTimeout())
	defer cancel()
	resp, err := tr.Transcribe(cctx, in)
	if err != nil {
		res.Release()
		return TranscribeResponse{}, transcribeBlock(err)
	}
	o.chatRecordUsage(ctx, assistantID, resp.Usage, res)
	return resp, nil
}
