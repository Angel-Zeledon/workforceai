package connectors

import (
	"context"
	"encoding/json"
	"strconv"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

// Frame is every message of the link (the same shape as connector/protocol.go: change both together).
type Frame struct {
	T      string            `json:"t"`
	ID     string            `json:"id,omitempty"`
	Method string            `json:"method,omitempty"`
	URL    string            `json:"url,omitempty"`
	Header map[string]string `json:"header,omitempty"`
	Body   []byte            `json:"body,omitempty"`
	Status int               `json:"status,omitempty"`
	Err    string            `json:"err,omitempty"`
	Cred   string            `json:"cred,omitempty"`
	Reason string            `json:"reason,omitempty"`
}

// Frame types and error codes of an answer.
const (
	frameReq     = "req"
	frameRes     = "res"
	frameCancel  = "cancel"
	frameRotate  = "rotate"
	frameRotated = "rotated"
	frameBye     = "bye"
)

// Request is one HTTP request to relay; Response its answer.
type Request struct {
	Method string
	URL    string
	Header map[string]string
	Body   []byte
}

type Response struct {
	Status int
	Header map[string]string
	Body   []byte
}

// Hub holds the live links, one per connector.
type Hub struct {
	mu       sync.Mutex
	sessions map[string]*session // by connector id
	now      func() time.Time
	// OnTouch records a sign of life (connect, every minute, disconnect). Optional.
	OnTouch func(org, id string, at time.Time)
}

// NewHub builds an empty hub.
func NewHub() *Hub { return &Hub{sessions: map[string]*session{}, now: time.Now} }

type session struct {
	org, id string
	ws      *websocket.Conn
	wmu     sync.Mutex
	hub     *Hub

	mu      sync.Mutex
	pending map[string]chan Frame
	seq     int
	stamps  []time.Time // relayed requests of the last minute
	rotated chan struct{}

	slots  chan struct{}
	closed chan struct{}
	once   sync.Once
}

func (s *session) close(reason string) {
	s.once.Do(func() {
		if reason != "" {
			s.write(Frame{T: frameBye, Reason: reason})
		}
		close(s.closed)
		_ = s.ws.Close()
	})
}

func (s *session) write(f Frame) error {
	b, err := json.Marshal(f)
	if err != nil {
		return err
	}
	s.wmu.Lock()
	defer s.wmu.Unlock()
	_ = s.ws.SetWriteDeadline(time.Now().Add(10 * time.Second))
	return s.ws.WriteMessage(websocket.TextMessage, b)
}

// Online reports whether the connector has a live link that belongs to org.
func (h *Hub) Online(org, id string) bool {
	h.mu.Lock()
	defer h.mu.Unlock()
	s := h.sessions[id]
	return s != nil && s.org == org
}

// Kick closes the link of a connector (revoked, or its credential was replaced).
func (h *Hub) Kick(id, reason string) {
	h.mu.Lock()
	s := h.sessions[id]
	h.mu.Unlock()
	if s != nil {
		s.close(reason)
	}
}

// Serve runs a link until it ends: it registers the session (an older link of the same connector is closed), reads the
// answers and pings. It blocks; the caller upgraded ws already and checked the credential.
func (h *Hub) Serve(ws *websocket.Conn, org, id string) {
	s := &session{org: org, id: id, ws: ws, hub: h, pending: map[string]chan Frame{}, slots: make(chan struct{}, MaxInFlight),
		closed: make(chan struct{}), rotated: make(chan struct{}, 1)}
	h.mu.Lock()
	old := h.sessions[id]
	h.sessions[id] = s
	h.mu.Unlock()
	if old != nil {
		old.close("replaced")
	}
	touch := func() {
		if h.OnTouch != nil {
			h.OnTouch(org, id, h.now())
		}
	}
	touch()
	defer func() {
		s.close("")
		h.mu.Lock()
		if h.sessions[id] == s {
			delete(h.sessions, id)
		}
		h.mu.Unlock()
		touch()
	}()

	ws.SetReadLimit(MaxFrameBytes)
	_ = ws.SetReadDeadline(time.Now().Add(IdleTimeout))
	ws.SetPongHandler(func(string) error { return ws.SetReadDeadline(time.Now().Add(IdleTimeout)) })
	go func() { // pings keep the link alive through proxies and tell a dead one apart
		t := time.NewTicker(PingEvery)
		defer t.Stop()
		n := 0
		for {
			select {
			case <-s.closed:
				return
			case <-t.C:
				s.wmu.Lock()
				err := ws.WriteControl(websocket.PingMessage, nil, time.Now().Add(5*time.Second))
				s.wmu.Unlock()
				if err != nil {
					s.close("")
					return
				}
				if n++; n%int(touchEvery/PingEvery+1) == 0 {
					touch()
				}
			}
		}
	}()
	for {
		_, data, err := ws.ReadMessage()
		if err != nil {
			return
		}
		_ = ws.SetReadDeadline(time.Now().Add(IdleTimeout))
		var f Frame
		if json.Unmarshal(data, &f) != nil {
			continue
		}
		switch f.T {
		case frameRes:
			s.mu.Lock()
			ch := s.pending[f.ID]
			s.mu.Unlock()
			if ch != nil {
				select {
				case ch <- f:
				default:
				}
			}
		case frameRotated:
			select {
			case s.rotated <- struct{}{}:
			default:
			}
		}
	}
}

// allow counts one relayed request against the minute window.
func (s *session) allow(now time.Time) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	keep := s.stamps[:0]
	for _, t := range s.stamps {
		if now.Sub(t) < time.Minute {
			keep = append(keep, t)
		}
	}
	s.stamps = keep
	if len(s.stamps) >= PerMinute {
		return false
	}
	s.stamps = append(s.stamps, now)
	return true
}

// Relay sends one request through the link of connector id and waits for the answer. org is the organization of the
// CONNECTION asking: a link that belongs to another organization is treated as no link at all.
func (h *Hub) Relay(ctx context.Context, org, id string, req Request) (Response, error) {
	h.mu.Lock()
	s := h.sessions[id]
	h.mu.Unlock()
	if s == nil || s.org != org {
		return Response{}, ErrOffline
	}
	if len(req.Body) > MaxRequestBytes {
		return Response{}, ErrTooLarge
	}
	if !s.allow(h.now()) {
		return Response{}, ErrRateLimited
	}
	select {
	case s.slots <- struct{}{}:
		defer func() { <-s.slots }()
	default:
		return Response{}, ErrBusy
	}
	s.mu.Lock()
	s.seq++
	rid := strconv.Itoa(s.seq)
	ch := make(chan Frame, 1)
	s.pending[rid] = ch
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		delete(s.pending, rid)
		s.mu.Unlock()
	}()
	if err := s.write(Frame{T: frameReq, ID: rid, Method: req.Method, URL: req.URL, Header: req.Header, Body: req.Body}); err != nil {
		s.close("")
		return Response{}, ErrOffline
	}
	timer := time.NewTimer(RelayTimeout)
	defer timer.Stop()
	select {
	case f := <-ch:
		switch f.Err {
		case "":
		case "not_allowed":
			return Response{}, ErrNotAllowed
		case "timeout":
			return Response{}, ErrTimeout
		case "too_large":
			return Response{}, ErrTooLarge
		case "busy":
			return Response{}, ErrBusy
		default:
			return Response{}, ErrUnreachable
		}
		if len(f.Body) > MaxResponseBytes {
			return Response{}, ErrTooLarge
		}
		return Response{Status: f.Status, Header: f.Header, Body: f.Body}, nil
	case <-s.closed:
		return Response{}, ErrOffline
	case <-timer.C:
		_ = s.write(Frame{T: frameCancel, ID: rid})
		return Response{}, ErrTimeout
	case <-ctx.Done():
		_ = s.write(Frame{T: frameCancel, ID: rid})
		return Response{}, ctx.Err()
	}
}

// Rotate hands a new credential to a connected connector and waits for its acknowledgement (it saves the credential
// before acknowledging). ErrOffline when it is not connected; ErrTimeout when it never confirms.
func (h *Hub) Rotate(ctx context.Context, org, id, cred string) error {
	h.mu.Lock()
	s := h.sessions[id]
	h.mu.Unlock()
	if s == nil || s.org != org {
		return ErrOffline
	}
	select { // forget an old, unread acknowledgement
	case <-s.rotated:
	default:
	}
	if err := s.write(Frame{T: frameRotate, Cred: cred}); err != nil {
		return ErrOffline
	}
	select {
	case <-s.rotated:
		return nil
	case <-s.closed:
		return ErrOffline
	case <-time.After(15 * time.Second):
		return ErrTimeout
	case <-ctx.Done():
		return ctx.Err()
	}
}
