package application

import "context"

// "Cómo trabajamos" (internal/houserules): the instructions the company wrote for every agent (tone, language,
// signature, data never shared, whom to escalate to, glossary) and the ones of each department. An agent receives the
// company's text and, after it, the one of the office it works for under this request (the same office the memory, the
// files and the notes come from, office_scope.go), never another office's. The runtime treats the text as the
// company's own voice but puts the platform's security and approval rules above it.

// HouseRules is what travels to the runtime. Empty fields are left out; nothing to say = no HouseRules at all.
type HouseRules struct {
	Company    string `json:"company,omitempty"`     // the company's instructions
	Office     string `json:"office,omitempty"`      // the instructions of the office the agent works for
	OfficeName string `json:"office_name,omitempty"` // that office's name (data of the company)
	// PIIMode is what the runtime does with national and bank identifiers (RFC, CURP, IBAN, CLABE...): "" or "mask" =
	// they never reach the model (the default), "strict" = same and the answer keeps the markers, "allow" = the office
	// declared its task needs them (payroll). The server decides; the runtime only obeys (agent-runtime/app/pii.py).
	PIIMode string `json:"pii_mode,omitempty"`
	// Glossary is the words of the department (internal/glossary): what each term means, the other names to understand as
	// it and the words not to use. Already rendered by the server for THIS office (its own, the ones above it and the
	// company's), never another office's.
	Glossary string `json:"glossary,omitempty"`
	// Templates lists the model files of the department (internal/doctemplate) the agent fills with fs.fill_template
	// instead of building a generic document: name, what each serves and the fields it takes.
	Templates string `json:"templates,omitempty"`
}

// HouseRulesSource is implemented by cmd/server over internal/houserules.
type HouseRulesSource interface {
	// ForOffice is the text for an agent working for the office ("" = unknown: only the company's).
	ForOffice(ctx context.Context, org, office string) HouseRules
}

// SetHouseRules installs the instructions (nil removes them: requests go out as before).
func (o *Orchestrator) SetHouseRules(s HouseRulesSource) { o.houseRules = s }

// houseRulesFor is the text of the agent for ctx's request, or nil when there is none. The office is the effective
// one of the agent (office_scope.go); when it cannot be told, only the company's text is sent (fail closed).
func (o *Orchestrator) houseRulesFor(ctx context.Context, agentID string) *HouseRules {
	if o.houseRules == nil {
		return nil
	}
	office := ""
	if o.officeScope != nil {
		if eff, _, err := o.officeScope.Effective(ctx, o.org(ctx), agentID); err == nil {
			office = eff
		}
	}
	h := o.houseRules.ForOffice(ctx, o.org(ctx), office)
	if h.Company == "" && h.Office == "" && h.PIIMode == "" && h.Glossary == "" && h.Templates == "" {
		return nil
	}
	return &h
}
