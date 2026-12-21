package application

import (
	"context"
	"errors"
	"strings"

	"aiworkforce/backend/internal/domain"
)

// Voice mode: spoken answers (POST /v1/speak) and the interface assistant (POST /v1/assist-plan). Both go through the
// runtime like every model call: the department's provider policy, the budget reserved first, the usage in the ledger.

// UsageSpeak is text to speech; UsageAssist is the interface assistant's planning call.
const (
	UsageSpeak  domain.UsageKind = "speak"
	UsageAssist domain.UsageKind = "assist"
)

// SpeakRequest is a short text to read aloud. DryRun asks whether the department's rules allow any speech provider.
type SpeakRequest struct {
	Text   string `json:"text,omitempty"`
	Lang   string `json:"lang,omitempty"`
	Voice  string `json:"voice,omitempty"`
	DryRun bool   `json:"dry_run,omitempty"`
}

// SpeakResponse is the audio (base64) and what the call cost.
type SpeakResponse struct {
	AudioB64  string `json:"audio_b64,omitempty"`
	Mime      string `json:"mime,omitempty"`
	Available bool   `json:"available"`
	Usage     Usage  `json:"usage"`
}

// SpeakRuntime is the runtime capability behind POST /v1/speak.
type SpeakRuntime interface {
	Speak(ctx context.Context, in SpeakRequest) (SpeakResponse, error)
}

// AssistPlanRequest is the utterance and what the screen offers (already narrowed to what the person may use).
type AssistPlanRequest struct {
	Utterance string           `json:"utterance"`
	Route     string           `json:"route,omitempty"`
	Targets   []map[string]any `json:"targets"`
	Form      map[string]any   `json:"form,omitempty"`
	Locale    string           `json:"locale,omitempty"`
}

// AssistPlanResponse is the model's proposal (untrusted: the caller validates every step).
type AssistPlanResponse struct {
	Steps   []map[string]any `json:"steps"`
	Summary string           `json:"summary"`
	Usage   Usage            `json:"usage"`
}

// AssistRuntime is the runtime capability behind POST /v1/assist-plan.
type AssistRuntime interface {
	AssistPlan(ctx context.Context, in AssistPlanRequest) (AssistPlanResponse, error)
}

// ErrVoiceUnavailable: the runtime cannot do it (an older runtime).
var ErrVoiceUnavailable = errors.New("voice: the runtime cannot do that")

// SpeakBlocked is a refusal of the department's rules or the company's provider policy; nothing was sent.
type SpeakBlocked struct{ Reason string }

func (e *SpeakBlocked) Error() string { return "speak: not allowed (" + e.Reason + ")" }

var speakBlockCodes = map[string]string{
	"zero_retention_unavailable": "zero_retention", "region_blocked": "region", "no_allowed_provider": "no_provider", FailDeptModel: "no_provider",
	"no_speech_provider": "no_provider", "data_policy_blocked": "data_policy",
}

func speakBlock(err error) error {
	var re *RuntimeError
	if errors.As(err, &re) {
		if r, ok := speakBlockCodes[strings.TrimSpace(re.Code)]; ok {
			return &SpeakBlocked{Reason: r}
		}
	}
	return err
}

// SpeakAvailable asks the runtime whether the department's rules leave a provider that can speak ("" = yes).
func (o *Orchestrator) SpeakAvailable(ctx context.Context) string {
	sr, ok := o.rt.(SpeakRuntime)
	if !ok {
		return "no_provider"
	}
	_, err := sr.Speak(ctx, SpeakRequest{DryRun: true})
	if err == nil {
		return ""
	}
	var b *SpeakBlocked
	if errors.As(speakBlock(err), &b) {
		return b.Reason
	}
	return "no_provider"
}

// Speak reads a text aloud through the runtime. Budget first (an *Exceeded when there is no money).
func (o *Orchestrator) Speak(ctx context.Context, in SpeakRequest) (SpeakResponse, error) {
	sr, ok := o.rt.(SpeakRuntime)
	if !ok {
		return SpeakResponse{}, ErrVoiceUnavailable
	}
	res, ex := o.chatReserve(ctx, assistantID, UsageSpeak, in)
	if ex != nil {
		return SpeakResponse{}, ex
	}
	cctx, cancel := context.WithTimeout(ctx, 3*o.chatTimeout())
	defer cancel()
	resp, err := sr.Speak(cctx, in)
	if err != nil {
		res.Release()
		return SpeakResponse{}, speakBlock(err)
	}
	o.chatRecordUsage(ctx, assistantID, resp.Usage, res)
	return resp, nil
}

// AssistPlan asks the company's model for the steps of an interface plan. Budget first; an *Exceeded or any error means
// «no model plan»: the caller falls back to its rules.
func (o *Orchestrator) AssistPlan(ctx context.Context, in AssistPlanRequest) (AssistPlanResponse, error) {
	ar, ok := o.rt.(AssistRuntime)
	if !ok {
		return AssistPlanResponse{}, ErrVoiceUnavailable
	}
	res, ex := o.chatReserve(ctx, assistantID, UsageAssist, in)
	if ex != nil {
		return AssistPlanResponse{}, ex
	}
	cctx, cancel := context.WithTimeout(ctx, o.chatTimeout())
	defer cancel()
	resp, err := ar.AssistPlan(cctx, in)
	if err != nil {
		res.Release()
		return AssistPlanResponse{}, err
	}
	o.chatRecordUsage(ctx, assistantID, resp.Usage, res)
	return resp, nil
}
