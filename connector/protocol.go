package main

// The link protocol between this program and the platform (backend/internal/connectors). One WebSocket per
// connector, opened by this program (outbound, port 443), JSON text frames. The platform sends requests to relay;
// this program answers each one. The same constants live in the backend: change both together.
//
//	platform -> connector   {"t":"req","id":"7","method":"POST","url":"http://erp.internal:8080/mcp","header":{...},"body":"<base64>"}
//	connector -> platform   {"t":"res","id":"7","status":200,"header":{...},"body":"<base64>"}
//	                        {"t":"res","id":"7","err":"not_allowed"}      (also unreachable, timeout, too_large, busy, bad_request)
//	platform -> connector   {"t":"cancel","id":"7"}                       (the caller gave up)
//	platform -> connector   {"t":"rotate","cred":"..."}                   (new long-lived credential; saved, then acknowledged)
//	connector -> platform   {"t":"rotated"}
//	platform -> connector   {"t":"bye","reason":"revoked"}                (the link will close; do not reconnect when revoked)
const (
	// MaxRequestBytes bounds the body of a relayed request.
	MaxRequestBytes = 256 << 10
	// MaxResponseBytes bounds the body of a relayed answer (the platform's MCP client has the same limit).
	MaxResponseBytes = 1 << 20
	// MaxFrameBytes bounds one frame read from the platform (a request, base64 included).
	MaxFrameBytes = 512 << 10
	// MaxInFlight bounds the requests this connector serves at the same time.
	MaxInFlight = 16
)

// Frame types.
const (
	FrameReq     = "req"
	FrameRes     = "res"
	FrameCancel  = "cancel"
	FrameRotate  = "rotate"
	FrameRotated = "rotated"
	FrameBye     = "bye"
)

// Error codes of an answer.
const (
	ErrNotAllowed  = "not_allowed"
	ErrUnreachable = "unreachable"
	ErrTimeout     = "timeout"
	ErrTooLarge    = "too_large"
	ErrBusy        = "busy"
	ErrBadRequest  = "bad_request"
)

// Frame is every message of the link.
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
