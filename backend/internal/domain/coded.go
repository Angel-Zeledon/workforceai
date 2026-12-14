package domain

import "errors"

// CodedError is a refusal whose text is a stable CODE (snake_case), never a sentence: the screen writes the sentence in
// the language of the person (dops.err.<code>). Kind says how it is answered (ErrInvalid 400, ErrForbidden 403,
// ErrNotFound 404, ErrConflict 409); Params are facts the sentence may use (a date, a document type) and never carry
// personal data.
type CodedError struct {
	Code   string
	Kind   error
	Params map[string]string
}

func (e *CodedError) Error() string { return e.Code }
func (e *CodedError) Unwrap() error { return e.Kind }

// Coded builds a CodedError of the given kind; kv are key, value pairs of Params.
func Coded(kind error, code string, kv ...string) *CodedError {
	e := &CodedError{Code: code, Kind: kind}
	if len(kv) >= 2 {
		e.Params = map[string]string{}
		for i := 0; i+1 < len(kv); i += 2 {
			e.Params[kv[i]] = kv[i+1]
		}
	}
	return e
}

// AsCoded finds a CodedError in the chain.
func AsCoded(err error) (*CodedError, bool) {
	var c *CodedError
	if errors.As(err, &c) {
		return c, true
	}
	return nil, false
}
