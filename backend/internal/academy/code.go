package academy

import (
	"crypto/rand"
	"strings"
)

// Certificate codes are WFA-XXXX-XXXX in Crockford base32 (no I, L, O, U: nothing to mistake when read aloud).
const crockford = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

// NewCode returns a random certificate code.
func NewCode() string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	out := make([]byte, 0, 13)
	out = append(out, "WFA-"...)
	for i, x := range b {
		if i == 4 {
			out = append(out, '-')
		}
		out = append(out, crockford[x&31]) // 32 symbols: the mask keeps the draw uniform
	}
	return string(out)
}

// NormalizeCode reads a code as people type it (lower case, spaces, missing dashes, O for 0, I or L for 1) and
// returns the canonical form; ok is false when it cannot be a code.
func NormalizeCode(s string) (string, bool) {
	s = strings.ToUpper(strings.TrimSpace(s))
	var b strings.Builder
	for _, r := range s {
		switch r {
		case '-', ' ', '_':
			continue
		case 'O':
			r = '0'
		case 'I', 'L':
			r = '1'
		}
		if !strings.ContainsRune(crockford, r) {
			return "", false
		}
		b.WriteRune(r)
	}
	v := b.String()
	if len(v) != 11 || !strings.HasPrefix(v, "WFA") {
		return "", false
	}
	return "WFA-" + v[3:7] + "-" + v[7:11], true
}
