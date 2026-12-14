// Package entryask is the contract between the channels that bring people's questions in (Slack, the Gmail add-on, the
// public API acting as a user, and any later one such as Microsoft 365) and the platform's assistant. A channel maps
// its own identity to a platform user, then asks THIS: the platform answers exactly like the employee chat
// (/asistente) would for that person, with the same router, rights, quotas, budgets, DLP, kill switch and audit.
// The package only holds the types; internal/api implements Asker.
package entryask

import (
	"context"
	"time"
)

// Answer codes (Answer.Code): the channel turns them into a plain sentence in the person's language.
const (
	CodeNoAgent = "no_agent" // none of the allowed departments has an agent that covers it
	CodeNoRight = "forbidden"
	CodeLimit   = "limit" // the person's or the department's quota / budget
	CodeDLP     = "dlp"   // the text or a file carries data the company does not let out
	CodePaused  = "paused"
	CodeFailed  = "failed"
)

// Attachment is a file the person shared in the channel, already downloaded (bounded by the channel).
type Attachment struct {
	Name string
	Mime string
	Data []byte
}

// Question is what a channel asks on behalf of a person.
type Question struct {
	Org     string
	Channel string // slack | gmail | api: for the audit
	UserID  string // the platform user the channel identity maps to
	Text    string
	// OfficeIDs are the departments the channel is enabled for; only agents of these (and of the ones below) may answer.
	// Empty = nobody is answered.
	OfficeIDs []string
	// AnyOffice lifts the department list: every agent the person may use can answer (the public API of an app with no
	// department limit). Never set by a channel the administrator restricts per department.
	AnyOffice bool
	// Key makes a retried delivery post once.
	Key         string
	Attachments []Attachment
	// Wait bounds how long to wait for the reply (0 = do not wait).
	Wait time.Duration
}

// Answer is what comes back.
type Answer struct {
	Answered  bool // false: accepted but not finished (the answer will be in the app)
	Code      string
	AgentName string
	Text      string
	Sources   []string
	RequestID string
	// Notes are warnings to show with the answer (for example a file that was left out by the DLP rules).
	Notes []string
}

// Asker answers questions. Implemented by internal/api with the router of the employee chat.
type Asker interface {
	Ask(ctx context.Context, q Question) (Answer, error)
}

// Requester turns the text of an e-mail (or any message) into a request of a department, as the person: it is the
// same as the person writing «pedir a otro departamento», with the same rights and quotas.
type Requester interface {
	Request(ctx context.Context, org, userID, officeID, text string) (requestID string, err error)
}
