package inboxes

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"mime/multipart"
	"net/mail"
	"net/url"
	"strings"
	"time"
)

// parseInbound reads the body of an inbound-email webhook. provider is the one configured on the inbox (ProviderAuto
// detects it from the shape of the payload). Nothing here trusts the content: it only reads fields.
func parseInbound(provider, contentType string, raw []byte) (inbound, error) {
	mt, params, err := mime.ParseMediaType(strings.TrimSpace(contentType))
	if err != nil || mt == "" {
		return inbound{}, bad("a Content-Type header is required")
	}
	mt = strings.ToLower(mt)
	switch {
	case mt == "application/json" || strings.HasSuffix(mt, "+json"):
		var jm map[string]json.RawMessage
		if err := json.Unmarshal(raw, &jm); err != nil || jm == nil {
			return inbound{}, bad("the body is not a JSON object")
		}
		p := provider
		if p == ProviderAuto {
			p = detectJSON(jm)
		}
		switch p {
		case ProviderPostmark:
			return parsePostmark(raw)
		case ProviderMailgun:
			return parseMailgun(jsonFields(jm), nil)
		case "":
			return inbound{}, bad("the JSON body is not a Postmark or Mailgun inbound email")
		}
		return inbound{}, bad("a JSON body does not match the %s provider of this inbox", provider)
	case mt == "multipart/form-data" || mt == "application/x-www-form-urlencoded":
		fields, files, err := parseForm(mt, params["boundary"], raw)
		if err != nil {
			return inbound{}, err
		}
		p := provider
		if p == ProviderAuto {
			p = detectForm(fields)
		}
		switch p {
		case ProviderSendGrid:
			return parseSendGrid(fields, files)
		case ProviderMailgun:
			return parseMailgun(fields, files)
		case "":
			return inbound{}, bad("the form body is not a Mailgun or SendGrid inbound email")
		}
		return inbound{}, bad("a form body does not match the %s provider of this inbox", provider)
	}
	return inbound{}, fmt.Errorf("%w: content type %q is not an inbound email format", ErrUnsupportedType, mt)
}

func detectJSON(jm map[string]json.RawMessage) string {
	has := func(k string) bool {
		for name := range jm {
			if strings.EqualFold(name, k) {
				return true
			}
		}
		return false
	}
	switch {
	case has("TextBody") || has("HtmlBody") || has("FromFull") || (has("MessageID") && has("From")):
		return ProviderPostmark
	case has("body-plain") || has("body-html") || has("signature") || has("recipient"):
		return ProviderMailgun
	}
	return ""
}

func detectForm(f map[string]string) string {
	_, env := f["envelope"]
	_, dkim := f["dkim"]
	_, info := f["attachment-info"]
	_, charsets := f["charsets"]
	if env || dkim || info || charsets {
		return ProviderSendGrid
	}
	for _, k := range []string{"body-plain", "body-html", "stripped-text", "signature", "recipient", "timestamp"} {
		if _, ok := f[k]; ok {
			return ProviderMailgun
		}
	}
	return ""
}

func jsonFields(jm map[string]json.RawMessage) map[string]string {
	out := make(map[string]string, len(jm))
	for k, v := range jm {
		var s string
		if json.Unmarshal(v, &s) == nil {
			out[k] = s
			continue
		}
		out[k] = strings.Trim(string(v), `"`)
	}
	return out
}

// parseForm reads a multipart or urlencoded body: text fields (first value wins) and file parts.
func parseForm(mt, boundary string, raw []byte) (map[string]string, []formFile, error) {
	fields := map[string]string{}
	if mt == "application/x-www-form-urlencoded" {
		q, err := url.ParseQuery(string(raw))
		if err != nil {
			return nil, nil, bad("malformed form body")
		}
		for k, v := range q {
			if len(v) > 0 {
				fields[k] = v[0]
			}
		}
		return fields, nil, nil
	}
	if boundary == "" {
		return nil, nil, bad("multipart/form-data without a boundary")
	}
	mr := multipart.NewReader(bytes.NewReader(raw), boundary)
	var files []formFile
	for {
		part, err := mr.NextPart()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, nil, bad("malformed multipart body")
		}
		if part.FileName() == "" {
			b, err := io.ReadAll(io.LimitReader(part, maxFormFieldBytes))
			if err != nil {
				return nil, nil, bad("malformed multipart body")
			}
			if _, dup := fields[part.FormName()]; !dup {
				fields[part.FormName()] = string(b)
			}
			continue
		}
		if len(files) >= 4*MaxParts {
			return nil, nil, bad("too many attachments")
		}
		b, err := io.ReadAll(part)
		if err != nil {
			return nil, nil, bad("malformed multipart body")
		}
		files = append(files, formFile{field: part.FormName(), name: part.FileName(), ctype: part.Header.Get("Content-Type"), data: b})
	}
	return fields, files, nil
}

func parseDate(v string) time.Time {
	v = strings.TrimSpace(v)
	if v == "" {
		return time.Time{}
	}
	if t, err := mail.ParseDate(v); err == nil {
		return t
	}
	if t, err := time.Parse(time.RFC3339, v); err == nil {
		return t
	}
	return time.Time{}
}

func requireFrom(m inbound) (inbound, error) {
	if strings.TrimSpace(m.From) == "" {
		return inbound{}, bad("the email has no sender")
	}
	return m, nil
}

// ---- Postmark Inbound ----

type postmarkMsg struct {
	From     string
	FromFull struct{ Email, Name string }
	To       string
	ToFull   []struct{ Email, Name string }
	Subject  string
	Date     string
	// MessageID is Postmark's own id; the RFC Message-ID is in Headers.
	MessageID   string
	TextBody    string
	HtmlBody    string
	Headers     []struct{ Name, Value string }
	Attachments []struct {
		Name        string
		Content     string
		ContentType string
	}
}

func parsePostmark(raw []byte) (inbound, error) {
	var p postmarkMsg
	if err := json.Unmarshal(raw, &p); err != nil {
		return inbound{}, bad("the body is not a Postmark inbound email")
	}
	m := inbound{Provider: ProviderPostmark, From: p.From, To: p.To, Subject: p.Subject, Date: parseDate(p.Date), Text: p.TextBody, HTML: p.HtmlBody}
	if m.From == "" && p.FromFull.Email != "" {
		m.From = p.FromFull.Email
	}
	if m.To == "" && len(p.ToFull) > 0 {
		addrs := make([]string, 0, len(p.ToFull))
		for _, t := range p.ToFull {
			addrs = append(addrs, t.Email)
		}
		m.To = strings.Join(addrs, ", ")
	}
	m.MessageID = p.MessageID
	for _, h := range p.Headers {
		switch strings.ToLower(h.Name) {
		case "message-id":
			m.MessageID = strings.TrimSpace(h.Value)
		case "received-spf":
			v := strings.ToLower(strings.TrimSpace(h.Value))
			if strings.HasPrefix(v, "fail") {
				m.AuthFailed = true
			} else if strings.HasPrefix(v, "pass") {
				m.AuthPassed = true
			}
		}
	}
	for _, a := range p.Attachments {
		data, err := base64.StdEncoding.DecodeString(a.Content)
		if err != nil {
			return inbound{}, bad("an attachment is not valid base64")
		}
		m.Attachments = append(m.Attachments, attachment{Name: a.Name, Type: a.ContentType, Data: data})
	}
	return requireFrom(m)
}

// ---- Mailgun Routes ----

func parseMailgun(f map[string]string, files []formFile) (inbound, error) {
	m := inbound{Provider: ProviderMailgun, From: f["from"], To: firstOf(f, "To", "to", "recipient"), Subject: f["subject"],
		MessageID: firstOf(f, "Message-Id", "message-id", "Message-ID"), Date: parseDate(firstOf(f, "Date", "date")),
		Text: f["body-plain"], HTML: f["body-html"],
		mgTimestamp: f["timestamp"], mgToken: f["token"], mgSignature: f["signature"]}
	if m.From == "" {
		m.From = f["sender"]
	}
	// Mailgun's own verdict travels in the message headers (X-Mailgun-Spf / X-Mailgun-Dkim-Check-Result).
	if hs := f["message-headers"]; hs != "" {
		var rows [][]string
		if json.Unmarshal([]byte(hs), &rows) == nil {
			spf, dkim := "", ""
			for _, r := range rows {
				if len(r) == 2 {
					switch strings.ToLower(r[0]) {
					case "x-mailgun-spf":
						spf = strings.ToLower(strings.TrimSpace(r[1]))
					case "x-mailgun-dkim-check-result":
						dkim = strings.ToLower(strings.TrimSpace(r[1]))
					}
				}
			}
			m.AuthFailed = spf == "fail" || dkim == "fail"
			m.AuthPassed = !m.AuthFailed && (spf == "pass" || dkim == "pass")
		}
	}
	for _, fl := range files {
		m.Attachments = append(m.Attachments, attachment{Name: fl.name, Type: fl.ctype, Data: fl.data})
	}
	return requireFrom(m)
}

func firstOf(f map[string]string, keys ...string) string {
	for _, k := range keys {
		if v := f[k]; v != "" {
			return v
		}
	}
	return ""
}

// ---- SendGrid Inbound Parse ----

func parseSendGrid(f map[string]string, files []formFile) (inbound, error) {
	m := inbound{Provider: ProviderSendGrid, From: f["from"], To: f["to"], Subject: f["subject"], Text: f["text"], HTML: f["html"]}
	if m.From == "" {
		var env struct {
			From string `json:"from"`
		}
		_ = json.Unmarshal([]byte(f["envelope"]), &env)
		m.From = env.From
	}
	// The raw header block carries the Date and the Message-ID (SendGrid does not parse them into fields).
	if h := f["headers"]; h != "" {
		if hdr, err := mail.ReadMessage(strings.NewReader(h + "\r\n\r\n")); err == nil {
			m.Date = parseDate(hdr.Header.Get("Date"))
			m.MessageID = strings.TrimSpace(hdr.Header.Get("Message-Id"))
		}
	}
	spf := strings.ToLower(strings.TrimSpace(f["SPF"]))
	m.AuthFailed = spf == "fail" || strings.Contains(strings.ToLower(f["dkim"]), ": fail")
	m.AuthPassed = !m.AuthFailed && spf == "pass"
	for _, fl := range files {
		m.Attachments = append(m.Attachments, attachment{Name: fl.name, Type: fl.ctype, Data: fl.data})
	}
	return requireFrom(m)
}
