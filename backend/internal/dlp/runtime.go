package dlp

import (
	"context"
	"errors"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
)

// RuntimeRules is what travels to the agent runtime with each call so the department's rules also apply to what goes
// to the MODEL (not only to connector calls): the detectors it asked for with the strictest action, and the reserved
// words. Both directions count (what leaves to a tool and what a connector answers both end up in the prompt); the
// strictest action wins. nil = nothing to apply. The runtime masks with markers it restores in the answer, or, for
// "block", refuses the call with a plain explanation (agent-runtime/app/pii.py DlpPolicy).
func RuntimeRules(rules []Rule) map[string]any {
	out := Compile(rules, DirOut)
	in := Compile(rules, DirIn)
	dets := map[string]string{}
	for _, p := range []Policy{out, in} {
		for d, a := range p.Act {
			if d == DetSecret || d == DetKeywords { // credentials are already redacted by the runtime itself
				continue
			}
			if strictest(dets[d], a) == a {
				dets[d] = a
			}
		}
	}
	kwSet := map[string]bool{}
	kwAct := ""
	for _, p := range []Policy{out, in} {
		for _, k := range p.Keywords {
			kwSet[k] = true
		}
		if len(p.Keywords) > 0 && strictest(kwAct, p.kwAct) == p.kwAct {
			kwAct = p.kwAct
		}
	}
	if len(dets) == 0 && len(kwSet) == 0 {
		return nil
	}
	res := map[string]any{}
	if len(dets) > 0 {
		res["detectors"] = dets
	}
	if len(kwSet) > 0 {
		kws := make([]string, 0, len(kwSet))
		for k := range kwSet {
			kws = append(kws, k)
		}
		res["keywords"] = kws
		res["keyword_action"] = kwAct
	}
	return res
}

// RuntimeRulesFor reads the rules of the request's department (its own and the ones it inherits) and compiles them for
// the runtime. When the rules cannot be read it returns ok=false: the caller must not send the call without them
// (fail closed).
func (s *Service) RuntimeRulesFor(ctx context.Context, org, office string) (map[string]any, bool) {
	if s == nil {
		return nil, true
	}
	if office == "" {
		office = offices.GeneralID
	}
	v, err := s.ForOffice(ctx, org, office)
	if errors.Is(err, domain.ErrNotFound) && office != offices.GeneralID {
		// an office the model does not know (not enabled yet, or removed): the company-wide rules still apply
		v, err = s.ForOffice(ctx, org, offices.GeneralID)
	}
	if err != nil {
		return nil, false
	}
	return RuntimeRules(append(append([]Rule{}, v.Own...), v.Inherited...)), true
}
