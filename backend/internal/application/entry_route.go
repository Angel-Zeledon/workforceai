package application

import (
	"errors"
	"regexp"
	"slices"
	"strings"
)

// The single entry of the employee chat (/asistente): one box that routes each request to the right agent among the
// ones THE PERSON may already use. This file is the pure decision (no network, no model, no rights): the caller
// (api/entry_route.go) hands it only agents the person may use, so routing can never widen anyone's rights.
//
// Order of the decision:
//  1. an explicit choice (a button of an earlier question) goes to that agent;
//  2. a pinned agent (the person chose «Fijar a Ana») gets everything;
//  3. a single agent: that one, no questions;
//  4. the text clearly belongs to one agent: that one; to the agent of the conversation, if the text does not clearly
//     change topic (follow-ups stay);
//  5. two or more agents fit about the same, or nothing is recognised: one short question with buttons;
//  6. the text is about a topic no usable agent covers: «none» (the screen offers another department or the desk).

// EntryAgent is an agent the person may use, in the order the person sees them (own first).
type EntryAgent struct {
	ID         string
	Name       string
	Role       string
	Title      string
	Department string
}

// EntryInput is one message to route.
type EntryInput struct {
	Text    string
	Agents  []EntryAgent // only agents the person may use
	Pinned  string       // agent the person pinned ("" none)
	Current string       // agent that answered the last message of the conversation ("" none)
	Choice  string       // agent picked on the buttons of a previous question ("" none)
}

// Entry decisions.
const (
	EntrySend = "send"
	EntryAsk  = "ask"
	EntryNone = "none"
)

// Entry reasons (why this agent): the screen words them.
const (
	EntryPinned   = "pinned"
	EntryChosen   = "chosen"
	EntryOnly     = "only_agent"
	EntryFollowUp = "follow_up"
	EntryBest     = "best_match"
	EntryDefault  = "default"
)

// EntryDecision is the answer: send to Agent, ask which of Options, or nobody fits.
type EntryDecision struct {
	Action  string
	Agent   string
	Reason  string
	Options []string // ask: agent ids, best first
}

// ErrEntryChoice is returned when the explicit choice is not one of the agents the person may use.
var ErrEntryChoice = errors.New("entry: that agent is not one of the person's")

// entryAskMax is how many buttons a question offers at most.
const entryAskMax = 3

var entrySmalltalkRe = regexp.MustCompile(`^(hola+|holi+|buen(as|os)|hey+|hi\b|hello|gracias|thanks|ok\b|okay|vale|listo|ayuda|help)`)

// entryTitleWords are the words of an agent's title and department that can name it in a request (4+ letters, accents
// removed). They let a custom position («Cuentas por pagar») be matched even when its role has no keyword rule.
func entryTitleWords(a EntryAgent) []string {
	var out []string
	for _, w := range strings.Fields(normText(a.Title + " " + a.Department)) {
		w = nonAlnum.ReplaceAllString(w, "")
		if len(w) >= 4 {
			out = append(out, w)
		}
	}
	return out
}

func entryStem(w string) string {
	if len(w) > 5 {
		return w[:5]
	}
	return w
}

// entryScore is how well the text fits the agent: the keyword hits of its role plus the words of its title or
// department that the text mentions.
func entryScore(roleHits map[string]int, textTokens map[string]bool, a EntryAgent) int {
	n := roleHits[a.Role]
	for _, w := range entryTitleWords(a) {
		if textTokens[entryStem(w)] {
			n++
		}
	}
	return n
}

// RouteEntry decides who answers one message of the single entry. See the order at the top of the file.
func RouteEntry(in EntryInput) (EntryDecision, error) {
	byID := map[string]EntryAgent{}
	for _, a := range in.Agents {
		byID[a.ID] = a
	}
	if in.Choice != "" {
		if _, ok := byID[in.Choice]; !ok {
			return EntryDecision{}, ErrEntryChoice
		}
		return EntryDecision{Action: EntrySend, Agent: in.Choice, Reason: EntryChosen}, nil
	}
	if len(in.Agents) == 0 {
		return EntryDecision{Action: EntryNone}, nil
	}
	if _, ok := byID[in.Pinned]; ok && in.Pinned != "" { // a pin on an agent the person lost is ignored, never obeyed
		return EntryDecision{Action: EntrySend, Agent: in.Pinned, Reason: EntryPinned}, nil
	}
	if len(in.Agents) == 1 {
		return EntryDecision{Action: EntrySend, Agent: in.Agents[0].ID, Reason: EntryOnly}, nil
	}

	n := normText(in.Text)
	hits := topicScores(n)
	tokens := map[string]bool{}
	for _, tk := range tokenRe.FindAllString(n, -1) {
		tokens[entryStem(tk)] = true
	}
	type scored struct {
		id    string
		score int
	}
	ranked := make([]scored, 0, len(in.Agents))
	for _, a := range in.Agents {
		ranked = append(ranked, scored{a.ID, entryScore(hits, tokens, a)})
	}
	slices.SortStableFunc(ranked, func(x, y scored) int { return y.score - x.score }) // stable: own agents stay first on ties
	best := ranked[0]
	current, hasCurrent := byID[in.Current]
	curScore := 0
	if hasCurrent {
		for _, r := range ranked {
			if r.id == current.ID {
				curScore = r.score
			}
		}
	}
	stay := EntryDecision{Action: EntrySend, Agent: current.ID, Reason: EntryFollowUp}

	if best.score == 0 {
		if hasCurrent { // nothing in the text points elsewhere: a follow-up
			return stay, nil
		}
		if len(hits) > 0 { // a topic that no agent of this person covers
			return EntryDecision{Action: EntryNone}, nil
		}
		if entrySmalltalkRe.MatchString(n) { // a greeting goes to the person's first agent
			return EntryDecision{Action: EntrySend, Agent: in.Agents[0].ID, Reason: EntryDefault}, nil
		}
		ids := make([]string, 0, len(in.Agents))
		for _, a := range in.Agents {
			ids = append(ids, a.ID)
		}
		return entryAsk(ids), nil
	}
	// the text names a topic. A conversation in progress keeps its agent unless the text clearly changes topic:
	// the current agent still fits, and no other fits by 2 or more hits better.
	if hasCurrent && curScore > 0 && best.score-curScore < 2 {
		return stay, nil
	}
	// low confidence: a second agent fits as well as the first
	var tied []string
	for _, r := range ranked {
		if r.score == best.score {
			tied = append(tied, r.id)
		}
	}
	if len(tied) > 1 {
		return entryAsk(tied), nil
	}
	return EntryDecision{Action: EntrySend, Agent: best.id, Reason: EntryBest}, nil
}

func entryAsk(ids []string) EntryDecision {
	if len(ids) > entryAskMax {
		ids = ids[:entryAskMax]
	}
	return EntryDecision{Action: EntryAsk, Options: ids}
}
