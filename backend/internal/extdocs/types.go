// Package extdocs reads the documents a company already keeps in Microsoft 365 (SharePoint, OneDrive) and Google Drive
// where they live, with the permissions of each person (owner decision 2026-12-07; docs/auditoria-negocio/datos-y-conocimiento.md).
//
// Nothing is copied into the company's drive. The index keeps, per document, its name, the link to the original, the
// text split in passages (to find it) and WHO CAN READ IT at the source. A search is answered for one person: the
// groups of that person are fetched live from the source, the passages whose readers do not include them are never
// ranked, and the best results are checked against the source again before they are shown (a document that was
// unshared a minute ago is dropped). A scheduled run with no person sees only what is shared with the group of the
// department or with the whole organization. A document with a sensitivity label stays out, with no text indexed,
// until an administrator allows that label.
package extdocs

import (
	"errors"
	"slices"
	"strings"
	"time"
)

// Provider names a source.
type Provider string

const (
	M365   Provider = "m365"   // SharePoint and OneDrive through Microsoft Graph
	Google Provider = "google" // Google Drive (My Drive and shared drives)
)

// Valid reports whether p is a known source.
func (p Provider) Valid() bool { return p == M365 || p == Google }

// Principal keys: who can read a document, and what a person is. A document is readable by a person when the two
// sets share at least one key.
const (
	// KeyAnyone: a link that works for anybody.
	KeyAnyone = "anyone"
	// KeyOrg: everybody in the company's Microsoft 365 directory ("people in your organization" links).
	KeyOrg = "org"
)

// UserKey is the key of a person's address.
func UserKey(email string) string { return "user:" + strings.ToLower(strings.TrimSpace(email)) }

// UserIDKey is the key of a person's directory id.
func UserIDKey(id string) string { return "user:" + strings.ToLower(strings.TrimSpace(id)) }

// GroupKey is the key of a group (its id or its address).
func GroupKey(ref string) string { return "group:" + strings.ToLower(strings.TrimSpace(ref)) }

// DomainKey is the key of a whole Google Workspace domain.
func DomainKey(d string) string { return "domain:" + strings.ToLower(strings.TrimSpace(d)) }

// Overlaps reports whether two key sets share a key.
func Overlaps(a, b []string) bool {
	for _, x := range a {
		if slices.Contains(b, x) {
			return true
		}
	}
	return false
}

// Document states.
const (
	StatusIndexed = "indexed" // the text is in the index
	StatusLabel   = "label"   // excluded: it carries a sensitivity label that nobody allowed; no text is kept
)

// Document is what the index knows of one document of a source.
type Document struct {
	Org      string
	Provider Provider
	ID       string // unique in the provider (Microsoft: "<drive>:<item>")
	Scope    string // the drive it was read from (delta scope)
	ParentID string
	Name     string
	Link     string
	Mime     string
	ETag     string // changes when the content does
	Modified time.Time
	Status   string
	Labels   []string // sensitivity labels found on it
	Readers  []string // principal keys that can read it at the source
	// PermsCheckedAt is when the readers were last read from the source.
	PermsCheckedAt time.Time
	IndexedAt      time.Time
}

// Passage is a piece of a document's text, with the vector used for search by meaning.
type Passage struct {
	Idx     int
	Heading string
	Page    int
	Text    string
	Vec     []float32
	Model   string
}

// Item is what a source reports about a document in a delta.
type Item struct {
	ID       string
	Scope    string
	ParentID string
	Name     string
	Link     string
	Mime     string
	ETag     string
	Size     int64
	Modified time.Time
	Deleted  bool
	Folder   bool
	Labels   []string
	Readers  []string
}

// DeltaPage is one page of changes. Next continues the same round; Final (when set) is the cursor for the next round.
type DeltaPage struct {
	Items []Item
	Next  string
	Final string
}

// Identity is what a person is for a source: their keys (address, directory id, groups, the organization).
type Identity struct {
	Keys []string
}

// Config is the part of a connection that is not secret.
type Config struct {
	// Microsoft 365
	TenantID string   `json:"tenant_id,omitempty"`
	ClientID string   `json:"client_id,omitempty"`
	SiteIDs  []string `json:"site_ids,omitempty"`  // sites to read; empty = every site
	DriveIDs []string `json:"drive_ids,omitempty"` // drives to read in addition (OneDrive of chosen people)
	// Google Drive
	SyncUser string   `json:"sync_user,omitempty"` // the administrator the service account acts as to read shared drives and groups
	Domain   string   `json:"domain,omitempty"`    // the company's Workspace domain
	LabelIDs []string `json:"label_ids,omitempty"` // Drive labels that mark a document as sensitive
	// AuthMode says how people's own permissions are enforced: app_only, prefer (default) or required (see delegated.go).
	AuthMode string `json:"auth_mode,omitempty"`
	// OAuthClientID is the OAuth client people consent through (Google Drive; Microsoft uses ClientID).
	OAuthClientID string `json:"oauth_client_id,omitempty"`
}

// Secret is what is sealed with the vault.
type Secret struct {
	ClientSecret       string `json:"client_secret,omitempty"`        // Microsoft 365
	ServiceAccountJSON string `json:"service_account_json,omitempty"` // Google Drive
	OAuthClientSecret  string `json:"oauth_client_secret,omitempty"`  // Google Drive: the secret of the OAuth client people consent through
}

// Connection is the link of one company with one source.
type Connection struct {
	Org           string
	Provider      Provider
	Config        Config
	Sealed        []byte // Secret, sealed
	AllowedLabels []string
	// LastError is a stable code (auth_failed, unavailable...), never provider text.
	LastError   string
	LastSync    time.Time
	ConnectedBy string
	CreatedAt   time.Time
}

// Hit is a passage found for a person.
type Hit struct {
	Provider Provider  `json:"provider"`
	DocID    string    `json:"doc_id"`
	Name     string    `json:"name"`
	Link     string    `json:"link"`
	Snippet  string    `json:"snippet"`
	Modified time.Time `json:"modified"`
	Score    float64   `json:"score"`
}

// Errors. Callers show their own plain-language text; provider messages never leave this package.
var (
	ErrNotFound    = errors.New("extdocs: not found")
	ErrInvalid     = errors.New("extdocs: invalid")
	ErrAuth        = errors.New("extdocs: the source refused the credentials")
	ErrUnavailable = errors.New("extdocs: the source is not answering")
	// ErrGone: the document no longer exists at the source (or the person cannot see it any more).
	ErrGone = errors.New("extdocs: the document is gone")
)
