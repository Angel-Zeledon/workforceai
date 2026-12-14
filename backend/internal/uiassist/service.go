package uiassist

import (
	"context"
	"errors"
	"strings"
)

// Model is the company's own model behind the runtime (POST /v1/assist-plan): it proposes steps from the utterance and the
// registry. It is never trusted: everything it returns goes through Validate.
type Model interface {
	Propose(ctx context.Context, in ModelInput) (ModelOutput, error)
}

// ModelInput is what the model is shown: only what the person may use, and no field values.
type ModelInput struct {
	Utterance string
	Route     string
	Locale    string
	Targets   []Target
	Forms     []Form
	Visible   string
}

// ModelOutput is the proposal.
type ModelOutput struct {
	Steps   []Step
	Summary string
}

// Options of one planning call.
type Options struct {
	// Model is nil when the company has none configured, or when the budget or the kill switch says no model call may be made.
	Model Model
	// ReadOnly: the company paused its agents or is in read-only mode: no step that asks to confirm a change is offered.
	ReadOnly bool
}

// Make turns an utterance into a validated plan. Order: the rules first (instant, free and predictable for the common
// phrases), then the model for the rest, then «ask» (it is an information question for the chat). A phrase that tries to
// give orders never reaches the model.
func Make(ctx context.Context, req Request, who Person, opt Options) (Plan, error) {
	text, err := Clean(req.Utterance)
	if err != nil {
		return Plan{}, err
	}
	req.Utterance = text
	a := Narrow(req, who)

	p := Fallback(req, a, who)
	if p.Intent == IntentUI && len(p.Steps) > 0 {
		return readOnly(p, opt, req.Locale), nil
	}
	hostile := Injected(text)
	if hostile || opt.Model == nil {
		return p, nil
	}
	out, err := opt.Model.Propose(ctx, modelInput(req, a))
	if err != nil || len(out.Steps) == 0 {
		return p, nil // no model plan: «ask» (the chat answers it) or whatever the rules noticed
	}
	mp, verr := Validate(req, a, who, out.Steps)
	if verr != nil {
		var q Plan = p
		q.Notice = Explain(verr, req.Locale)
		return q, nil // a plan that breaks a rule is dropped whole; the person hears why, in plain words
	}
	mp.Source = SourceModel
	mp.Summary = strings.TrimSpace(out.Summary)
	if r := []rune(mp.Summary); len(r) > 200 {
		mp.Summary = string(r[:200])
	}
	return readOnly(mp, opt, req.Locale), nil
}

// readOnly takes the confirmations out when the company is paused, and says so.
func readOnly(p Plan, opt Options, locale string) Plan {
	if !opt.ReadOnly {
		return p
	}
	var keep []Step
	removed := false
	for _, s := range p.Steps {
		if s.Kind == KindAskConfirm || s.Kind == KindAct {
			removed = true
			continue
		}
		keep = append(keep, s)
	}
	if removed {
		p.Steps = keep
		p.Notice = map[string]string{"es": "La empresa pausó el trabajo de los agentes: puedo llevarte y llenar campos, pero no enviar nada por ahora.",
			"en": "The company paused its agents: I can take you there and fill fields, but not submit anything for now.",
			"pt": "A empresa pausou os agentes: posso levar você e preencher campos, mas não enviar nada por enquanto."}[lang2(locale)]
	}
	return p
}

func lang2(l string) string {
	l = strings.ToLower(l)
	if strings.HasPrefix(l, "en") {
		return "en"
	}
	if strings.HasPrefix(l, "pt") {
		return "pt"
	}
	return "es"
}

func modelInput(req Request, a Allowed) ModelInput {
	in := ModelInput{Utterance: req.Utterance, Route: req.Route, Locale: req.Locale, Visible: req.Visible}
	for id, t := range a.Routes {
		if byID[id].OfficeParam {
			continue
		}
		in.Targets = append(in.Targets, Target{ID: id, Kind: "route", Label: t.Label})
	}
	for _, t := range a.Tabs {
		in.Targets = append(in.Targets, Target{ID: t.ID, Kind: "tab", Label: t.Label, Route: t.Route})
	}
	for _, f := range a.Forms {
		fc := f
		fc.Fields = nil
		for _, fl := range f.Fields {
			if IsSensitive(fl) {
				continue // the model is not even told it exists
			}
			fl.Value = "" // values are the person's data: the model plans without them
			fc.Fields = append(fc.Fields, fl)
		}
		in.Forms = append(in.Forms, fc)
	}
	return in
}

// IsRefusal says whether the error is a rule that stopped a plan (as opposed to bad input).
func IsRefusal(err error) bool {
	return errors.Is(err, ErrUnconfirmedWrite) || errors.Is(err, ErrBulkApproval) || errors.Is(err, ErrForbiddenTarget) ||
		errors.Is(err, ErrCrossDepartment) || errors.Is(err, ErrHiddenField)
}
