// Package voice is dictation in the composer: speech to text that respects the department's data policy.
//
// Two ways, in this order:
//
//  1. On the device. The browser's own recognition, only when the browser says it runs locally (nothing leaves the
//     computer). It needs nothing from the platform, so it is always allowed.
//  2. On the platform, through the agent runtime (POST /v1/transcribe), which applies the same provider policy as every
//     model call: the audio is sent to a transcription provider and the text comes back.
//     It is allowed only when the department's data policy lets its data reach that provider: when zero retention is
//     mandatory the provider must be attested for it, and when a region rule exists the provider must run in an allowed
//     region (the same rules the model calls obey: internal/dataguard). The text then goes through the same filters as
//     typed text, because it is typed text once it reaches the composer.
//
// If neither is allowed the microphone button tells the person why, in plain words (Reason). No audio is ever stored:
// the audio lives in memory for the length of the request, is never logged and is never written to the drive unless the
// person attaches it themselves as a file.
package voice

import (
	"context"
	"errors"
	"slices"
	"strings"
)

// Reasons the platform transcription is not available (the screen words them).
const (
	ReasonNoProvider    = "no_provider"        // the company has no transcription provider configured
	ReasonZeroRetention = "zero_retention"     // zero retention is mandatory and the provider is not attested
	ReasonRegion        = "region"             // the provider runs outside the regions the company allows
	ReasonPolicyUnknown = "policy_unavailable" // the policy could not be read: fail closed
	ReasonKillSwitch    = "paused"             // the company stopped its agents or is in read-only mode
)

// Limits.
const (
	MaxAudioBytes = 4 << 20 // about two minutes of compressed speech: a dictation, not a recording
	MaxTextRunes  = 4000
)

// Policy is what the department's data rules say about the provider that would transcribe.
type Policy struct {
	ZeroRetentionRequired bool
	ZDRAttested           []string
	DataRegions           []string
	ProviderRegions       map[string]string
	Unreadable            bool // the policy could not be read
}

// Decision is what the microphone button needs.
type Decision struct {
	// Device: the browser may use its on-device recognition (always, when the browser offers it).
	Device bool `json:"device"`
	// Server: the platform may transcribe.
	Server bool `json:"server"`
	// Reason says why Server is false.
	Reason string `json:"reason,omitempty"`
}

// Decide applies the policy to the provider.
func Decide(provider string, p Policy, paused bool) Decision {
	d := Decision{Device: true}
	switch {
	case provider == "":
		d.Reason = ReasonNoProvider
	case paused:
		d.Reason = ReasonKillSwitch
	case p.Unreadable:
		d.Reason = ReasonPolicyUnknown
	case p.ZeroRetentionRequired && !slices.Contains(p.ZDRAttested, provider):
		d.Reason = ReasonZeroRetention
	case len(p.DataRegions) > 0:
		if r := p.ProviderRegions[provider]; r == "" || !slices.Contains(p.DataRegions, r) {
			d.Reason = ReasonRegion
		} else {
			d.Server = true
		}
	default:
		d.Server = true
	}
	return d
}

// Transcriber turns audio into text for a department (the platform's runtime: it applies the company's provider policy).
type Transcriber interface {
	Provider() string
	Transcribe(ctx context.Context, org, office string, audio []byte, mime, lang string) (string, error)
}

// Checker is implemented by a transcriber that knows the department's rules itself (the runtime does: own keys, allowed
// providers, region, zero retention). It returns "" when the department may use it, otherwise the Reason* why not.
type Checker interface {
	Check(ctx context.Context, org, office string) string
}

// ReasonDataPolicy: a rule of the department forbids this content from being handed over (DLP).
const ReasonDataPolicy = "data_policy"

// Blocked is a refusal of the department's data rules at transcription time. Nothing was sent.
type Blocked struct{ Reason string }

func (b *Blocked) Error() string { return "voice: not allowed (" + b.Reason + ")" }

// ErrTooBig is an audio over MaxAudioBytes.
var ErrTooBig = errors.New("voice: audio too large")

// ErrBudget is a dictation refused because the department has no budget left.
var ErrBudget = errors.New("voice: no budget")

// ErrUnreadable is an audio the provider could not turn into text.
var ErrUnreadable = errors.New("voice: unreadable")

// CleanText bounds and cleans what the provider returned: it is text typed by "somebody", so it is inserted as the
// person's draft, never executed; control characters are removed.
func CleanText(s string) string {
	s = strings.TrimSpace(s)
	var b strings.Builder
	n := 0
	for _, r := range s {
		if r == '\n' || r == '\t' || r >= 32 && r != 0x7f {
			b.WriteRune(r)
			if n++; n >= MaxTextRunes {
				break
			}
		}
	}
	return strings.TrimSpace(b.String())
}
