package connectors

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"path/filepath"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/gorilla/websocket"
)

// Handler is the HTTP side the connector program talks to: enrol, link (WebSocket) and download. These routes are public
// (the program has no session): each one authenticates by itself with a token that only the right connector holds, and
// the router puts a per-address rate limit in front of them.
type Handler struct {
	Svc *Service
	// DistDir holds the connector binaries (connector/dist); "" disables the download route.
	DistDir string
	Log     *slog.Logger
}

// DownloadNames are the only files the download route serves.
var DownloadNames = map[string]bool{
	"connector-linux-amd64":       true,
	"connector-linux-arm64":       true,
	"connector-windows-amd64.exe": true,
	"connector-darwin-arm64":      true,
	"connector-darwin-amd64":      true,
	"SHA256SUMS":                  true,
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func (h *Handler) log() *slog.Logger {
	if h.Log != nil {
		return h.Log
	}
	return slog.Default()
}

// Enrol exchanges the one-time token for the credential. A token that is wrong, used, expired or of a revoked
// connector all get the same answer.
func (h *Handler) Enrol(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Token    string `json:"token"`
		Version  string `json:"version"`
		Platform string `json:"platform"`
	}
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 4<<10)).Decode(&in); err != nil || in.Token == "" {
		writeJSON(w, http.StatusBadRequest, map[string]string{"code": "invalid", "error": "invalid request"})
		return
	}
	out, err := h.Svc.Enrol(r.Context(), in.Token, in.Version, in.Platform)
	if err != nil {
		if errors.Is(err, ErrUnauthorized) {
			writeJSON(w, http.StatusUnauthorized, map[string]string{"code": "unauthorized", "error": "the token is not valid"})
			return
		}
		h.log().Error("connector enrol failed", "err", err)
		writeJSON(w, http.StatusInternalServerError, map[string]string{"code": "internal", "error": "internal error"})
		return
	}
	writeJSON(w, http.StatusOK, out)
}

var linkUpgrader = websocket.Upgrader{
	ReadBufferSize: 8192, WriteBufferSize: 8192,
	// A connector is a program, not a browser: a request that carries an Origin comes from a web page and is refused.
	CheckOrigin: func(r *http.Request) bool { return r.Header.Get("Origin") == "" },
}

// Link authenticates the credential and keeps the WebSocket until it ends.
func (h *Handler) Link(w http.ResponseWriter, r *http.Request) {
	cred := strings.TrimSpace(strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "))
	if cred == "" || !strings.HasPrefix(r.Header.Get("Authorization"), "Bearer ") {
		w.Header().Set("WWW-Authenticate", `Bearer realm="connector"`)
		writeJSON(w, http.StatusUnauthorized, map[string]string{"code": "unauthorized", "error": "missing credential"})
		return
	}
	bg := context.WithoutCancel(r.Context())
	c, err := h.Svc.Authenticate(bg, cred)
	if err != nil {
		if !errors.Is(err, ErrUnauthorized) {
			h.log().Error("connector authenticate failed", "err", err)
			writeJSON(w, http.StatusInternalServerError, map[string]string{"code": "internal", "error": "internal error"})
			return
		}
		w.Header().Set("WWW-Authenticate", `Bearer realm="connector"`)
		writeJSON(w, http.StatusUnauthorized, map[string]string{"code": "unauthorized", "error": "the credential is not valid"})
		return
	}
	ws, err := linkUpgrader.Upgrade(w, r, nil)
	if err != nil {
		return // Upgrade already answered
	}
	tctx, cancel := context.WithTimeout(bg, 5*time.Second)
	h.Svc.Connected(tctx, c, r.Header.Get("X-Connector-Version"), r.Header.Get("X-Connector-Platform"))
	cancel()
	h.Svc.Hub.Serve(ws, c.OrgID, c.ID)
	dctx, cancel2 := context.WithTimeout(bg, 5*time.Second)
	h.Svc.Disconnected(dctx, c)
	cancel2()
}

// Download serves one of the connector binaries.
func (h *Handler) Download(w http.ResponseWriter, r *http.Request) {
	name := chi.URLParam(r, "name")
	if h.DistDir == "" || !DownloadNames[name] {
		writeJSON(w, http.StatusNotFound, map[string]string{"code": "not_found", "error": "not found"})
		return
	}
	w.Header().Set("Content-Disposition", `attachment; filename="`+name+`"`)
	w.Header().Set("X-Content-Type-Options", "nosniff")
	http.ServeFile(w, r, filepath.Join(h.DistDir, name))
}
