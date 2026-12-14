package main

import (
	"context"
	"os"
	"strings"

	"aiworkforce/backend/internal/controls"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/dlp"
	"aiworkforce/backend/internal/extractions"
	"aiworkforce/backend/internal/voice"
)

// extractionModel builds the extractor of the watched folders: the rules read invoices first (nothing leaves the
// platform); any other document goes to the company's model only when the department's data rules allow it:
//   - zero retention: the provider must be attested;
//   - region: the provider must run in one of the regions the company allows;
//   - the company's kill switch / read-only mode;
//   - DLP: the rules of the department (and the ones it inherits) are applied to what is sent; a rule that blocks stops
//     the call, a rule that masks sends the masked text (the value then fails its citation and goes to review).
//
// Without a provider key the model path does not exist and non-invoice documents are not read (rules only).
func extractionModel(cw connWiring, guard *dataguard.Service, dl *dlp.Service) (extractions.Extractor, func(ctx context.Context, org, office string) string) {
	key := strings.TrimSpace(os.Getenv("EXTRACT_GEMINI_API_KEY"))
	if key == "" {
		key = strings.TrimSpace(os.Getenv("GEMINI_API_KEY"))
	}
	if key == "" {
		return extractions.InvoiceReader{}, nil
	}
	gem := extractions.GeminiText{Key: key, Model: os.Getenv("EXTRACT_GEMINI_MODEL")}
	allowed := func(ctx context.Context, org, office string) string {
		p := voice.Policy{}
		if guard != nil {
			e := guard.Effective(ctx, org, officeOrEmpty(office))
			p = voice.Policy{ZeroRetentionRequired: e.ZeroRetentionRequired, ZDRAttested: e.ZDRAttested, DataRegions: e.DataRegions, ProviderRegions: e.ProviderRegions}
			if len(e.DataRegions) == 1 && e.DataRegions[0] == "unavailable" {
				p.Unreadable = true
			}
		}
		paused := false
		if cw.ctl != nil {
			s, err := cw.ctl.State(ctx, org)
			paused = err != nil || s.KillSwitchLevel != "" && s.KillSwitchLevel != controls.LevelNone || s.Mode == controls.ModeReadOnly
		}
		if d := voice.Decide(gem.Provider(), p, paused); !d.Server {
			return d.Reason
		}
		return ""
	}
	complete := func(ctx context.Context, org, office, system, user string) (string, error) {
		if dl != nil {
			v, err := dl.ForOffice(ctx, org, officeOrGeneral(office))
			if err != nil {
				return "", extractions.ErrDataPolicy // the rules cannot be read: nothing leaves (fail closed)
			}
			pol := dlp.Compile(append(append([]dlp.Rule{}, v.Own...), v.Inherited...), dlp.DirOut)
			if !pol.Empty() {
				out, res := dlp.Apply(pol, map[string]any{"system": system, "user": user})
				if res.Blocked || res.Exhausted {
					return "", extractions.ErrDataPolicy
				}
				if m, ok := out.(map[string]any); ok && res.Masked {
					system, _ = m["system"].(string)
					user, _ = m["user"].(string)
				}
			}
		}
		return gem.Complete(ctx, org, office, system, user)
	}
	return extractions.Hybrid{Rules: extractions.InvoiceReader{}, Model: extractions.ModelReader{Complete: complete}, Allowed: allowed}, allowed
}

func officeOrGeneral(office string) string {
	if office == "" {
		return "general"
	}
	return office
}
