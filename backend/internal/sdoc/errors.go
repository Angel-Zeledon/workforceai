package sdoc

import (
	"errors"
	"fmt"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Error carries a stable code and a plain sentence (in Spanish) a screen can show as is.
type Error struct {
	Code string
	Msg  string
	Kind error // domain.ErrInvalid, ErrNotFound, ErrForbidden, ErrConflict
}

func (e *Error) Error() string { return e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

func Invalid(code, msg string) *Error   { return &Error{Code: code, Msg: msg, Kind: domain.ErrInvalid} }
func Forbidden(code, msg string) *Error { return &Error{Code: code, Msg: msg, Kind: domain.ErrForbidden} }
func Conflict(code, msg string) *Error  { return &Error{Code: code, Msg: msg, Kind: domain.ErrConflict} }
func NotFound(what string) *Error {
	return &Error{Code: "not_found", Msg: what + " no existe.", Kind: domain.ErrNotFound}
}

// AsError returns the *Error inside err, if any.
func AsError(err error) (*Error, bool) {
	var e *Error
	ok := errors.As(err, &e)
	return e, ok
}

// Date is a calendar day as "2006-01-02" (no time zone: a price list valid until 2026-12-31 is valid the whole day).
const DateLayout = "2006-01-02"

// ParseDate reads a day written as 2026-12-31, 31/12/2026, 31-12-2026 (day first, as in Mexico) or an Excel serial
// number. "" is not an error: ok=false, err=nil.
func ParseDate(s string) (day string, ok bool, err error) {
	s = strings.TrimSpace(s)
	if s == "" {
		return "", false, nil
	}
	for _, l := range []string{"2006-01-02", "02/01/2006", "2/1/2006", "02-01-2006", "2-1-2006", "2006/01/02"} {
		if t, e := time.Parse(l, s); e == nil {
			return t.Format(DateLayout), true, nil
		}
	}
	if t, e := time.Parse("2006-01-02T15:04:05Z07:00", s); e == nil {
		return t.Format(DateLayout), true, nil
	}
	if n, e := strconv.ParseFloat(s, 64); e == nil && n > 20000 && n < 80000 { // Excel serial (1900 system)
		t := time.Date(1899, 12, 30, 0, 0, 0, 0, time.UTC).AddDate(0, 0, int(n))
		return t.Format(DateLayout), true, nil
	}
	return "", false, fmt.Errorf("fecha no reconocida: %q", s)
}

// Day is the calendar day of t in UTC as "2006-01-02".
func Day(t time.Time) string { return t.UTC().Format(DateLayout) }
