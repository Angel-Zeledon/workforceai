package application

import (
	"context"
	"slices"
	"strings"
)

// Folders whose content only reaches a local model (migration 1674, internal/localonly). The mark of a folder travels with its
// content: reading a marked file marks the WORK that read it (a chat, a request...), and from then on every model call of that
// work stays inside the company, whoever asked. The work a piece of code acts for travels in the context.

// Kinds of Work.
const (
	WorkConversation = "conversation"
	WorkRequest      = "request"
	WorkFile         = "file" // reading one file on its own: OCR, the search index
	WorkOther        = "work" // anything else with its own beginning and end (a test, a summary, what a person just uploaded)
)

// Work is something that reads files and calls models. A file is marked too: what marked work writes.
type Work struct{ Kind, ID string }

type worksKey struct{}

// WithWork says ctx also acts for w (a request born in a chat acts for both). An empty id changes nothing.
func WithWork(ctx context.Context, ws ...Work) context.Context {
	have := WorksFrom(ctx)
	out := slices.Clone(have)
	for _, w := range ws {
		if w.ID = strings.TrimSpace(w.ID); w.ID != "" && !slices.Contains(out, w) {
			out = append(out, w)
		}
	}
	if len(out) == len(have) {
		return ctx
	}
	return context.WithValue(ctx, worksKey{}, out)
}

// WorksFrom is every work ctx acts for (nil = unknown).
func WorksFrom(ctx context.Context) []Work {
	ws, _ := ctx.Value(worksKey{}).([]Work)
	return ws
}

type outsideKey struct{}

// WithOutside marks ctx as asked from an application outside this one (MCP, the public API): it never receives the content of a
// marked folder.
func WithOutside(ctx context.Context) context.Context {
	return context.WithValue(ctx, outsideKey{}, true)
}

// OutsideFrom reports whether ctx was asked from outside: WithOutside, or a channel (Slack, Microsoft 365...).
func OutsideFrom(ctx context.Context) bool {
	v, _ := ctx.Value(outsideKey{}).(bool)
	return v || ChannelFrom(ctx) != ""
}

// LocalOnly keeps the marks (internal/localonly.Service). Every answer fails closed: a mark that cannot be read counts as set.
type LocalOnly interface {
	// Marked reports whether some of the works read marked content.
	Marked(ctx context.Context, org string, ws ...Work) bool
	// Follow marks w when the work of ctx is marked, and remembers that it was asked from outside. added = it was not marked.
	Follow(ctx context.Context, org string, w Work) (added bool, err error)
	// Release takes the mark off a work that no longer holds what it read (a chat that starts over).
	Release(ctx context.Context, org string, w Work) error
}

// CodeLocalOnlyWork is why marked work may not use a connected application, the web or an agent of another platform.
const CodeLocalOnlyWork = "local_only_work"

// SetLocalOnly installs the marks (nil = the feature is off).
func (o *Orchestrator) SetLocalOnly(l LocalOnly) { o.localOnly = l }

// localWork reports whether the work of ctx is marked.
func (o *Orchestrator) localWork(ctx context.Context) bool {
	return o.localOnly != nil && o.localOnly.Marked(ctx, o.org(ctx), WorksFrom(ctx)...)
}

// chatWork is the work of a stored conversation. The shared chat of an office is one per office: its history never mixes them.
func chatWork(ctx context.Context, stored string) Work {
	if of := RequestOfficeFrom(ctx); of != "" && !strings.Contains(stored, "@") {
		stored += "#" + of
	}
	return Work{Kind: WorkConversation, ID: stored}
}
