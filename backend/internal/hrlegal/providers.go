package hrlegal

import (
	"bytes"
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net"
	"net/http"
	"net/textproto"
	"strings"
	"time"

	"aiworkforce/backend/internal/webtool"
)

// HTTPSender talks to DocuSign, Adobe Sign and a generic webhook. The destination is checked against private addresses
// (webtool.NetGuard: the final socket address is verified by the dialer itself) and redirects are never followed.
type HTTPSender struct {
	Client *http.Client // tests; nil = the guarded client
}

var _ Sender = (*HTTPSender)(nil)

func (h *HTTPSender) client() *http.Client {
	if h.Client != nil {
		return h.Client
	}
	g := webtool.NetGuard{Ports: []int{443, 8443}}
	d := &net.Dialer{Timeout: 5 * time.Second, Control: g.ControlFunc()}
	return &http.Client{Timeout: 30 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		Transport: &http.Transport{Proxy: nil, DialContext: d.DialContext, TLSHandshakeTimeout: 8 * time.Second}}
}

func (h *HTTPSender) do(req *http.Request, limit int64) ([]byte, int, error) {
	resp, err := h.client().Do(req)
	if err != nil {
		return nil, 0, err
	}
	defer resp.Body.Close()
	b, err := io.ReadAll(io.LimitReader(resp.Body, limit))
	return b, resp.StatusCode, err
}

func (h *HTTPSender) check(raw string) error {
	if h.Client != nil { // tests use a local server
		return nil
	}
	_, _, err := webtool.NetGuard{Ports: []int{443, 8443}}.CheckURL(raw)
	return err
}

func jsonReq(ctx context.Context, method, url, token string, body any) (*http.Request, error) {
	var r io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		r = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, url, r)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Content-Type", "application/json")
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}
	return req, nil
}

func ok2xx(code int) bool { return code >= 200 && code < 300 }

// Sign is the HMAC the webhook receiver can verify (hex of HMAC-SHA256 over the body).
func Sign(secret string, body []byte) string {
	m := hmac.New(sha256.New, []byte(secret))
	m.Write(body)
	return hex.EncodeToString(m.Sum(nil))
}

func (h *HTTPSender) Send(ctx context.Context, p Provider, secret string, env Envelope, doc []byte, docName string) (string, error) {
	base := strings.TrimRight(p.BaseURL, "/")
	if err := h.check(base); err != nil {
		return "", err
	}
	switch p.Kind {
	case "docusign":
		signers := []map[string]any{}
		for i, sg := range env.Signers {
			signers = append(signers, map[string]any{"email": sg.Email, "name": sg.Name, "recipientId": fmt.Sprint(i + 1), "routingOrder": fmt.Sprint(sg.Order)})
		}
		body := map[string]any{"emailSubject": env.Title, "status": "sent",
			"documents":  []map[string]any{{"documentBase64": base64.StdEncoding.EncodeToString(doc), "name": docName, "fileExtension": "pdf", "documentId": "1"}},
			"recipients": map[string]any{"signers": signers}}
		req, err := jsonReq(ctx, "POST", base+"/restapi/v2.1/accounts/"+p.AccountID+"/envelopes", secret, body)
		if err != nil {
			return "", err
		}
		b, code, err := h.do(req, 1<<20)
		if err != nil || !ok2xx(code) {
			return "", fmt.Errorf("docusign: %d %v", code, err)
		}
		var out struct {
			EnvelopeID string `json:"envelopeId"`
		}
		if json.Unmarshal(b, &out) != nil || out.EnvelopeID == "" {
			return "", fmt.Errorf("docusign: answer without envelope")
		}
		return out.EnvelopeID, nil
	case "adobe":
		var buf bytes.Buffer
		mw := multipart.NewWriter(&buf)
		hd := textproto.MIMEHeader{}
		hd.Set("Content-Disposition", `form-data; name="File"; filename="`+safeName(docName)+`"`)
		hd.Set("Content-Type", "application/pdf")
		fw, _ := mw.CreatePart(hd)
		_, _ = fw.Write(doc)
		_ = mw.WriteField("File-Name", docName)
		_ = mw.Close()
		req, err := http.NewRequestWithContext(ctx, "POST", base+"/api/rest/v6/transientDocuments", &buf)
		if err != nil {
			return "", err
		}
		req.Header.Set("Content-Type", mw.FormDataContentType())
		req.Header.Set("Authorization", "Bearer "+secret)
		b, code, err := h.do(req, 1<<20)
		if err != nil || !ok2xx(code) {
			return "", fmt.Errorf("adobe upload: %d %v", code, err)
		}
		var up struct {
			ID string `json:"transientDocumentId"`
		}
		if json.Unmarshal(b, &up) != nil || up.ID == "" {
			return "", fmt.Errorf("adobe: upload without id")
		}
		members := []map[string]any{}
		for _, sg := range env.Signers {
			members = append(members, map[string]any{"memberInfos": []map[string]any{{"email": sg.Email}}, "order": sg.Order, "role": "SIGNER"})
		}
		body := map[string]any{"fileInfos": []map[string]any{{"transientDocumentId": up.ID}}, "name": env.Title, "participantSetsInfo": members,
			"signatureType": "ESIGN", "state": "IN_PROCESS"}
		req, err = jsonReq(ctx, "POST", base+"/api/rest/v6/agreements", secret, body)
		if err != nil {
			return "", err
		}
		b, code, err = h.do(req, 1<<20)
		if err != nil || !ok2xx(code) {
			return "", fmt.Errorf("adobe agreement: %d %v", code, err)
		}
		var ag struct {
			ID string `json:"id"`
		}
		if json.Unmarshal(b, &ag) != nil || ag.ID == "" {
			return "", fmt.Errorf("adobe: agreement without id")
		}
		return ag.ID, nil
	case "webhook":
		payload := map[string]any{"event": "envelope.send", "envelope_id": env.ID, "title": env.Title, "doc_type": env.DocType, "amount": env.Amount, "currency": env.Currency,
			"deadline": env.Deadline, "nom151": env.NOM151, "signers": env.Signers, "document_name": docName, "document_base64": base64.StdEncoding.EncodeToString(doc)}
		b, _ := json.Marshal(payload)
		req, err := http.NewRequestWithContext(ctx, "POST", base, bytes.NewReader(b))
		if err != nil {
			return "", err
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("X-Signature", Sign(secret, b))
		rb, code, err := h.do(req, 1<<20)
		if err != nil || !ok2xx(code) {
			return "", fmt.Errorf("webhook: %d %v", code, err)
		}
		var out struct {
			ID string `json:"id"`
		}
		if json.Unmarshal(rb, &out) == nil && out.ID != "" {
			return out.ID, nil
		}
		return env.ID, nil
	}
	return "", fmt.Errorf("provider %q not supported", p.Kind)
}

func (h *HTTPSender) Status(ctx context.Context, p Provider, secret string, env Envelope) (string, []byte, []byte, error) {
	base := strings.TrimRight(p.BaseURL, "/")
	if err := h.check(base); err != nil {
		return "", nil, nil, err
	}
	get := func(url string, limit int64) ([]byte, error) {
		req, err := http.NewRequestWithContext(ctx, "GET", url, nil)
		if err != nil {
			return nil, err
		}
		req.Header.Set("Authorization", "Bearer "+secret)
		b, code, err := h.do(req, limit)
		if err != nil || !ok2xx(code) {
			return nil, fmt.Errorf("%d %v", code, err)
		}
		return b, nil
	}
	const maxPDF = 40 << 20
	switch p.Kind {
	case "docusign":
		root := base + "/restapi/v2.1/accounts/" + p.AccountID + "/envelopes/" + env.ProviderID
		b, err := get(root, 1<<20)
		if err != nil {
			return "", nil, nil, err
		}
		var st struct {
			Status string `json:"status"`
		}
		_ = json.Unmarshal(b, &st)
		switch strings.ToLower(st.Status) {
		case "completed":
			signed, err := get(root+"/documents/combined", maxPDF)
			if err != nil {
				return "", nil, nil, err
			}
			cert, _ := get(root+"/documents/certificate", maxPDF)
			return EnvSigned, signed, cert, nil
		case "declined", "voided":
			return EnvDeclined, nil, nil, nil
		}
		return EnvSent, nil, nil, nil
	case "adobe":
		root := base + "/api/rest/v6/agreements/" + env.ProviderID
		b, err := get(root, 1<<20)
		if err != nil {
			return "", nil, nil, err
		}
		var st struct {
			Status string `json:"status"`
		}
		_ = json.Unmarshal(b, &st)
		switch strings.ToUpper(st.Status) {
		case "SIGNED":
			signed, err := get(root+"/combinedDocument", maxPDF)
			if err != nil {
				return "", nil, nil, err
			}
			cert, _ := get(root+"/auditTrail", maxPDF)
			return EnvSigned, signed, cert, nil
		case "CANCELLED", "REJECTED":
			return EnvDeclined, nil, nil, nil
		case "EXPIRED":
			return EnvExpired, nil, nil, nil
		}
		return EnvSent, nil, nil, nil
	}
	return EnvSent, nil, nil, nil
}
