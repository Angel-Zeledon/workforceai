package extdocs

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"
)

// Connector is the door to one source. Everything a connector returns is already plain: provider text never leaves it.
// Implementations: Graph (Microsoft 365, graph.go) and DriveAPI (Google Drive, gdrive.go).
type Connector interface {
	// Check proves the credentials work (a token is obtained and one cheap call is answered).
	Check(ctx context.Context) error
	// Scopes lists what is read in separate delta rounds (Microsoft: the drives; Google: one).
	Scopes(ctx context.Context) ([]string, error)
	// Delta returns one page of changes after cursor ("" = the first, full round). Items arrive complete: with
	// their readers and their sensitivity labels.
	Delta(ctx context.Context, scope, cursor string) (DeltaPage, error)
	// Item reads one document again (labels or readers changed without the content changing). ErrGone when it is not there.
	Item(ctx context.Context, id string) (Item, error)
	// Readers reads who can read a document now.
	Readers(ctx context.Context, id string) ([]string, error)
	// Content downloads the text of a document (empty when the format has none).
	Content(ctx context.Context, it Item) (string, error)
	// Identity fetches, live, what a person is for this source: the address, the directory id, the groups.
	Identity(ctx context.Context, email string) (Identity, error)
	// CanRead asks the source whether this person can read the document right now. ErrGone / false = no.
	CanRead(ctx context.Context, id, email string, who Identity) (bool, error)
}

// Limits of what is downloaded.
const (
	// MaxDownload is the largest file whose text is read; a bigger one is indexed by its name only.
	MaxDownload = 20 << 20
	// maxPages bounds a paged listing so a hostile or broken source cannot loop forever.
	maxPages = 500
)

// httpDoer is the part of http.Client the connectors use (tests pass a fake server's client).
type httpDoer interface {
	Do(*http.Request) (*http.Response, error)
}

// statusErr turns an HTTP status into one of the package errors.
func statusErr(code int) error {
	switch {
	case code == http.StatusUnauthorized || code == http.StatusForbidden:
		return ErrAuth
	case code == http.StatusNotFound || code == http.StatusGone:
		return ErrGone
	default:
		return ErrUnavailable
	}
}

// readCapped reads at most max bytes; ok is false when the body was longer (it is then dropped).
func readCapped(r io.Reader, max int64) ([]byte, bool, error) {
	b, err := io.ReadAll(io.LimitReader(r, max+1))
	if err != nil {
		return nil, false, err
	}
	if int64(len(b)) > max {
		return nil, false, nil
	}
	return b, true, nil
}

// tokenCache keeps an access token until shortly before it expires.
type tokenCache struct {
	tok string
	exp time.Time
}

func (c *tokenCache) get(now time.Time) (string, bool) {
	if c.tok != "" && now.Before(c.exp.Add(-time.Minute)) {
		return c.tok, true
	}
	return "", false
}

func (c *tokenCache) set(tok string, ttl time.Duration, now time.Time) {
	c.tok, c.exp = tok, now.Add(ttl)
}

func lowerAll(in []string) []string {
	out := make([]string, 0, len(in))
	for _, s := range in {
		if s = strings.ToLower(strings.TrimSpace(s)); s != "" {
			out = append(out, s)
		}
	}
	return out
}

func uniq(in []string) []string {
	seen := map[string]bool{}
	out := make([]string, 0, len(in))
	for _, s := range in {
		if s != "" && !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	return out
}

func errf(base error, format string, a ...any) error {
	return fmt.Errorf("%w: %s", base, fmt.Sprintf(format, a...))
}
