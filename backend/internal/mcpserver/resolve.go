package mcpserver

import (
	"context"
	"errors"
)

// Errors of Resolve. The API turns them into plain sentences; none of them says whose confirmation it was.
var (
	// ErrPendingNotFound: it does not exist, or it is another person's (the same answer for both).
	ErrPendingNotFound = errors.New("mcpserver: confirmation not found")
	// ErrPendingDecided: it was already confirmed, rejected or used through the code.
	ErrPendingDecided = errors.New("mcpserver: confirmation already decided")
	// ErrPendingExpired: it waited too long.
	ErrPendingExpired = errors.New("mcpserver: confirmation expired")
)

// Outcome is what happened when the person decided on screen.
type Outcome struct {
	// Status: done (the tool ran), failed (confirmed but it could not run) or rejected.
	Status string `json:"status"`
	// Message is a plain sentence for the person (never a code or a technical text).
	Message string `json:"message"`
}

// Mine are the open confirmations of the person (what «Te necesitan» lists).
func (s *Server) Mine(ctx context.Context, org, user string) ([]Pending, error) {
	if s.Pending == nil {
		return nil, nil
	}
	return s.Pending.ListMine(ctx, org, user, s.now())
}

// Resolve is the person's decision on screen. who is the person as they are NOW (their own session: role, functions,
// departments); only the one who made the call can decide, and anyone else gets "not found". Confirming runs the tool
// as that person with what the app had when it called (never more) and every check of a normal call: permissions, the
// switches of the company and the departments, the app's limits and the data rules. The code is burned in both cases.
func (s *Server) Resolve(ctx context.Context, who Actor, id string, confirm bool) (Outcome, error) {
	if s.Pending == nil {
		return Outcome{}, ErrPendingNotFound
	}
	p, found, err := s.Pending.Get(ctx, who.Org, id)
	if err != nil {
		return Outcome{}, err
	}
	t, known := Lookup(p.Tool)
	if !found || !known || p.UserID != who.UserID {
		if found && known {
			s.audit(ctx, who, "mcp.confirmation_denied", t, p.Args, map[string]any{"reason": "not_owner", "confirmation": p.ID})
		}
		return Outcome{}, ErrPendingNotFound
	}
	now := s.now()
	if p.Status != PendingOpen {
		return Outcome{}, ErrPendingDecided
	}
	if now.After(p.ExpiresAt) {
		s.audit(ctx, who, "mcp.confirmation_expired", t, p.Args, map[string]any{"confirmation": p.ID})
		return Outcome{}, ErrPendingExpired
	}
	status := PendingRejected
	if confirm {
		status = PendingConfirmed
	}
	// the single decision: whoever wins this (the screen or the client's repeat with the code) is the only one
	if _, won, err := s.Pending.Decide(ctx, who.Org, p.ID, who.UserID, status, now); err != nil {
		return Outcome{}, err
	} else if !won {
		return Outcome{}, ErrPendingDecided
	}
	// the code of the client is burned either way: it cannot run what was just decided
	_, _ = s.Confirms.Take(ctx, who.Org, p.TokenHash, p.Binding, now)
	extra := map[string]any{"confirmation": p.ID, "on_screen": true}
	if !confirm {
		s.audit(ctx, who, "mcp.confirmation_rejected", t, p.Args, extra)
		return Outcome{Status: "rejected", Message: "Lo rechazaste: no se hizo nada y el código ya no sirve."}, nil
	}
	s.audit(ctx, who, "mcp.confirmation_confirmed", t, p.Args, extra)
	// the call runs again as the app had it, with the person's rights today
	a := who
	a.AppID, a.AppName, a.Scopes, a.AppOffices, a.RPM = p.AppID, p.AppName, p.Scopes, p.AppOffices, p.RPM
	a.TokenID = "screen:" + p.ID
	s.prepare(ctx, &a)
	if !t.offered(a) {
		_ = s.Pending.SetStatus(ctx, who.Org, p.ID, PendingFailed)
		s.audit(ctx, a, "mcp.tool_denied", t, p.Args, map[string]any{"reason": "not_offered", "confirmation": p.ID})
		return Outcome{Status: "failed", Message: "Esta herramienta ya no está disponible para ti: la empresa o tu departamento la apagaron, o la aplicación perdió el permiso. No se hizo nada."}, nil
	}
	res := s.run(ctx, a, t, p.Args, false, true)
	if res.IsError {
		_ = s.Pending.SetStatus(ctx, who.Org, p.ID, PendingFailed)
		msg := "No pude completarlo ahora."
		if len(res.Content) > 0 {
			if txt, ok := res.Content[0]["text"].(string); ok && txt != "" {
				msg = txt
			}
		}
		return Outcome{Status: "failed", Message: msg}, nil
	}
	return Outcome{Status: "done", Message: "Listo: se hizo lo que pidió tu herramienta."}, nil
}
