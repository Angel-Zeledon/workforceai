package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math/rand"
	"net/http"
	"net/url"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

// Version is set at build time (-ldflags "-X main.Version=...").
var Version = "dev"

// errRevoked: the platform no longer accepts this connector. Retrying is pointless.
var errRevoked = errors.New("the platform no longer accepts this connector (revoked or credential changed)")

// Link keeps the outbound connection to the platform and serves its requests.
type Link struct {
	ConfigPath string
	Cfg        Config
	Relayer    *Relayer
	Log        *log.Logger

	mu sync.Mutex // Cfg.Credential is replaced by a rotation
}

func (l *Link) credential() string {
	l.mu.Lock()
	defer l.mu.Unlock()
	return l.Cfg.Credential
}

func platform() string { return runtime.GOOS + "/" + runtime.GOARCH }

// Run connects, serves, and reconnects with a growing pause until ctx ends or the platform refuses this connector.
func (l *Link) Run(ctx context.Context) error {
	pause := time.Second
	for {
		started := time.Now()
		err := l.once(ctx)
		if ctx.Err() != nil {
			return nil
		}
		if errors.Is(err, errRevoked) {
			return err
		}
		if time.Since(started) > time.Minute {
			pause = time.Second // it was working: start over
		}
		l.Log.Printf("link closed (%v); reconnecting in %s", describe(err), pause.Round(time.Second))
		select {
		case <-ctx.Done():
			return nil
		case <-time.After(pause + time.Duration(rand.Int63n(int64(pause/2)+1))):
		}
		if pause < time.Minute {
			pause *= 2
		}
	}
}

// describe keeps the log free of addresses and credentials: only the kind of failure.
func describe(err error) string {
	switch {
	case err == nil:
		return "closed by the platform"
	case errors.Is(err, context.Canceled):
		return "stopped"
	}
	var ne interface{ Timeout() bool }
	if errors.As(err, &ne) && ne.Timeout() {
		return "no answer from the platform"
	}
	return "could not keep the connection"
}

func linkURL(server string) (string, error) {
	u, err := url.Parse(server)
	if err != nil {
		return "", err
	}
	switch u.Scheme {
	case "https":
		u.Scheme = "wss"
	case "http":
		u.Scheme = "ws"
	}
	return strings.TrimRight(u.String(), "/") + "/connector/link", nil
}

func (l *Link) once(ctx context.Context) error {
	base, err := l.Cfg.serverBase()
	if err != nil {
		return errRevoked // a wrong address will not fix itself: stop with the message
	}
	target, err := linkURL(base)
	if err != nil {
		return errRevoked
	}
	d := websocket.Dialer{HandshakeTimeout: 15 * time.Second, Proxy: http.ProxyFromEnvironment, ReadBufferSize: 8192, WriteBufferSize: 8192}
	hdr := http.Header{}
	hdr.Set("Authorization", "Bearer "+l.credential())
	hdr.Set("X-Connector-Version", Version)
	hdr.Set("X-Connector-Platform", platform())
	ws, resp, err := d.DialContext(ctx, target, hdr)
	if err != nil {
		if resp != nil {
			io.Copy(io.Discard, io.LimitReader(resp.Body, 1024))
			resp.Body.Close()
			if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
				return errRevoked
			}
		}
		return err
	}
	defer ws.Close()
	ws.SetReadLimit(MaxFrameBytes)
	const idle = 75 * time.Second // the platform pings every 25 s
	_ = ws.SetReadDeadline(time.Now().Add(idle))
	ws.SetPingHandler(func(data string) error {
		_ = ws.SetReadDeadline(time.Now().Add(idle))
		return ws.WriteControl(websocket.PongMessage, []byte(data), time.Now().Add(5*time.Second))
	})
	l.Log.Printf("connected to the platform (version %s)", Version)

	var wmu sync.Mutex
	send := func(f Frame) {
		b, _ := json.Marshal(f)
		wmu.Lock()
		defer wmu.Unlock()
		_ = ws.SetWriteDeadline(time.Now().Add(15 * time.Second))
		_ = ws.WriteMessage(websocket.TextMessage, b)
	}
	var cmu sync.Mutex
	cancels := map[string]context.CancelFunc{}
	sem := make(chan struct{}, MaxInFlight)
	cctx, stop := context.WithCancel(ctx)
	defer stop()
	go func() { // a stopped program closes the link promptly
		<-cctx.Done()
		_ = ws.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(websocket.CloseNormalClosure, ""), time.Now().Add(time.Second))
		ws.Close()
	}()

	for {
		_, data, err := ws.ReadMessage()
		if err != nil {
			if cctx.Err() != nil {
				return nil
			}
			return err
		}
		_ = ws.SetReadDeadline(time.Now().Add(idle))
		var f Frame
		if json.Unmarshal(data, &f) != nil {
			continue
		}
		switch f.T {
		case FrameReq:
			select {
			case sem <- struct{}{}:
			default:
				send(Frame{T: FrameRes, ID: f.ID, Err: ErrBusy})
				continue
			}
			rctx, cancel := context.WithCancel(cctx)
			cmu.Lock()
			cancels[f.ID] = cancel
			cmu.Unlock()
			go func(f Frame) {
				defer func() {
					<-sem
					cancel()
					cmu.Lock()
					delete(cancels, f.ID)
					cmu.Unlock()
				}()
				start := time.Now()
				res := l.Relayer.Do(rctx, f)
				// What is logged: the verb, the host and the outcome. Never the path's query, a header or a body.
				l.Log.Printf("relay %s %s -> %s (%d ms)", strings.ToUpper(f.Method), hostOf(f.URL), outcome(res), time.Since(start).Milliseconds())
				send(res)
			}(f)
		case FrameCancel:
			cmu.Lock()
			if c := cancels[f.ID]; c != nil {
				c()
			}
			cmu.Unlock()
		case FrameRotate:
			if f.Cred == "" {
				continue
			}
			if err := l.rotate(f.Cred); err != nil {
				l.Log.Printf("could not save the new credential: %v", err)
				continue // the platform keeps the old one until it gets the acknowledgement
			}
			send(Frame{T: FrameRotated})
			l.Log.Printf("credential rotated")
		case FrameBye:
			if f.Reason == "revoked" {
				return errRevoked
			}
			return nil
		}
	}
}

func outcome(f Frame) string {
	if f.Err != "" {
		return f.Err
	}
	return fmt.Sprint(f.Status)
}

func hostOf(raw string) string {
	if u, err := url.Parse(raw); err == nil {
		return u.Host
	}
	return "?"
}

// rotate writes the new credential to the file BEFORE it is acknowledged: if the write fails nothing changes.
func (l *Link) rotate(cred string) error {
	l.mu.Lock()
	defer l.mu.Unlock()
	next := l.Cfg
	next.Credential = cred
	if err := saveConfig(l.ConfigPath, next); err != nil {
		return err
	}
	l.Cfg = next
	return nil
}

// enrol exchanges the one-time token for the long-lived credential.
func enrol(ctx context.Context, server, token string, insecure bool) (id, cred string, err error) {
	c := Config{Server: server, InsecureHTTP: insecure}
	base, err := c.serverBase()
	if err != nil {
		return "", "", err
	}
	body, _ := json.Marshal(map[string]string{"token": strings.TrimSpace(token), "version": Version, "platform": platform()})
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, base+"/connector/enrol", bytes.NewReader(body))
	if err != nil {
		return "", "", err
	}
	req.Header.Set("Content-Type", "application/json")
	cl := &http.Client{Timeout: 20 * time.Second, Transport: &http.Transport{Proxy: http.ProxyFromEnvironment}}
	resp, err := cl.Do(req)
	if err != nil {
		return "", "", errors.New("could not reach the platform: check the address and that this computer can go out on port 443")
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 8192))
	if resp.StatusCode != http.StatusOK {
		if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusNotFound {
			return "", "", errors.New("the enrolment token is not valid, was already used or expired: ask for a new one in Administration > Connections")
		}
		return "", "", errors.New("the platform could not enrol this connector right now: try again in a moment")
	}
	var out struct {
		ConnectorID string `json:"connector_id"`
		Credential  string `json:"credential"`
	}
	if json.Unmarshal(raw, &out) != nil || out.Credential == "" {
		return "", "", errors.New("the platform answered something unexpected")
	}
	return out.ConnectorID, out.Credential, nil
}
