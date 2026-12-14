package contentops

import (
	"context"
	"fmt"
	"regexp"
	"strings"

	"aiworkforce/backend/internal/bizrec"
)

// Voice is the brand voice of an office as structured data (C4): examples of what is good and what is not, words
// that are never said, terms that must appear, and the tone of each channel. It replaces the free text of
// «Cómo trabajamos» for what a machine can check; the free text stays for what it cannot.
type Voice struct {
	ID        string                 `json:"id"`
	OfficeID  string                 `json:"office_id,omitempty"`
	Version   int                    `json:"version"`
	Traits    []string               `json:"traits,omitempty"` // «cercana», «precisa»...
	Good      []VoiceExample         `json:"good,omitempty"`
	Bad       []VoiceExample         `json:"bad,omitempty"`
	Banned    []string               `json:"banned,omitempty"`   // words and phrases never said
	Required  []RequiredTerm         `json:"required,omitempty"` // names and legends that must appear
	Channels  map[string]ChannelTone `json:"channels,omitempty"` // by channel: linkedin, email, prensa, interno, redes...
	CreatedBy string                 `json:"created_by"`
	CreatedAt string                 `json:"created_at"`
}

// VoiceExample is a sentence in the voice (or out of it) and why.
type VoiceExample struct {
	Text string `json:"text"`
	Why  string `json:"why,omitempty"`
	Fix  string `json:"fix,omitempty"` // for a bad example: how it should read
}

// RequiredTerm must appear in the pieces of the listed channels (empty = every channel).
type RequiredTerm struct {
	Term     string   `json:"term"`
	Note     string   `json:"note,omitempty"`
	Channels []string `json:"channels,omitempty"`
}

// ChannelTone is how the brand speaks in a channel.
type ChannelTone struct {
	Tone       string `json:"tone,omitempty"`      // free words: «profesional y cálido»
	Formality  string `json:"formality,omitempty"` // tu | usted | "" (not checked)
	MaxWords   int    `json:"max_words,omitempty"`
	AllowEmoji bool   `json:"allow_emoji"`
	MaxExclaim int    `json:"max_exclamations,omitempty"` // 0 = no limit
}

// VoiceCheck is one line of the explanation of a score.
type VoiceCheck struct {
	Rule    string `json:"rule"` // banned | required | length | emoji | formality | exclamation | rhythm
	Pass    bool   `json:"pass"`
	Penalty int    `json:"penalty"`
	Detail  string `json:"detail"` // Spanish, for the agents and the audit
	// Code and Args say the same in a form the screens word in the person's language: Code is Rule (formality splits in
	// formality_usted / formality_tu); Args are the values in the sentence, in order.
	Code string   `json:"code,omitempty"`
	Args []string `json:"args,omitempty"`
	Fix  string   `json:"fix,omitempty"`
}

// VoiceScore is the «prueba de voz» of a draft.
type VoiceScore struct {
	Score  int          `json:"score"` // 0-100
	Checks []VoiceCheck `json:"checks"`
	Passed bool         `json:"passed"` // score >= PassScore and no banned word
}

// PassScore is the score from which a draft passes the voice test.
const PassScore = 70

func termRegexp(term string) *regexp.Regexp {
	t := regexp.QuoteMeta(strings.TrimSpace(bizrec.Fold(term)))
	if t == "" {
		return nil
	}
	return regexp.MustCompile(`(^|[^\p{L}\p{N}])` + strings.ReplaceAll(t, `\ `, `\s+`) + `([^\p{L}\p{N}]|$)`)
}

func containsTerm(folded, term string) bool {
	re := termRegexp(term)
	return re != nil && re.MatchString(folded)
}

func wordCount(s string) int { return len(strings.Fields(s)) }

func hasEmoji(s string) bool {
	for _, r := range s {
		if r >= 0x1F300 && r <= 0x1FAFF || r >= 0x2600 && r <= 0x27BF || r == 0xFE0F {
			return true
		}
	}
	return false
}

var (
	reTu    = regexp.MustCompile(`(^|[^\p{L}])(t[uú]|tienes|puedes|quieres|necesitas|ten|haz|usa|te invitamos|tu|tus|contigo)([^\p{L}]|$)`)
	reUsted = regexp.MustCompile(`(^|[^\p{L}])(usted|ustedes|le invitamos|su|sus|puede|desea|necesita)([^\p{L}]|$)`)
)

// ScoreVoice scores a draft for a channel against a voice. Pure; every penalty is explained and, when the voice has
// a bad example that contains the offending word, its fix is offered.
func ScoreVoice(draft, channel string, v Voice) VoiceScore {
	folded := bizrec.Fold(draft)
	ch := strings.ToLower(strings.TrimSpace(channel))
	score, checks := 100, []VoiceCheck{}
	bannedHit := false
	add := func(c VoiceCheck) {
		if c.Code == "" {
			c.Code = c.Rule
		}
		score -= c.Penalty
		checks = append(checks, c)
	}
	for _, b := range v.Banned {
		if strings.TrimSpace(b) == "" {
			continue
		}
		if containsTerm(folded, b) {
			bannedHit = true
			c := VoiceCheck{Rule: "banned", Penalty: 20, Detail: fmt.Sprintf("Dice «%s», que la marca no usa.", b), Args: []string{b}}
			for _, ex := range v.Bad {
				if ex.Fix != "" && containsTerm(bizrec.Fold(ex.Text), b) {
					c.Fix = ex.Fix
					break
				}
			}
			add(c)
		}
	}
	for _, rq := range v.Required {
		if strings.TrimSpace(rq.Term) == "" || len(rq.Channels) > 0 && !containsFold(rq.Channels, ch) {
			continue
		}
		if !containsTerm(folded, rq.Term) {
			d := fmt.Sprintf("Falta «%s».", rq.Term)
			if rq.Note != "" {
				d += " " + rq.Note
			}
			add(VoiceCheck{Rule: "required", Penalty: 10, Detail: d, Args: []string{rq.Term, rq.Note}})
		}
	}
	if t, ok := v.Channels[ch]; ok {
		if n := wordCount(draft); t.MaxWords > 0 && n > t.MaxWords {
			add(VoiceCheck{Rule: "length", Penalty: 10, Detail: fmt.Sprintf("Tiene %d palabras y para %s el máximo es %d.", n, ch, t.MaxWords), Args: []string{fmt.Sprint(n), ch, fmt.Sprint(t.MaxWords)}})
		}
		if !t.AllowEmoji && hasEmoji(draft) {
			add(VoiceCheck{Rule: "emoji", Penalty: 5, Detail: "Lleva emojis y en " + ch + " la marca no los usa.", Args: []string{ch}})
		}
		if n := strings.Count(draft, "!"); t.MaxExclaim > 0 && n > t.MaxExclaim {
			add(VoiceCheck{Rule: "exclamation", Penalty: 5, Detail: fmt.Sprintf("Tiene %d exclamaciones; el máximo para %s es %d.", n, ch, t.MaxExclaim), Args: []string{fmt.Sprint(n), ch, fmt.Sprint(t.MaxExclaim)}})
		}
		switch t.Formality {
		case "usted":
			if reTu.MatchString(strings.ToLower(draft)) {
				add(VoiceCheck{Rule: "formality", Penalty: 10, Detail: "Tutea al lector y en " + ch + " la marca habla de usted.", Code: "formality_usted", Args: []string{ch}})
			}
		case "tu":
			if reUsted.MatchString(strings.ToLower(draft)) && !reTu.MatchString(strings.ToLower(draft)) {
				add(VoiceCheck{Rule: "formality", Penalty: 10, Detail: "Habla de usted y en " + ch + " la marca tutea.", Code: "formality_tu", Args: []string{ch}})
			}
		}
	}
	// rhythm: very long sentences read like a contract; compare with the examples the brand marked as good
	if long := longestSentence(draft); long > 45 && (len(v.Good) == 0 || long > 2*avgWords(v.Good)+10) {
		add(VoiceCheck{Rule: "rhythm", Penalty: 5, Detail: fmt.Sprintf("Hay una frase de %d palabras; los ejemplos de la marca son más cortos.", long), Args: []string{fmt.Sprint(long)}})
	}
	if score < 0 {
		score = 0
	}
	if len(checks) == 0 {
		checks = append(checks, VoiceCheck{Rule: "ok", Code: "ok", Pass: true, Detail: "Cumple las reglas de voz que se pueden comprobar. El tono sigue necesitando una lectura humana."})
	}
	return VoiceScore{Score: score, Checks: checks, Passed: score >= PassScore && !bannedHit}
}

func containsFold(l []string, s string) bool {
	for _, x := range l {
		if strings.EqualFold(strings.TrimSpace(x), s) {
			return true
		}
	}
	return false
}

func longestSentence(s string) int {
	max := 0
	for _, x := range Sentences(s) {
		if n := wordCount(x); n > max {
			max = n
		}
	}
	return max
}

func avgWords(ex []VoiceExample) int {
	if len(ex) == 0 {
		return 0
	}
	t := 0
	for _, e := range ex {
		t += longestSentence(e.Text)
	}
	return t / len(ex)
}

// ---- service ----

// VoiceInput saves a new version of the voice of an office.
type VoiceInput struct {
	OfficeID string                 `json:"office_id"`
	Traits   []string               `json:"traits"`
	Good     []VoiceExample         `json:"good"`
	Bad      []VoiceExample         `json:"bad"`
	Banned   []string               `json:"banned"`
	Required []RequiredTerm         `json:"required"`
	Channels map[string]ChannelTone `json:"channels"`
}

const (
	maxVoiceList = 60
	maxVoiceText = 400
)

func voiceOf(r bizrec.Record) Voice {
	var v Voice
	_ = r.Decode(&v)
	v.ID, v.OfficeID = r.ID, r.OfficeID
	return v
}

func (s *Service) cleanList(label string, in []string, max int) ([]string, error) {
	var out []string
	for _, x := range in {
		x = strings.TrimSpace(x)
		if x == "" {
			continue
		}
		if len(out) >= maxVoiceList {
			return nil, bizrec.Invalid(label + " has too many entries")
		}
		c, err := s.Clean(label, x, max, true)
		if err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, nil
}

func (s *Service) cleanExamples(label string, in []VoiceExample) ([]VoiceExample, error) {
	var out []VoiceExample
	for _, e := range in {
		if strings.TrimSpace(e.Text) == "" {
			continue
		}
		if len(out) >= maxVoiceList {
			return nil, bizrec.Invalid(label + " has too many examples")
		}
		t, err := s.Clean(label, e.Text, maxVoiceText, true)
		if err != nil {
			return nil, err
		}
		w, err := s.Clean(label, e.Why, maxVoiceText, false)
		if err != nil {
			return nil, err
		}
		f, err := s.Clean(label, e.Fix, maxVoiceText, false)
		if err != nil {
			return nil, err
		}
		out = append(out, VoiceExample{Text: t, Why: w, Fix: f})
	}
	return out, nil
}

// SaveVoice stores a new version of the voice of an office (the leader of the office, or the administrators for the
// company's). The previous version stays, archived, so it can be restored.
func (s *Service) SaveVoice(ctx context.Context, org string, a bizrec.Actor, in VoiceInput) (Voice, error) {
	v := s.View(ctx, org)
	if !v.Lead(a, in.OfficeID) {
		return Voice{}, bizrec.Forbidden("the brand voice is written by the leader of the office")
	}
	var (
		vo  Voice
		err error
	)
	if vo.Traits, err = s.cleanList("traits", in.Traits, 60); err != nil {
		return Voice{}, err
	}
	if vo.Banned, err = s.cleanList("banned words", in.Banned, 80); err != nil {
		return Voice{}, err
	}
	if vo.Good, err = s.cleanExamples("good examples", in.Good); err != nil {
		return Voice{}, err
	}
	if vo.Bad, err = s.cleanExamples("bad examples", in.Bad); err != nil {
		return Voice{}, err
	}
	for _, r := range in.Required {
		if strings.TrimSpace(r.Term) == "" {
			continue
		}
		t, err := s.Clean("required term", r.Term, 120, true)
		if err != nil {
			return Voice{}, err
		}
		n, err := s.Clean("required term", r.Note, 200, false)
		if err != nil {
			return Voice{}, err
		}
		vo.Required = append(vo.Required, RequiredTerm{Term: t, Note: n, Channels: lowerAll(r.Channels)})
	}
	if len(in.Channels) > 0 {
		vo.Channels = map[string]ChannelTone{}
		for k, t := range in.Channels {
			k = strings.ToLower(strings.TrimSpace(k))
			if k == "" || len(vo.Channels) >= 20 {
				continue
			}
			if t.Tone, err = s.Clean("tone", t.Tone, 200, false); err != nil {
				return Voice{}, err
			}
			if t.Formality != "" && t.Formality != "tu" && t.Formality != "usted" {
				return Voice{}, bizrec.Invalid("formality is tu or usted")
			}
			vo.Channels[k] = t
		}
	}
	prev, _ := s.activeVoiceRecord(ctx, org, in.OfficeID)
	now := s.Clock()
	vo.Version, vo.OfficeID, vo.CreatedBy, vo.CreatedAt = 1, in.OfficeID, a.ID, now.Format("2006-01-02T15:04:05Z")
	if prev != nil {
		pv := voiceOf(*prev)
		vo.Version = pv.Version + 1
		prev.Status, prev.UpdatedAt = "archived", now
		if err := s.Store.Put(ctx, org, *prev); err != nil {
			return Voice{}, err
		}
	}
	vo.ID = bizrec.NewID()
	r := bizrec.Record{ID: vo.ID, Kind: bizrec.KindVoice, OfficeID: in.OfficeID, Status: "active", CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	if err := r.Encode(vo); err != nil {
		return Voice{}, err
	}
	if err := s.Store.Put(ctx, org, r); err != nil {
		return Voice{}, err
	}
	s.Log(ctx, org, a, "voice.saved", vo.ID, map[string]any{"version": vo.Version, "office_id": in.OfficeID, "banned": len(vo.Banned)})
	return vo, nil
}

func lowerAll(l []string) []string {
	var out []string
	for _, x := range l {
		if x = strings.ToLower(strings.TrimSpace(x)); x != "" {
			out = append(out, x)
		}
	}
	return out
}

func (s *Service) activeVoiceRecord(ctx context.Context, org, office string) (*bizrec.Record, error) {
	all, err := s.Store.List(ctx, org, bizrec.KindVoice)
	if err != nil {
		return nil, err
	}
	for i := range all {
		if all[i].OfficeID == office && all[i].Status == "active" {
			return &all[i], nil
		}
	}
	return nil, nil
}

// ActiveVoice returns the voice in force for an office: its own, else the nearest office above it, else the company's.
func (s *Service) ActiveVoice(ctx context.Context, org string, a bizrec.Actor, office string) (Voice, bool, error) {
	v := s.View(ctx, org)
	if !v.Member(a, office) {
		return Voice{}, false, bizrec.Forbidden("you read the voice of your own office")
	}
	all, err := s.Store.List(ctx, org, bizrec.KindVoice)
	if err != nil {
		return Voice{}, false, err
	}
	by := map[string]bizrec.Record{}
	for _, r := range all {
		if r.Status == "active" {
			by[r.OfficeID] = r
		}
	}
	chain := []string{office}
	if m := v.Model(); m != nil && office != "" {
		for i := len(m.Ancestors(office)) - 1; i >= 0; i-- { // nearest first
			chain = append(chain, m.Ancestors(office)[i])
		}
	}
	chain = append(chain, "")
	for _, o := range chain {
		if r, ok := by[o]; ok && v.CanRead(a, r) {
			return voiceOf(r), true, nil
		}
	}
	return Voice{}, false, nil
}

// VoiceHistory lists the versions saved for an office, newest first.
func (s *Service) VoiceHistory(ctx context.Context, org string, a bizrec.Actor, office string) ([]Voice, error) {
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindVoice)
	if err != nil {
		return nil, err
	}
	var out []Voice
	for _, r := range rs {
		if r.OfficeID == office {
			out = append(out, voiceOf(r))
		}
	}
	return out, nil
}

// RestoreVoice makes an earlier version the active one again (as a new version, so the history is never rewritten).
func (s *Service) RestoreVoice(ctx context.Context, org string, a bizrec.Actor, id string) (Voice, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindVoice, id)
	if err != nil {
		return Voice{}, err
	}
	if !v.Lead(a, r.OfficeID) {
		return Voice{}, bizrec.Forbidden("the brand voice is restored by the leader of the office")
	}
	old := voiceOf(r)
	return s.SaveVoice(ctx, org, a, VoiceInput{OfficeID: r.OfficeID, Traits: old.Traits, Good: old.Good, Bad: old.Bad, Banned: old.Banned, Required: old.Required, Channels: old.Channels})
}

// VoiceTestInput is a draft to score.
type VoiceTestInput struct {
	OfficeID string `json:"office_id"`
	Channel  string `json:"channel"`
	Text     string `json:"text"`
}

// VoiceTest scores a draft against the voice in force for the office («prueba de voz»).
func (s *Service) VoiceTest(ctx context.Context, org string, a bizrec.Actor, in VoiceTestInput) (VoiceScore, error) {
	if strings.TrimSpace(in.Text) == "" {
		return VoiceScore{}, bizrec.Invalid("text is required")
	}
	vo, ok, err := s.ActiveVoice(ctx, org, a, in.OfficeID)
	if err != nil {
		return VoiceScore{}, err
	}
	if !ok {
		return VoiceScore{}, bizrec.Invalid("this office has no brand voice yet: write it first")
	}
	sc := ScoreVoice(in.Text, in.Channel, vo)
	s.Log(ctx, org, a, "voice.tested", vo.ID, map[string]any{"score": sc.Score, "channel": in.Channel})
	return sc, nil
}
