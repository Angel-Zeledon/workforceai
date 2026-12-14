package governance

import (
	"bytes"
	"context"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/go-chi/chi/v5"
)

// PublicBackend is what the public API reads and writes; the host implements it with its own services, always
// under the organization bound to the context.
type PublicBackend interface {
	Agents(ctx context.Context) (any, error)
	Requests(ctx context.Context) (any, error)
	Request(ctx context.Context, id string) (any, error)
	Submit(ctx context.Context, text string, budgetCapUSD float64) (string, error)
	Reports(ctx context.Context) (any, error)
	Report(ctx context.Context, id string) (any, error)
}

// ExternalDecision is what the company's system sends to decide a pending approval: the decision and WHO decided
// (an e-mail address or the SCIM id of the person; they must be a valid approver of that approval).
type ExternalDecision struct {
	Decision    string `json:"decision"` // approve | reject
	Note        string `json:"note"`
	ExternalRef string `json:"external_ref"` // the system's own reference (document or ticket number)
	Email       string `json:"email"`
	ScimID      string `json:"scim_id"`
	// ApprovalID names the approval the call was signed for; when the organization requires the signature it must equal
	// the one in the URL (a signed call cannot be replayed against another approval).
	ApprovalID string `json:"approval_id"`
	// IdempotencyKey comes from the Idempotency-Key header (never from the body): the same key decides once.
	IdempotencyKey string `json:"-"`
}

// ExternalSigner is the optional part of ExternalApprovals that verifies the signature of the callbacks of the company's
// system (extapproval.Service implements it).
type ExternalSigner interface {
	RequiresSignature(ctx context.Context) bool
	CheckSignature(ctx context.Context, header string, body []byte) error
}

// ExternalReplay marks the answer of a call that was already applied: nothing was decided a second time.
type ExternalReplay interface{ IsReplay() bool }

// ExternalApprovals is what the public API reads and writes about approvals; the host implements it.
type ExternalApprovals interface {
	Pending(ctx context.Context) (any, error)
	Decide(ctx context.Context, id string, in ExternalDecision) (any, error)
}

type tokenCtxKey struct{}

// TokenFrom returns the API token that authenticated the request.
func TokenFrom(ctx context.Context) (APIToken, bool) {
	t, ok := ctx.Value(tokenCtxKey{}).(APIToken)
	return t, ok
}

// rateLimiter is a fixed-window counter per token: enough to stop a runaway integration, no external state.
type rateLimiter struct {
	mu     sync.Mutex
	win    map[string]*window
	limit  int
	window time.Duration
	now    func() time.Time
}

type window struct {
	start time.Time
	n     int
}

func (l *rateLimiter) allow(key string, limit int) bool {
	if limit <= 0 {
		limit = l.limit
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	now := l.now()
	w := l.win[key]
	if w == nil || now.Sub(w.start) >= l.window {
		if len(l.win) > 10000 { // bounded memory
			l.win = map[string]*window{}
		}
		l.win[key] = &window{start: now, n: 1}
		return true
	}
	w.n++
	return w.n <= limit
}

func bearer(r *http.Request) string {
	h := r.Header.Get("Authorization")
	if len(h) > 7 && strings.EqualFold(h[:7], "bearer ") {
		return strings.TrimSpace(h[7:])
	}
	return ""
}

// PublicRouter serves the token-authenticated API (mounted at /api/public/v1). Every route checks its scope;
// the organization comes only from the token.
func (h *Handler) PublicRouter(b PublicBackend) http.Handler {
	rl := &rateLimiter{win: map[string]*window{}, limit: 120, window: time.Minute, now: h.now}
	r := chi.NewRouter()
	r.Use(func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
			var (
				org     string
				t       APIToken
				err     error
				handled bool
			)
			if h.PublicAuthExtra != nil {
				org, t, handled, err = h.PublicAuthExtra(req.Context(), bearer(req))
			}
			if !handled {
				org, t, err = h.Tokens.Authenticate(req.Context(), bearer(req))
			}
			if err != nil {
				w.Header().Set("WWW-Authenticate", `Bearer realm="aiwos"`)
				writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "invalid, expired or revoked token"})
				return
			}
			if !rl.allow(t.ID, t.RPM) {
				w.Header().Set("Retry-After", "60")
				writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate limit exceeded: slow down and retry after the Retry-After seconds", "code": "rate_limited"})
				return
			}
			ctx := context.WithValue(req.Context(), tokenCtxKey{}, t)
			ctx = h.Env.WithOrg(ctx, org, "token:"+t.ID)
			w.Header().Set("Cache-Control", "no-store")
			if h.PublicIntercept != nil && h.PublicIntercept(w, req.WithContext(ctx), org, t) {
				return
			}
			next.ServeHTTP(w, req.WithContext(ctx))
		})
	})
	need := func(scope string) func(http.Handler) http.Handler {
		return func(next http.Handler) http.Handler {
			return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
				t, _ := TokenFrom(req.Context())
				if !HasScope(t.Scopes, scope) {
					writeJSON(w, http.StatusForbidden, map[string]string{"error": "the token lacks the scope " + scope})
					return
				}
				next.ServeHTTP(w, req)
			})
		}
	}
	reply := func(w http.ResponseWriter, v any, err error) {
		if err != nil {
			h.fail(w, err)
			return
		}
		writeJSON(w, 200, v)
	}
	if h.PublicExtra != nil {
		h.PublicExtra(r, need)
	}
	r.With(need(ScopeAgentsRead)).Get("/agents", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Agents(req.Context())
		reply(w, v, err)
	})
	r.With(need(ScopeRequestsRead)).Get("/requests", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Requests(req.Context())
		reply(w, v, err)
	})
	r.With(need(ScopeRequestsRead)).Get("/requests/{id}", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Request(req.Context(), chi.URLParam(req, "id"))
		reply(w, v, err)
	})
	r.With(need(ScopeRequestsWrite)).Post("/requests", func(w http.ResponseWriter, req *http.Request) {
		var body struct {
			Text         string  `json:"text"`
			BudgetCapUSD float64 `json:"budget_cap_usd"`
		}
		if err := h.Env.Decode(w, req, &body); err != nil {
			h.fail(w, err)
			return
		}
		id, err := b.Submit(req.Context(), body.Text, body.BudgetCapUSD)
		if err != nil {
			h.fail(w, err)
			return
		}
		t, _ := TokenFrom(req.Context())
		h.audit(req, "api.request_submitted", "request", id, map[string]any{"token_id": t.ID})
		writeJSON(w, http.StatusAccepted, map[string]string{"request_id": id})
	})
	// «deliverables» is the name of reports for developers: the same data, behind the scope deliverables:read (or reports:read).
	either := func(a, b string) func(http.Handler) http.Handler {
		return func(next http.Handler) http.Handler {
			return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
				t, _ := TokenFrom(req.Context())
				if !HasScope(t.Scopes, a) && !HasScope(t.Scopes, b) {
					writeJSON(w, http.StatusForbidden, map[string]string{"error": "the token lacks the scope " + a, "code": "insufficient_scope"})
					return
				}
				next.ServeHTTP(w, req)
			})
		}
	}
	r.With(either("deliverables:read", ScopeReportsRead)).Get("/deliverables", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Reports(req.Context())
		reply(w, v, err)
	})
	r.With(either("deliverables:read", ScopeReportsRead)).Get("/deliverables/{id}", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Report(req.Context(), chi.URLParam(req, "id"))
		reply(w, v, err)
	})
	r.With(need(ScopeReportsRead)).Get("/reports", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Reports(req.Context())
		reply(w, v, err)
	})
	r.With(need(ScopeReportsRead)).Get("/reports/{id}", func(w http.ResponseWriter, req *http.Request) {
		v, err := b.Report(req.Context(), chi.URLParam(req, "id"))
		reply(w, v, err)
	})
	r.With(need(ScopeUsageRead)).Get("/usage", func(w http.ResponseWriter, req *http.Request) {
		rep, err := h.buildUsage(req)
		reply(w, rep, err)
	})
	if h.Approvals != nil {
		r.With(need(ScopeApprovalsDecide)).Get("/approvals", func(w http.ResponseWriter, req *http.Request) {
			v, err := h.Approvals.Pending(req.Context())
			reply(w, v, err)
		})
		r.With(need(ScopeApprovalsDecide)).Post("/approvals/{id}/decision", func(w http.ResponseWriter, req *http.Request) {
			var body ExternalDecision
			id := chi.URLParam(req, "id")
			t, _ := TokenFrom(req.Context())
			signed := false
			if sg, ok := h.Approvals.(ExternalSigner); ok && sg.RequiresSignature(req.Context()) {
				// the signature covers the exact bytes of the body: read them once, check them, then decode the same bytes
				raw, rerr := io.ReadAll(http.MaxBytesReader(w, req.Body, 1<<20))
				if rerr != nil {
					h.fail(w, rerr)
					return
				}
				if err := sg.CheckSignature(req.Context(), req.Header.Get("X-AIWOS-Signature"), raw); err != nil {
					h.audit(req, "api.approval_signature_refused", "approval", id, map[string]any{"token_id": t.ID})
					h.fail(w, err)
					return
				}
				signed = true
				req.Body = io.NopCloser(bytes.NewReader(raw))
			}
			if err := h.Env.Decode(w, req, &body); err != nil {
				h.fail(w, err)
				return
			}
			body.IdempotencyKey = strings.TrimSpace(req.Header.Get("Idempotency-Key"))
			v, err := h.Approvals.Decide(req.Context(), id, body)
			details := map[string]any{"token_id": t.ID, "decided_from": "sistema externo", "decision": body.Decision, "external_ref": body.ExternalRef, "signed": signed}
			if err != nil {
				h.audit(req, "api.approval_decision_refused", "approval", id, details)
				h.fail(w, err)
				return
			}
			if rp, ok := v.(ExternalReplay); ok && rp.IsReplay() {
				h.audit(req, "api.approval_decision_replayed", "approval", id, details) // answered again, decided once
				writeJSON(w, http.StatusOK, v)
				return
			}
			h.audit(req, "api.approval_decided", "approval", id, details)
			writeJSON(w, http.StatusOK, v)
		})
	}
	return r
}
