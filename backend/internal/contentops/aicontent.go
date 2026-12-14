package contentops

import (
	"context"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// LabelPolicy says when content made with AI carries a visible label (C8). The EU AI Act (art. 50, in force for this
// duty from 2026-08-02) asks for it on deepfakes and on text published to inform the public on matters of public
// interest; a company that operates in the EU sets the markets where it wants it. Other countries: no equivalent
// duty was found, so the label is optional there.
type LabelPolicy struct {
	Mode    string            `json:"mode"`    // markets | always | never
	Markets []string          `json:"markets"` // for mode «markets»: ISO codes
	Text    map[string]string `json:"text"`    // by language: es, en, pt
	// OutboundOff turns off the legend on what an agent sends out (e-mails, drafts). On by default: the recipient may be
	// anywhere, so the legend does not depend on the markets. Mode «never» turns every legend off.
	OutboundOff bool `json:"outbound_off,omitempty"`
}

// EUMarkets are the member states of the European Union.
var EUMarkets = []string{"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}

// DefaultLabelPolicy labels in the EU markets.
func DefaultLabelPolicy() LabelPolicy {
	return LabelPolicy{Mode: "markets", Markets: EUMarkets, Text: map[string]string{
		"es": "Contenido generado con ayuda de inteligencia artificial y revisado por una persona.",
		"en": "Content generated with the help of artificial intelligence and reviewed by a person.",
		"pt": "Conteúdo gerado com a ajuda de inteligência artificial e revisado por uma pessoa.",
	}}
}

// Required reports whether the label is due for the markets of a piece, and its text in the language.
func (p LabelPolicy) Required(markets []string, lang string) (string, bool) {
	text := p.Text[strings.ToLower(lang)]
	if text == "" {
		text = p.Text["es"]
	}
	switch p.Mode {
	case "always":
		return text, true
	case "markets":
		for _, m := range markets {
			for _, pm := range p.Markets {
				if strings.EqualFold(m, pm) {
					return text, true
				}
			}
		}
	}
	return text, false
}

// Apply adds the label at the end of the content when it is due and not already there.
func (p LabelPolicy) Apply(content string, markets []string, lang string) (string, string, bool) {
	text, req := p.Required(markets, lang)
	if !req || text == "" {
		return content, "", false
	}
	if strings.Contains(content, text) {
		return content, text, true
	}
	return strings.TrimRight(content, "\n ") + "\n\n" + text, text, true
}

// AIEntry is one line of the register of content made with AI: what, when, which agent, who reviewed it.
type AIEntry struct {
	ID          string     `json:"id"`
	OfficeID    string     `json:"office_id,omitempty"`
	What        string     `json:"what"`
	Kind        string     `json:"kind"` // text | image | audio | video
	AgentID     string     `json:"agent_id,omitempty"`
	ItemID      string     `json:"item_id,omitempty"` // the editorial piece, when there is one
	Markets     []string   `json:"markets,omitempty"`
	Channel     string     `json:"channel,omitempty"`
	GeneratedAt time.Time  `json:"generated_at"`
	LabelDue    bool       `json:"label_due"`
	LabelText   string     `json:"label_text,omitempty"`
	LabelOn     bool       `json:"label_applied"`
	ReviewedBy  string     `json:"reviewed_by,omitempty"`
	ReviewedAt  *time.Time `json:"reviewed_at,omitempty"`
	CreatedBy   string     `json:"created_by"`
}

// AIInput registers a piece made with AI.
type AIInput struct {
	OfficeID    string   `json:"office_id"`
	What        string   `json:"what"`
	Kind        string   `json:"kind"`
	AgentID     string   `json:"agent_id"`
	ItemID      string   `json:"item_id"`
	Markets     []string `json:"markets"`
	Channel     string   `json:"channel"`
	Content     string   `json:"content"` // optional: returned labeled when the label is due
	Lang        string   `json:"lang"`
	GeneratedAt string   `json:"generated_at"` // RFC3339; default now
}

// AIResult is the entry and the content with its label.
type AIResult struct {
	Entry   AIEntry `json:"entry"`
	Content string  `json:"content,omitempty"`
}

func aiOf(r bizrec.Record) AIEntry {
	var e AIEntry
	_ = r.Decode(&e)
	e.ID, e.OfficeID, e.CreatedBy = r.ID, r.OfficeID, r.CreatedBy
	return e
}

const settingsAILabel = "ai_label"

// LabelPolicyOf returns the policy of the organization (the default while nobody set one).
func (s *Service) LabelPolicyOf(ctx context.Context, org string) LabelPolicy {
	r, err := s.Store.Get(ctx, org, settingsAILabel)
	if err != nil {
		return DefaultLabelPolicy()
	}
	var p LabelPolicy
	if r.Decode(&p) != nil || p.Mode == "" {
		return DefaultLabelPolicy()
	}
	return p
}

// SetLabelPolicy saves the policy (the administrators: it is a decision of the company).
func (s *Service) SetLabelPolicy(ctx context.Context, org string, a bizrec.Actor, p LabelPolicy) (LabelPolicy, error) {
	if !a.Admin && !a.Open {
		return p, bizrec.Forbidden("the label policy is set by the administrators")
	}
	if p.Mode != "markets" && p.Mode != "always" && p.Mode != "never" {
		return p, bizrec.Invalid("mode is markets, always or never")
	}
	clean := map[string]string{}
	for k, t := range p.Text {
		t, err := s.Clean("label text", t, 300, false)
		if err != nil {
			return p, err
		}
		if t != "" {
			clean[strings.ToLower(k)] = t
		}
	}
	p.Text = clean
	for i := range p.Markets {
		p.Markets[i] = strings.ToUpper(strings.TrimSpace(p.Markets[i]))
	}
	now := s.Clock()
	r := bizrec.Record{ID: settingsAILabel, Kind: bizrec.KindSettings, CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	if err := r.Encode(p); err != nil {
		return p, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return p, err
	}
	s.Log(ctx, org, a, "ai_label.policy", settingsAILabel, map[string]any{"mode": p.Mode})
	return p, nil
}

// RegisterAI records a piece made with AI and says whether it needs the label. A piece is recorded even when the label
// is not due: the register is the answer to «what did we publish made with AI».
func (s *Service) RegisterAI(ctx context.Context, org string, a bizrec.Actor, in AIInput) (AIResult, error) {
	v := s.View(ctx, org)
	if !v.Member(a, in.OfficeID) {
		return AIResult{}, bizrec.Forbidden("you register content of your own office")
	}
	what, err := s.Clean("what", in.What, 300, true)
	if err != nil {
		return AIResult{}, err
	}
	kind := in.Kind
	switch kind {
	case "text", "image", "audio", "video":
	case "":
		kind = "text"
	default:
		return AIResult{}, bizrec.Invalid("kind is text, image, audio or video")
	}
	when := s.Clock()
	if in.GeneratedAt != "" {
		t, err := time.Parse(time.RFC3339, in.GeneratedAt)
		if err != nil {
			return AIResult{}, bizrec.Invalid("generated_at is RFC3339")
		}
		when = t.UTC()
	}
	markets := upperAll(in.Markets)
	if in.ItemID != "" {
		if _, _, err := s.Load(ctx, org, a, bizrec.KindEditorial, in.ItemID); err != nil {
			return AIResult{}, bizrec.Invalid("the piece of the calendar does not exist")
		}
	}
	pol := s.LabelPolicyOf(ctx, org)
	content, text, due := pol.Apply(in.Content, markets, in.Lang)
	e := AIEntry{What: what, Kind: kind, AgentID: strings.TrimSpace(in.AgentID), ItemID: in.ItemID, Markets: markets, Channel: strings.ToLower(strings.TrimSpace(in.Channel)),
		GeneratedAt: when, LabelDue: due, LabelText: text, LabelOn: due && in.Content != "", CreatedBy: a.ID}
	now := s.Clock()
	r := bizrec.Record{ID: bizrec.NewID(), Kind: bizrec.KindAIContent, OfficeID: in.OfficeID, ParentID: in.ItemID, CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	if err := r.Encode(e); err != nil {
		return AIResult{}, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return AIResult{}, err
	}
	e.ID = r.ID
	s.Log(ctx, org, a, "ai_content.registered", r.ID, map[string]any{"kind": kind, "label_due": due, "agent": e.AgentID})
	res := AIResult{Entry: e}
	if in.Content != "" {
		res.Content = content
	}
	return res, nil
}

func upperAll(l []string) []string {
	var out []string
	for _, x := range l {
		if x = strings.ToUpper(strings.TrimSpace(x)); x != "" {
			out = append(out, x)
		}
	}
	return out
}

// ReviewAI records that a person reviewed the content (the human in the loop the label promises).
func (s *Service) ReviewAI(ctx context.Context, org string, a bizrec.Actor, id string) (AIEntry, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindAIContent, id)
	if err != nil {
		return AIEntry{}, err
	}
	if !v.Member(a, r.OfficeID) {
		return AIEntry{}, bizrec.Forbidden("you review content of your own office")
	}
	e := aiOf(r)
	now := s.Clock()
	e.ReviewedBy, e.ReviewedAt = a.ID, &now
	r.UpdatedAt = now
	if err := r.Encode(e); err != nil {
		return AIEntry{}, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return AIEntry{}, err
	}
	s.Log(ctx, org, a, "ai_content.reviewed", id, nil)
	return e, nil
}

// AIRegister lists the entries the actor may read, newest first.
func (s *Service) AIRegister(ctx context.Context, org string, a bizrec.Actor) ([]AIEntry, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindAIContent)
	if err != nil {
		return nil, err
	}
	out := make([]AIEntry, 0, len(rs))
	for _, r := range rs {
		out = append(out, aiOf(r))
	}
	return out, nil
}

// OutboundLabel is the legend added at the end of a message an agent sends out (an e-mail or a draft), so the recipient
// knows an AI wrote it (EU AI Act art. 50). Empty when the company turned it off (mode «never» or OutboundOff).
func (s *Service) OutboundLabel(ctx context.Context, org, lang string) string {
	p := s.LabelPolicyOf(ctx, org)
	if p.Mode == "never" || p.OutboundOff {
		return ""
	}
	text, _ := p.Required(nil, lang)
	return text
}

// ExportLabel is the legend an export (a Word file, a presentation) carries when the company configured one. With the
// policy «always» every export carries it; with «markets» the exports made by an agent do (they may leave for a market
// where the legend is required; the document itself does not know its markets). Empty when none is due.
func (s *Service) ExportLabel(ctx context.Context, org, lang string, agentMade bool) string {
	p := s.LabelPolicyOf(ctx, org)
	text, _ := p.Required(nil, lang)
	switch p.Mode {
	case "always":
		return text
	case "markets":
		if agentMade {
			return text
		}
	}
	return ""
}
