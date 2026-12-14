package api

import (
	"context"
	"errors"
	"net/http"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/mcpserver"
	"aiworkforce/backend/internal/needsyou"
)

// Confirmation on screen of the destructive tools of an MCP app (internal/mcpserver/pending.go, migration 1661):
//
//	GET  /mcp-confirmations                 the open ones of the person (what «Te necesitan» lists)
//	POST /mcp-confirmations/{id}/confirm    runs the tool as the person and burns the code: {status, message}
//	POST /mcp-confirmations/{id}/reject     burns the code, nothing runs
//
// Any signed-in person may use these routes, but only on their OWN confirmations: someone else's is answered "not found".
// Confirming re-checks everything a normal MCP call checks (the person's rights today, the switches of the company and of
// the departments, the app's limits). The flow of the code the client repeats keeps working; the first to decide wins.
func (s *server) mountMCPConfirm(r chi.Router) {
	if s.mcp == nil {
		return
	}
	read := s.can(auth.PermActivityRead) // every role holds it: the confirmation itself is bound to the person
	r.With(read).Get("/mcp-confirmations", s.mcpConfirmList)
	r.With(read).Post("/mcp-confirmations/{id}/confirm", s.mcpConfirmDecide(true))
	r.With(read).Post("/mcp-confirmations/{id}/reject", s.mcpConfirmDecide(false))
}

func (s *server) mcpConfirmList(w http.ResponseWriter, r *http.Request) {
	v := s.needsYouViewer(r)
	if !v.person {
		writeJSON(w, http.StatusOK, map[string]any{"items": []any{}})
		return
	}
	ps, err := s.mcp.Mine(r.Context(), s.org(r), v.uid)
	if err != nil {
		s.fail(w, err)
		return
	}
	items := []map[string]any{}
	for _, p := range ps {
		items = append(items, map[string]any{"id": p.ID, "tool": p.Tool, "app": p.AppName, "office_id": p.OfficeID, "created_at": p.CreatedAt, "expires_at": p.ExpiresAt})
	}
	writeJSON(w, http.StatusOK, map[string]any{"items": items})
}

func (s *server) mcpConfirmDecide(confirm bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		v := s.needsYouViewer(r)
		if !v.person {
			codeErr(w, http.StatusForbidden, "forbidden", "Solo la persona que hizo la llamada puede decidir esto.")
			return
		}
		who, err := s.mcpPerson(r.Context(), s.org(r), v.uid)
		if err != nil {
			codeErr(w, http.StatusForbidden, "forbidden", "Tu usuario ya no puede usar la plataforma.")
			return
		}
		out, err := s.mcp.Resolve(r.Context(), who, chi.URLParam(r, "id"), confirm)
		switch {
		case errors.Is(err, mcpserver.ErrPendingNotFound):
			codeErr(w, http.StatusNotFound, "not_found", "No encontré esa confirmación, o no es tuya.")
		case errors.Is(err, mcpserver.ErrPendingDecided):
			codeErr(w, http.StatusConflict, "conflict", "Esa confirmación ya se resolvió. Revisa el estado.")
		case errors.Is(err, mcpserver.ErrPendingExpired):
			codeErr(w, http.StatusGone, "expired", "Esa confirmación caducó y no se hizo nada. Si todavía lo quieres, pídelo de nuevo desde tu herramienta.")
		case err != nil:
			s.fail(w, err)
		default:
			writeJSON(w, http.StatusOK, out)
		}
	}
}

// nyMCPConfirm: the destructive calls of the person's own MCP apps that wait for their confirmation. Only the person
// who made the call sees (and decides) it; nobody else, whatever their role.
func (s *server) nyMCPConfirm(r *http.Request, v nyViewer) needsyou.Source {
	if s.mcp == nil {
		return needsyou.Source{}
	}
	return needsyou.Source{Kind: needsyou.KindMCPConfirm, Collect: func(ctx context.Context, full bool) ([]needsyou.Item, error) {
		ps, err := s.mcp.Mine(ctx, s.org(r), v.uid)
		if err != nil || len(ps) == 0 {
			return nil, err
		}
		names := map[string]string{}
		if full && s.Offices != nil {
			if m, err := s.Offices.Model(ctx, s.org(r)); err == nil {
				for _, o := range m.Offices() {
					names[o.ID] = o.Name
				}
			}
		}
		out := make([]needsyou.Item, 0, len(ps))
		for _, p := range ps {
			it := needsyou.Item{ID: p.ID, CreatedAt: p.CreatedAt, Target: "/needs-you", Direct: false, OfficeID: p.OfficeID, OfficeName: names[p.OfficeID],
				Params: map[string]string{"app": p.AppName, "tool": p.Tool, "office_name": names[p.OfficeID]}}
			if t, ok := mcpserver.Lookup(p.Tool); ok {
				it.Params["tool_title"] = t.Title
				it.Title = "Tu herramienta «" + p.AppName + "» quiere: " + t.Title
			}
			out = append(out, it)
		}
		return out, nil
	}}
}
