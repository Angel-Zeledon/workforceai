package inboxes

import "aiworkforce/backend/internal/sanitize"

// Mail is the part of an inbound e-mail other packages may use (the department address of internal/channels): who wrote, to which
// address, what, and what the provider itself says about the sender's authenticity. Attachments are not exposed.
type Mail struct {
	Provider  string
	From      string // the sender address, lower case
	To        string // the raw To header (every recipient)
	Subject   string
	MessageID string
	Text      string
	// AuthFailed: the provider reported a failed SPF or DKIM. AuthPassed: it reported a PASSED one. Neither: unknown, which is
	// not a pass.
	AuthFailed, AuthPassed bool
}

// ParseEmail normalizes a Postmark, Mailgun or SendGrid inbound payload (provider "auto" detects it).
func ParseEmail(provider, contentType string, raw []byte) (Mail, error) {
	if provider == "" {
		provider = ProviderAuto
	}
	m, err := parseInbound(provider, contentType, raw)
	if err != nil {
		return Mail{}, err
	}
	return Mail{Provider: m.Provider, From: senderAddress(m.From), To: m.To, Subject: m.Subject, MessageID: m.MessageID,
		Text: sanitize.Normalize(bodyText(m)), AuthFailed: m.AuthFailed, AuthPassed: m.AuthPassed}, nil
}
