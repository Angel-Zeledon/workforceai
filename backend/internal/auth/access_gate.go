package auth

import (
	"context"
	"errors"
)

// ErrAccessEnded is what a person gets when their access had an end date and it has passed (contractors, guests,
// auditors: internal/membership). Their sessions die with it.
var ErrAccessEnded = errors.New("auth: access ended")

// AccessGate is the optional check a person's access passes before every request, login and refresh: nil lets them
// in, ErrAccessEnded keeps them out, and any other error fails closed too. It reads the clock itself, so the end
// date holds the instant it passes, whether or not a sweep already cleaned up behind it.
type AccessGate func(ctx context.Context, org, user string) error

// SetAccessGate installs the gate (call it before serving; nil removes it).
func (s *Service) SetAccessGate(g AccessGate) { s.gate = g }

func (s *Service) checkGate(ctx context.Context, org, user string) error {
	if s.gate == nil {
		return nil
	}
	return s.gate(ctx, org, user)
}

// gateAuthErr is what a closed gate looks like to a request that already carries a token: unauthenticated (the
// client then tries to refresh and learns the access ended). Anything else is the store failing: returned as is.
func gateAuthErr(err error) error {
	if errors.Is(err, ErrAccessEnded) {
		return ErrUnauthenticated
	}
	return err
}
