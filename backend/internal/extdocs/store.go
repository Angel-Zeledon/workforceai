package extdocs

import (
	"context"
	"time"
)

// Store keeps connections, cursors, documents and passages. Every call is bound to one organization.
type Store interface {
	// Connections
	Connection(ctx context.Context, org string, p Provider) (Connection, error) // ErrNotFound
	Connections(ctx context.Context, org string) ([]Connection, error)
	SaveConnection(ctx context.Context, c Connection) error
	// DeleteConnection removes the connection, its cursors, documents and passages.
	DeleteConnection(ctx context.Context, org string, p Provider) error
	SetSyncResult(ctx context.Context, org string, p Provider, at time.Time, errCode string) error

	// Cursors
	Cursor(ctx context.Context, org string, p Provider, scope string) (string, error)
	SetCursor(ctx context.Context, org string, p Provider, scope, cursor string) error

	// Documents
	Doc(ctx context.Context, org string, p Provider, id string) (Document, error) // ErrNotFound
	// PutDoc writes the document and replaces its passages (nil keeps the ones it has; an empty non-nil slice drops them).
	PutDoc(ctx context.Context, d Document, passages []Passage) error
	// SetReaders changes who can read a document, nothing else.
	SetReaders(ctx context.Context, org string, p Provider, id string, readers []string, at time.Time) error
	DeleteDoc(ctx context.Context, org string, p Provider, id string) error
	Children(ctx context.Context, org string, p Provider, parent string) ([]string, error)
	// StaleReaders lists documents whose readers were last read before cutoff, oldest first.
	StaleReaders(ctx context.Context, org string, p Provider, cutoff time.Time, limit int) ([]Document, error)
	// ByLabel lists documents that carry a label (to apply a new policy).
	WithLabels(ctx context.Context, org string, p Provider) ([]Document, error)
	// Counts of what is indexed.
	Stats(ctx context.Context, org string, p Provider) (Stats, error)
	// List returns the documents the keys can read, newest first.
	List(ctx context.Context, org string, p Provider, keys []string, limit int) ([]Document, error)

	// Search legs. keys are the principal keys of whoever asks: a passage of a document none of whose readers is in
	// keys is never scored, counted nor returned.
	Keyword(ctx context.Context, org string, p Provider, keys []string, query string, limit int) ([]Found, error)
	Candidates(ctx context.Context, org string, p Provider, keys []string, model string, limit int) ([]Candidate, error)
	Passage(ctx context.Context, org string, p Provider, docID string, idx int) (Document, Passage, error)

	// Office groups: the group(s) at the source that stand for a department when nobody asks (a scheduled run).
	OfficeGroups(ctx context.Context, org string, p Provider, office string) ([]string, error)
	SetOfficeGroups(ctx context.Context, org string, p Provider, office string, groups []string) error
}

// Stats counts the indexed documents.
type Stats struct {
	Indexed  int
	Excluded int
	// Labels counts the documents per label seen on them.
	Labels map[string]int
}

// Found is a passage matched by the keyword leg, best first.
type Found struct {
	DocID string
	Idx   int
	Score float64
}

// Candidate is a passage with its vector.
type Candidate struct {
	DocID string
	Idx   int
	Vec   []float32
}
