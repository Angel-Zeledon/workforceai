// Package desk is the department help desk, «Ventanilla» (docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md,
// change 1): any person of the company can ask a department (RR. HH., Legal, Contabilidad...) a question without being
// a member of it and without seeing its private work.
//
// The department turns its desk on, picks the agent that answers and PUBLISHES the documents it may use (the folder
// «Publicado para la ventanilla» of its office and any other file or folder inside the office). The agent answers ONLY
// from those documents and cites them; when the answer is not there, when the question is personal or sensitive, or when
// the agent cannot answer now, the question is passed to a person of the department: it lands in the department's
// «Te necesitan», the person answers and the asker gets the answer.
//
// Isolation, enforced here and not by the screen:
//
//   - What the agent receives is built in this package from the published documents and the question: no memory, no
//     history, no files, no other conversation of the department (Answerer, a port with no way to ask for more).
//   - What a document the department did not publish can never reach the agent: Library.Published returns only the
//     published ones, and every citation the agent returns is checked against the documents it was given.
//   - The asker only ever reads their own questions, the answer and the NAMES of the cited documents.
//   - Rate limited per person (PerHour, PerDay) and audited: question asked, answered by the agent, passed to a
//     person, answered by a person, marked as wrong.
package desk

import (
	"context"
	"errors"
	"strings"
	"time"
	"unicode/utf8"
)

// Limits.
const (
	PublishedFolder = "Publicado para la ventanilla" // the default folder of published documents, inside the office folder
	MaxQuestion     = 800                            // runes
	MaxAnswer       = 4000                           // runes of a person's answer
	MaxPaths        = 200                            // published paths per department
	PerHour         = 10                             // questions per person and hour
	PerDay          = 40                             // questions per person and day
)

// Statuses of a question.
const (
	StatusAnsweredAgent  = "answered_agent"  // respondida por el agente
	StatusEscalated      = "escalated"       // pasada a una persona (waiting)
	StatusAnsweredPerson = "answered_person" // respondida por una persona
)

// Reasons a question was passed to a person.
const (
	ReasonNotInDocs   = "not_in_docs" // the published documents do not answer it
	ReasonNoDocs      = "no_docs"     // the department has published nothing yet
	ReasonSensitive   = "sensitive"   // personal or sensitive: a person answers it
	ReasonExpired     = "expired"     // every document that answers it is past its review date: a person answers it
	ReasonUnavailable = "unavailable" // the agent could not answer now (paused, limit, runtime down)
)

var (
	ErrInvalid     = errors.New("invalid")
	ErrNotFound    = errors.New("not found")
	ErrForbidden   = errors.New("forbidden")
	ErrRateLimited = errors.New("too many questions")
	// ErrUnavailable is what an Answerer returns when the agent cannot answer now: the question goes to a person.
	ErrUnavailable = errors.New("the agent cannot answer now")
)

// Settings is the desk of one department.
type Settings struct {
	OfficeID string `json:"office_id"`
	Enabled  bool   `json:"enabled"`
	// AgentID is the agent that answers (an agent of the department).
	AgentID string `json:"agent_id"`
	// Paths are what the department publishes besides the default folder: files or folders inside its office folder.
	Paths     []string  `json:"paths"`
	UpdatedBy string    `json:"updated_by,omitempty"`
	UpdatedAt time.Time `json:"updated_at"`
}

// Question is one question of a person to a department.
type Question struct {
	ID       string `json:"id"`
	OfficeID string `json:"office_id"`
	AskerID  string `json:"asker_id,omitempty"`
	// AskerName is shown to the department, never to other askers.
	AskerName string `json:"asker_name,omitempty"`
	Text      string `json:"text"`
	Status    string `json:"status"`
	// Reason is why it was passed to a person (empty when the agent answered).
	Reason string `json:"reason,omitempty"`
	Answer string `json:"answer,omitempty"`
	// Cites are the NAMES of the published documents the answer rests on (never paths).
	Cites   []string `json:"cites"`
	AgentID string   `json:"agent_id,omitempty"`
	// AnsweredBy is the person who answered an escalated question.
	AnsweredBy     string `json:"answered_by,omitempty"`
	AnsweredByName string `json:"answered_by_name,omitempty"`
	// Wrong: the department marked the answer as wrong (WrongNote says what it should have said); CaseID is the case
	// of the agent's employee test it was turned into.
	Wrong      bool       `json:"wrong,omitempty"`
	WrongNote  string     `json:"wrong_note,omitempty"`
	CaseID     string     `json:"case_id,omitempty"`
	CreatedAt  time.Time  `json:"created_at"`
	AnsweredAt *time.Time `json:"answered_at,omitempty"`
}

// Person is who asks or answers.
type Person struct {
	ID   string
	Name string
}

// Store keeps the settings and the questions of every organization.
type Store interface {
	GetSettings(ctx context.Context, org, office string) (Settings, bool, error)
	PutSettings(ctx context.Context, org string, s Settings) error
	// ListEnabled returns the departments with the desk turned on.
	ListEnabled(ctx context.Context, org string) ([]Settings, error)

	AddQuestion(ctx context.Context, org string, q Question) error
	GetQuestion(ctx context.Context, org, id string) (Question, error)
	UpdateQuestion(ctx context.Context, org string, q Question) error
	// ByOffice lists a department's questions, newest first ("" = every status), at most limit.
	ByOffice(ctx context.Context, org, office, status string, limit int) ([]Question, error)
	// ByAsker lists the questions one person asked, newest first.
	ByAsker(ctx context.Context, org, asker string, limit int) ([]Question, error)
	// Escalated lists every question waiting for a person, oldest first.
	Escalated(ctx context.Context, org string) ([]Question, error)
	// CountSince counts the questions one person asked since a moment.
	CountSince(ctx context.Context, org, asker string, since time.Time) (int, error)
}

// Doc is one published document with its readable text.
type Doc struct {
	Name string
	Path string
	Text string
}

// Library reads the drive on behalf of the desk. It is the ONLY door to the department's files.
type Library interface {
	// Published returns the documents the department publishes: everything under the default folder plus the given
	// paths (files or folders). Nothing outside the office folder is ever returned.
	Published(ctx context.Context, org, office string, paths []string) ([]Doc, error)
	// CheckPath validates a path the department wants to publish (it exists and is inside the office folder) and
	// returns it normalised.
	CheckPath(ctx context.Context, org, office, path string) (string, error)
	// EnsureFolder creates the default folder of published documents and returns its path.
	EnsureFolder(ctx context.Context, org, office, displayName string) (string, error)
}

// Passage is a piece of a published document handed to the agent.
type Passage struct {
	Doc  string `json:"doc"`
	Text string `json:"text"`
}

// AnswerInput is EVERYTHING the answering agent gets: its identity, the question and the passages. There is no field
// for memory, history or files on purpose.
type AnswerInput struct {
	OfficeID   string
	OfficeName string
	AgentID    string
	Question   string
	Passages   []Passage
}

// AnswerOutput is what the agent returns. Escalate means «pass it to a person».
type AnswerOutput struct {
	Text     string
	Cites    []string
	Escalate bool
	Reason   string
}

// Answerer asks the agent. It returns ErrUnavailable when the agent cannot answer now.
type Answerer interface {
	Answer(ctx context.Context, org string, in AnswerInput) (AnswerOutput, error)
}

// cleanText normalises what a person typed.
func cleanText(s string, max int) (string, error) {
	s = strings.Join(strings.Fields(strings.ReplaceAll(s, "\r", "")), " ")
	if s == "" || utf8.RuneCountInString(s) > max {
		return "", ErrInvalid
	}
	return s, nil
}

func clip(s string, n int) string {
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}
