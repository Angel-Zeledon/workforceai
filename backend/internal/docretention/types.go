// Package docretention is the retention of documents BY TYPE (audit datos-y-conocimiento #4): a corporation keeps invoices
// for ten years, CVs for two and contracts for N years after they end, and those periods are fixed by the law and signed by
// Legal, Finance and Compliance, not by one number for every file.
//
//   - Document types (invoice, CV, contract...) are defined by the compliance function. A type says WHEN its clock starts:
//     when the file was created, when it was last modified, or on an explicit event date (end of the contract, leaving date
//     of the employee), which a person enters when classifying the file. A file whose clock has not started is never deleted.
//   - A policy fixes, for a type and a department (or for the whole company), a RETAIN period (the obligation to keep: the
//     file is destroyed once it is over, and never before) and optionally a MAX period (a privacy limit: the file must not
//     be kept longer than that).
//   - Policies go DOWN the department tree. For retention «the strictest» is not the shortest number: deleting too early is
//     the irreversible mistake (a lost invoice is a fine, a kept CV is a lighter breach), so the longest RETAIN of the whole
//     branch wins and a department can only lengthen what a department above it set. A privacy MAX goes the other way (the
//     shortest MAX of the branch wins, because it is a mandatory deletion date). When the two meet (MAX shorter than RETAIN)
//     the rule is a CONFLICT: the file is kept, listed for Compliance to resolve, and nothing is deleted.
//   - Classification: an explicit choice of a person (with the event date) beats a tag «doctype:<id>» on the file, which
//     beats a rule of the folder (inherited by its subfolders). Suggestions by file name are only suggestions: nothing is
//     ever deleted on a guess.
//   - The janitor applies the policies with the legal hold (internal/legalhold) as an absolute veto, re-checked at the moment
//     of deleting; it moves files to the trash (recoverable, as every deletion of the drive), a preview says before what
//     would go, and every deletion is audited and kept in a log that lists what, why, under which rule and when.
package docretention

import (
	"fmt"
	"slices"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Start events of a type.
const (
	StartCreated  = "created"  // the day the file was created
	StartModified = "modified" // the day it was last modified
	StartEvent    = "event"    // an explicit date (end of contract, leaving date), entered when classifying
)

// StartEvents in the order of the screen.
var StartEvents = []string{StartCreated, StartModified, StartEvent}

// Sources of the type of a file.
const (
	SourceExplicit = "explicit" // a person chose it
	SourceTag      = "tag"      // the file carries the tag doctype:<id>
	SourceFolder   = "folder"   // a rule of its folder (or of a folder above)
)

// TagPrefix is the file tag that classifies a file: doctype:<type id>.
const TagPrefix = "doctype:"

// States of a file in a plan.
const (
	StateNotDue   = "not_due"       // the retention period is not over
	StateDue      = "due"           // over: the janitor will move it to the trash
	StateHeld     = "held"          // over, but a legal hold keeps it
	StateConflict = "conflict"      // the rules of the branch contradict each other: kept for Compliance to resolve
	StateWaiting  = "waiting_event" // the type starts on an event and nobody entered its date yet
)

// Limits.
const (
	MaxDays      = 36500 // a hundred years
	NameMax      = 80
	NoteMax      = 300
	MaxTypes     = 200
	MaxKeywords  = 20
	DefaultBatch = 2000
	SampleMax    = 200
)

// Errors (wrapping the errors of domain, so the API picks the status).
var (
	ErrInvalid  = domain.ErrInvalid
	ErrNotFound = domain.ErrNotFound
)

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", ErrInvalid, fmt.Sprintf(format, a...))
}

// DocType is a class of document.
type DocType struct {
	ID          string    `json:"id"`
	Name        string    `json:"name"`
	Description string    `json:"description"`
	StartEvent  string    `json:"start_event"`
	Keywords    []string  `json:"keywords"` // words of a file name that suggest this type (never enough to delete)
	Archived    bool      `json:"archived"`
	CreatedBy   string    `json:"created_by"`
	CreatedAt   time.Time `json:"created_at"`
}

// Policy is what a department (OfficeID "" = the whole company) requires for a type.
type Policy struct {
	OfficeID   string    `json:"office_id"`
	TypeID     string    `json:"type_id"`
	RetainDays int       `json:"retain_days"` // 0: this level requires nothing
	MaxDays    int       `json:"max_days"`    // 0: no privacy limit at this level
	Note       string    `json:"note"`
	SetBy      string    `json:"set_by"`
	SetAt      time.Time `json:"set_at"`
}

// Settings of the janitor of an organization.
type Settings struct {
	Enabled    bool       `json:"enabled"`
	UpdatedBy  string     `json:"updated_by"`
	UpdatedAt  time.Time  `json:"updated_at"`
	LastRunAt  *time.Time `json:"last_run_at,omitempty"`
	LastResult *RunResult `json:"last_result,omitempty"`
}

// FolderRule classifies a folder (and the folders below it).
type FolderRule struct {
	FolderID string    `json:"folder_id"`
	TypeID   string    `json:"type_id"`
	SetBy    string    `json:"set_by"`
	SetAt    time.Time `json:"set_at"`
}

// Class is the explicit classification of one file.
type Class struct {
	FileID    string     `json:"file_id"`
	TypeID    string     `json:"type_id"`
	EventDate *time.Time `json:"event_date,omitempty"`
	SetBy     string     `json:"set_by"`
	SetAt     time.Time  `json:"set_at"`
}

// File is a live file of the drive with what the plan needs. The store fills OfficeID (the department whose folder holds
// it, "" outside any department), FolderType (the type of the nearest folder rule), Class and Held.
type File struct {
	ID         string
	Name       string
	FolderPath string
	Tags       []string
	CreatedAt  time.Time
	UpdatedAt  time.Time
	OfficeID   string
	FolderType string
	Class      *Class
	// Held: a legal hold covers the file (by the people who wrote it or by the department of its folder).
	Held bool
}

// Rule is the effective rule of a type in a department after the policies came down the tree.
type Rule struct {
	RetainDays int `json:"retain_days"`
	MaxDays    int `json:"max_days"`
	// DeleteAfterDays is when the file is destroyed (0: never).
	DeleteAfterDays int  `json:"delete_after_days"`
	Conflict        bool `json:"conflict"`
	// From lists the departments that contributed ("" = the whole company), for the explanation on screen.
	From []string `json:"from"`
}

// Effective combines the policies of a branch (root first; the first element "" is the whole company). The longest RETAIN
// wins, the shortest MAX wins, and a MAX shorter than the RETAIN is a conflict that deletes nothing.
func Effective(chain []string, policies map[string]Policy) Rule {
	var r Rule
	for _, office := range chain {
		p, ok := policies[office]
		if !ok || (p.RetainDays == 0 && p.MaxDays == 0) {
			continue
		}
		r.From = append(r.From, office)
		if p.RetainDays > r.RetainDays {
			r.RetainDays = p.RetainDays
		}
		if p.MaxDays > 0 && (r.MaxDays == 0 || p.MaxDays < r.MaxDays) {
			r.MaxDays = p.MaxDays
		}
	}
	switch {
	case r.MaxDays > 0 && r.RetainDays > r.MaxDays:
		r.Conflict = true
	case r.MaxDays > 0:
		r.DeleteAfterDays = r.MaxDays
	default:
		r.DeleteAfterDays = r.RetainDays
	}
	return r
}

// Normalize maps the General office to the whole company ("") and trims.
func Normalize(office string) string {
	office = strings.TrimSpace(office)
	if office == "general" {
		return ""
	}
	return office
}

// ValidatePolicy checks the numbers of one level.
func ValidatePolicy(p Policy) error {
	if p.RetainDays < 0 || p.MaxDays < 0 || p.RetainDays > MaxDays || p.MaxDays > MaxDays {
		return invalid("the periods must be between 0 and %d days", MaxDays)
	}
	if p.RetainDays > 0 && p.MaxDays > 0 && p.MaxDays < p.RetainDays {
		return invalid("the limit to keep cannot be shorter than the period that must be kept")
	}
	if len([]rune(p.Note)) > NoteMax {
		return invalid("the note is too long")
	}
	return nil
}

// Entry is one file of a plan.
type Entry struct {
	FileID     string    `json:"file_id"`
	Name       string    `json:"name"`
	FolderPath string    `json:"folder_path"`
	TypeID     string    `json:"type_id"`
	TypeName   string    `json:"type_name"`
	Source     string    `json:"source"`
	OfficeID   string    `json:"office_id"`
	State      string    `json:"state"`
	Start      time.Time `json:"start"`
	DueAt      time.Time `json:"due_at"`
	AgeDays    int       `json:"age_days"`
	Rule       Rule      `json:"rule"`

	updatedAt time.Time
}

// Plan is what the janitor would do now.
type Plan struct {
	At      time.Time                 `json:"at"`
	Counts  map[string]int            `json:"counts"`
	ByType  map[string]map[string]int `json:"by_type"`
	Samples []Entry                   `json:"samples"`
	// Unclassified is how many live files have no type (they are never touched).
	Unclassified int `json:"unclassified"`
	// Truncated: the plan stopped at its bound; a real run continues the next time.
	Truncated bool `json:"truncated"`

	due []Entry
}

// RunResult says what a run did.
type RunResult struct {
	At        time.Time `json:"at"`
	DryRun    bool      `json:"dry_run"`
	Trashed   int       `json:"trashed"`
	Held      int       `json:"held"`
	Conflicts int       `json:"conflicts"`
	Capped    bool      `json:"capped"`
	OnHold    bool      `json:"on_hold"`
}

// LogEntry is the durable record of one deletion.
type LogEntry struct {
	ID         string    `json:"id"`
	RunID      string    `json:"run_id"`
	FileID     string    `json:"file_id"`
	FileName   string    `json:"file_name"`
	FolderPath string    `json:"folder_path"`
	TypeID     string    `json:"type_id"`
	TypeName   string    `json:"type_name"`
	OfficeID   string    `json:"office_id"`
	Source     string    `json:"source"`
	Rule       Rule      `json:"rule"`
	Start      time.Time `json:"start"`
	AgeDays    int       `json:"age_days"`
	At         time.Time `json:"at"`
	By         string    `json:"by"` // "janitor" or the person who ran it
}

func cleanKeywords(in []string) ([]string, error) {
	out := []string{}
	for _, k := range in {
		k = strings.ToLower(strings.TrimSpace(k))
		if k == "" {
			continue
		}
		if len([]rune(k)) < 2 || len([]rune(k)) > 30 {
			return nil, invalid("each keyword needs between 2 and 30 letters")
		}
		if !slices.Contains(out, k) {
			out = append(out, k)
		}
	}
	if len(out) > MaxKeywords {
		return nil, invalid("too many keywords")
	}
	return out, nil
}
