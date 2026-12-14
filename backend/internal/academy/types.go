// Package academy is the training centre: learning progress per person, the certification exams (30 random questions
// of a server-side bank, 60 minutes by the server clock, 24 right to pass, retry 24 hours after a fail) and the
// certificates with a publicly verifiable code (docs/superpowers/specs/2026-12-06-capacitacion-y-certificaciones-design.md).
package academy

import (
	"errors"
	"fmt"
	"time"
)

// The rules of the exam (the same for the three certifications).
const (
	ExamQuestions = 30
	ExamMinutes   = 60
	PassMark      = 24
	// SubmitMargin is how long after ends_at the server still accepts saved answers and a submit (slow networks).
	SubmitMargin = 60 * time.Second
	// RetryAfter is the wait between a failed attempt and the next one.
	RetryAfter = 24 * time.Hour
)

// Cert describes one certification of the catalogue.
type Cert struct {
	ID    string
	Title string
	Level string
	// Retired: the certification is no longer sat (no exam), but the certificates already issued stay valid and
	// verifiable. The employee route became a short training with a completion record (training.go).
	Retired bool
}

// Certs are the three certifications, one per level of view of the corporate.
var Certs = []Cert{
	{ID: "empleado", Title: "Usuario certificado de mymlflow Oficinas", Level: "fundamentos", Retired: true},
	{ID: "lider", Title: "Líder de departamento certificado", Level: "asociado"},
	{ID: "direccion", Title: "Administrador certificado de mymlflow Oficinas", Level: "experto"},
}

// CertByID returns the certification with that id.
func CertByID(id string) (Cert, bool) {
	for _, c := range Certs {
		if c.ID == id {
			return c, true
		}
	}
	return Cert{}, false
}

// CertInfo is one entry of GET /academy/certifications.
type CertInfo struct {
	ID        string `json:"id"`
	Title     string `json:"title"`
	Level     string `json:"level"`
	Questions int    `json:"questions"`
	Minutes   int    `json:"minutes"`
	Pass      int    `json:"pass"`
	// Available is false while the question bank of the certification is missing or invalid (or it is retired).
	Available bool `json:"available"`
	// Retired is true for a certification that is no longer sat; the certificates already issued stay valid.
	Retired bool `json:"retired,omitempty"`
}

// Item is one question of an exam as stored: the options in the order shown and the index (in that order) of the
// right one. It never travels to the browser.
type Item struct {
	ID      string   `json:"id"`
	Module  string   `json:"module"`
	Q       string   `json:"q"`
	Options []string `json:"options"`
	Correct int      `json:"correct"`
}

// Exam is one attempt.
type Exam struct {
	ID          string     `json:"id"`
	UserID      string     `json:"user_id"`
	Cert        string     `json:"cert"`
	Items       []Item     `json:"items"`
	Answers     []*int     `json:"answers"` // index shown, nil = not answered
	StartedAt   time.Time  `json:"started_at"`
	EndsAt      time.Time  `json:"ends_at"`
	SubmittedAt *time.Time `json:"submitted_at,omitempty"`
	Score       int        `json:"score"`
	Passed      bool       `json:"passed"`
}

// Certificate is the proof of a passed exam.
type Certificate struct {
	Code     string    `json:"code"`
	UserID   string    `json:"user_id"`
	Cert     string    `json:"cert"`
	FullName string    `json:"full_name"`
	IssuedAt time.Time `json:"issued_at"`
	ExamID   string    `json:"exam_id"`
}

// ProgressRow is one completed unit.
type ProgressRow struct {
	UserID string
	Unit   string
	DoneAt time.Time
}

// Errors the API maps to statuses.
var (
	// ErrNotAvailable: the question bank of that certification is not installed (409).
	ErrNotAvailable = errors.New("academy: certification not available")
	// ErrAlreadyPassed: the person already holds the certification (409).
	ErrAlreadyPassed = errors.New("academy: already passed")
	// ErrTrainingIncomplete: the person has not finished every unit of the training yet (409).
	ErrTrainingIncomplete = errors.New("academy: training not finished")
	// ErrClosed: the exam was submitted or its time (plus the margin) ran out (409).
	ErrClosed = errors.New("academy: exam closed")
)

// TooSoonError is returned when a failed attempt is still within the 24 hours (429).
type TooSoonError struct{ RetryAt time.Time }

func (e *TooSoonError) Error() string {
	return fmt.Sprintf("academy: retry after %s", e.RetryAt.Format(time.RFC3339))
}
