package memory

import (
	"regexp"
	"strings"
	"unicode"
)

// A fact a person asks to remember in the chat is stricter than an agent's own note: besides the redaction patterns
// (sanitize.RedactSecrets) it is refused when it talks about a credential and carries something that looks like its
// value ("la contraseña es Hunter2024"), or when it holds a card-like number. Better a refused note than a stored secret.

var credentialWord = regexp.MustCompile(`(?i)\b(?:contrase[ñn]a|password|passwd|clave|api[ _-]?key|token|secreto|secret|cvv|pin|credencial(?:es)?|credentials?|login|usuario y clave)\b`)

var cardLike = regexp.MustCompile(`\b(?:\d[ -]?){13,19}\b`)

// looksSecret reports whether a fact looks like a credential or a card number.
func looksSecret(text string) bool {
	if cardLike.MatchString(text) {
		return true
	}
	if !credentialWord.MatchString(text) {
		return false
	}
	for _, f := range strings.Fields(text) {
		f = strings.Trim(f, ".,;:!?()[]\"'")
		if len([]rune(f)) < 6 {
			continue
		}
		var letter, digit bool
		for _, r := range f {
			letter = letter || unicode.IsLetter(r)
			digit = digit || unicode.IsDigit(r)
		}
		if letter && digit {
			return true
		}
	}
	return false
}
