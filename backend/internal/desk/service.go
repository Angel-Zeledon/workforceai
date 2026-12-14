package desk

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"slices"
	"strings"
	"time"
	"unicode/utf8"
)

// Service is the help desk. Every method takes the organization explicitly: the desk lives under the tenant rules of
// its store (RLS in Postgres).
type Service struct {
	Store    Store
	Library  Library
	Answerer Answerer
	// Audit records an event of the desk (action: desk.question_asked, desk.answered_by_agent, desk.escalated,
	// desk.answered_by_person, desk.marked_wrong, desk.settings_changed). May be nil.
	Audit func(ctx context.Context, org, actor, action, entity, id string, details map[string]any)
	// Notify tells the asker that a person answered their question (live event). May be nil.
	Notify func(ctx context.Context, org string, q Question)
	Now    func() time.Time
	// InForce reports whether a published document is past its review date or was replaced: expired=true means the
	// agent must never cite it. May be nil (every document counts as in force).
	InForce func(ctx context.Context, org, path string) (expired bool)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, entity, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, entity, id, d)
	}
}

func newID() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return "dq_" + hex.EncodeToString(b)
}

// ---- settings ----

// Settings returns the desk of a department (off when it was never configured).
func (s *Service) Settings(ctx context.Context, org, office string) (Settings, error) {
	st, ok, err := s.Store.GetSettings(ctx, org, office)
	if err != nil {
		return Settings{}, err
	}
	if !ok {
		return Settings{OfficeID: office, Paths: []string{}}, nil
	}
	if st.Paths == nil {
		st.Paths = []string{}
	}
	return st, nil
}

// Enabled returns the departments with the desk turned on.
func (s *Service) Enabled(ctx context.Context, org string) ([]Settings, error) {
	return s.Store.ListEnabled(ctx, org)
}

// SettingsInput is what the department's responsible sends.
type SettingsInput struct {
	Enabled bool     `json:"enabled"`
	AgentID string   `json:"agent_id"`
	Paths   []string `json:"paths"`
}

// SetSettings validates and saves the desk of a department. agentOK tells whether an agent works for the department
// (the caller owns that rule: it lives in the offices model). Turning the desk on needs an agent.
func (s *Service) SetSettings(ctx context.Context, org, office, officeName, actor string, in SettingsInput, agentOK func(id string) bool) (Settings, error) {
	in.AgentID = strings.TrimSpace(in.AgentID)
	if in.Enabled && in.AgentID == "" {
		return Settings{}, ErrInvalid
	}
	if in.AgentID != "" && (agentOK == nil || !agentOK(in.AgentID)) {
		return Settings{}, ErrInvalid
	}
	if len(in.Paths) > MaxPaths {
		return Settings{}, ErrInvalid
	}
	var paths []string
	for _, p := range in.Paths {
		c, err := s.Library.CheckPath(ctx, org, office, p)
		if err != nil {
			return Settings{}, err
		}
		if !slices.Contains(paths, c) {
			paths = append(paths, c)
		}
	}
	if in.Enabled { // the default folder exists so people know where to drop documents
		if _, err := s.Library.EnsureFolder(ctx, org, office, officeName); err != nil {
			return Settings{}, err
		}
	}
	st := Settings{OfficeID: office, Enabled: in.Enabled, AgentID: in.AgentID, Paths: paths, UpdatedBy: actor, UpdatedAt: s.now()}
	if st.Paths == nil {
		st.Paths = []string{}
	}
	if err := s.Store.PutSettings(ctx, org, st); err != nil {
		return Settings{}, err
	}
	s.audit(ctx, org, actor, "desk.settings_changed", "office", office, map[string]any{"enabled": st.Enabled, "agent_id": st.AgentID, "published_paths": len(st.Paths)})
	return st, nil
}

// ---- asking ----

// Ask is a person asking a department. It never returns another person's data: the result is the asker's own question
// with the answer (or the note that it was passed to a person).
func (s *Service) Ask(ctx context.Context, org, office, officeName string, who Person, text string) (Question, error) {
	text, err := cleanText(text, MaxQuestion)
	if err != nil {
		return Question{}, err
	}
	st, ok, err := s.Store.GetSettings(ctx, org, office)
	if err != nil {
		return Question{}, err
	}
	if !ok || !st.Enabled {
		return Question{}, ErrNotFound // a desk that is off answers like a department that has none
	}
	now := s.now()
	if n, err := s.Store.CountSince(ctx, org, who.ID, now.Add(-time.Hour)); err != nil {
		return Question{}, err
	} else if n >= PerHour {
		return Question{}, ErrRateLimited
	}
	if n, err := s.Store.CountSince(ctx, org, who.ID, now.Add(-24*time.Hour)); err != nil {
		return Question{}, err
	} else if n >= PerDay {
		return Question{}, ErrRateLimited
	}
	q := Question{ID: newID(), OfficeID: office, AskerID: who.ID, AskerName: who.Name, Text: text, AgentID: st.AgentID, Cites: []string{}, CreatedAt: now}
	s.audit(ctx, org, who.ID, "desk.question_asked", "office", office, map[string]any{"question_id": q.ID})

	out, reason := s.answer(ctx, org, st, officeName, text)
	if out.Escalate || reason != "" {
		q.Status, q.Reason = StatusEscalated, reason
		if q.Reason == "" {
			q.Reason = ReasonNotInDocs
		}
	} else {
		q.Status, q.Answer, q.Cites = StatusAnsweredAgent, out.Text, out.Cites
		t := now
		q.AnsweredAt = &t
	}
	if err := s.Store.AddQuestion(ctx, org, q); err != nil {
		return Question{}, err
	}
	if q.Status == StatusEscalated {
		s.audit(ctx, org, who.ID, "desk.escalated", "office", office, map[string]any{"question_id": q.ID, "reason": q.Reason})
	} else {
		s.audit(ctx, org, st.AgentID, "desk.answered_by_agent", "office", office, map[string]any{"question_id": q.ID, "cites": len(q.Cites)})
	}
	return q, nil
}

// answer decides one question: the agent's answer, or why a person must answer it. reason != "" means «pass it on».
func (s *Service) answer(ctx context.Context, org string, st Settings, officeName, text string) (AnswerOutput, string) {
	if LooksSensitive(text) {
		return AnswerOutput{}, ReasonSensitive
	}
	docs, err := s.Library.Published(ctx, org, st.OfficeID, st.Paths)
	if err != nil {
		return AnswerOutput{}, ReasonUnavailable
	}
	if len(docs) == 0 {
		return AnswerOutput{}, ReasonNoDocs
	}
	if s.InForce != nil {
		live := make([]Doc, 0, len(docs))
		for _, d := range docs {
			if !s.InForce(ctx, org, d.Path) {
				live = append(live, d)
			}
		}
		if len(live) == 0 {
			return AnswerOutput{}, ReasonExpired
		}
		docs = live
	}
	passages := Passages(docs, text)
	if len(passages) == 0 {
		return AnswerOutput{}, ReasonNotInDocs
	}
	if s.Answerer == nil {
		return AnswerOutput{}, ReasonUnavailable
	}
	out, err := s.Answerer.Answer(ctx, org, AnswerInput{OfficeID: st.OfficeID, OfficeName: officeName, AgentID: st.AgentID, Question: text, Passages: passages})
	if err != nil {
		return AnswerOutput{}, ReasonUnavailable
	}
	out.Text = strings.TrimSpace(out.Text)
	if out.Escalate || out.Text == "" {
		return AnswerOutput{}, firstNonEmpty(out.Reason, ReasonNotInDocs)
	}
	// An answer must rest on the documents it was given: only the names the agent was handed count, and an answer
	// without a single valid citation is not an answer.
	given := map[string]bool{}
	for _, p := range passages {
		given[p.Doc] = true
	}
	var cites []string
	for _, c := range out.Cites {
		c = strings.TrimSpace(c)
		if given[c] && !slices.Contains(cites, c) {
			cites = append(cites, c)
		}
	}
	if len(cites) == 0 {
		return AnswerOutput{}, ReasonNotInDocs
	}
	out.Cites = cites
	return out, ""
}

func firstNonEmpty(a, b string) string {
	if a != "" {
		return a
	}
	return b
}

// Mine lists the questions a person asked (newest first).
func (s *Service) Mine(ctx context.Context, org, person string) ([]Question, error) {
	qs, err := s.Store.ByAsker(ctx, org, person, 100)
	if err != nil {
		return nil, err
	}
	return qs, nil
}

// ForOffice lists a department's questions. status "" = all.
func (s *Service) ForOffice(ctx context.Context, org, office, status string) ([]Question, error) {
	return s.Store.ByOffice(ctx, org, office, status, 200)
}

// Waiting lists the questions waiting for a person, oldest first.
func (s *Service) Waiting(ctx context.Context, org string) ([]Question, error) {
	return s.Store.Escalated(ctx, org)
}

// Answer is a person of the department answering a question that was passed to them.
func (s *Service) HumanAnswer(ctx context.Context, org, office string, who Person, id, text string) (Question, error) {
	text = strings.TrimSpace(strings.ReplaceAll(text, "\r", ""))
	if text == "" || utf8.RuneCountInString(text) > MaxAnswer {
		return Question{}, ErrInvalid
	}
	q, err := s.question(ctx, org, office, id)
	if err != nil {
		return Question{}, err
	}
	if q.Status != StatusEscalated {
		return Question{}, ErrInvalid // already answered
	}
	now := s.now()
	q.Status, q.Answer, q.AnsweredBy, q.AnsweredByName, q.AnsweredAt = StatusAnsweredPerson, text, who.ID, who.Name, &now
	if err := s.Store.UpdateQuestion(ctx, org, q); err != nil {
		return Question{}, err
	}
	s.audit(ctx, org, who.ID, "desk.answered_by_person", "office", office, map[string]any{"question_id": q.ID})
	if s.Notify != nil {
		s.Notify(ctx, org, q)
	}
	return q, nil
}

// question returns a question of the department (a question of another department is not found).
func (s *Service) question(ctx context.Context, org, office, id string) (Question, error) {
	q, err := s.Store.GetQuestion(ctx, org, id)
	if err != nil {
		if errors.Is(err, ErrNotFound) {
			return Question{}, ErrNotFound
		}
		return Question{}, err
	}
	if q.OfficeID != office {
		return Question{}, ErrNotFound
	}
	return q, nil
}

// MarkWrong flags an answer of the agent as wrong, with what it should have said. The caller turns it into a case of
// the agent's employee test when it wants (makeCase) and passes the id back through SetCase.
func (s *Service) MarkWrong(ctx context.Context, org, office string, who Person, id, note string) (Question, error) {
	q, err := s.question(ctx, org, office, id)
	if err != nil {
		return Question{}, err
	}
	if q.Status != StatusAnsweredAgent {
		return Question{}, ErrInvalid // only the agent's answers are marked
	}
	q.Wrong, q.WrongNote = true, clip(strings.TrimSpace(note), 600)
	if err := s.Store.UpdateQuestion(ctx, org, q); err != nil {
		return Question{}, err
	}
	s.audit(ctx, org, who.ID, "desk.marked_wrong", "office", office, map[string]any{"question_id": q.ID})
	return q, nil
}

// SetCase records the employee-test case a wrong answer was turned into.
func (s *Service) SetCase(ctx context.Context, org string, q Question, caseID string) (Question, error) {
	q.CaseID = caseID
	return q, s.Store.UpdateQuestion(ctx, org, q)
}

// Get returns one question of a department.
func (s *Service) Get(ctx context.Context, org, office, id string) (Question, error) {
	return s.question(ctx, org, office, id)
}
