package siem

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/audit"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/sanitize"
)

// Event is one audit entry as it leaves the platform. Seq, Hash and PrevHash are the ones of the chain (the receiver can see the
// order and that nothing is missing; recomputing the hash needs the unmasked entry, which the platform's own export offers).
type Event struct {
	Seq       int64  `json:"seq"`
	ID        string `json:"id"`
	TS        string `json:"ts"`
	OrgID     string `json:"org_id"`
	Actor     string `json:"actor"`
	Action    string `json:"action"`
	Entity    string `json:"entity"`
	EntityID  string `json:"entity_id"`
	RequestID string `json:"request_id,omitempty"`
	TraceID   string `json:"trace_id,omitempty"` // W3C trace id of the execution, when the entry belongs to one
	Details   any    `json:"details,omitempty"`
	PrevHash  string `json:"prev_hash"`
	Hash      string `json:"hash"`
	PII       string `json:"pii_mode"`
}

var emailRe = regexp.MustCompile(`[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}`)

// keepStrict are the metadata keys that survive the strict mode: numbers and identifiers of the platform, no free text.
var keepStrict = map[string]bool{"trace_id": true, "agent_id": true, "agent_version": true, "risk": true, "cost_usd": true, "count": true,
	"decision": true, "status": true, "office_id": true, "task_id": true}

// Shape turns a chained entry into the event of a sink, applying the sink's data mode. Secrets are masked in every mode.
func Shape(e domain.AuditLog, mode string) Event {
	ev := Event{Seq: e.Seq, ID: e.ID, TS: audit.FormatTS(e.TS), OrgID: e.OrgID, Actor: e.Actor, Action: e.Action, Entity: e.Entity,
		EntityID: e.EntityID, RequestID: e.RequestID, PrevHash: e.PrevHash, Hash: e.Hash, PII: mode}
	d := audit.NormalizeDetails(e.Details)
	if m, ok := d.(map[string]any); ok {
		if t, ok := m["trace_id"].(string); ok {
			ev.TraceID = t
		}
	}
	switch mode {
	case PIIStrict:
		sum := sha256.Sum256([]byte(e.OrgID + "\x00" + e.Actor))
		if e.Actor != "" && e.Actor != "system" {
			ev.Actor = "u:" + hex.EncodeToString(sum[:6])
		}
		if m, ok := d.(map[string]any); ok {
			kept := map[string]any{}
			for k, v := range m {
				if keepStrict[k] {
					kept[k] = cleanValue(v, false)
				}
			}
			ev.Details = kept
		}
		ev.RequestID = ""
	case PIIAllow:
		ev.Details = cleanValue(d, false)
	default:
		ev.PII = PIIMask
		ev.Details = cleanValue(d, true)
	}
	ev.Actor, ev.EntityID = clean(ev.Actor, mode != PIIAllow), clean(ev.EntityID, mode != PIIAllow)
	return ev
}

func clean(s string, pii bool) string {
	s = sanitize.RedactSecrets(s, nil)
	if pii {
		s = emailRe.ReplaceAllString(sanitize.RedactPII(s), "[email]")
	}
	return s
}

func cleanValue(v any, pii bool) any {
	switch t := v.(type) {
	case map[string]any:
		out := make(map[string]any, len(t))
		for k, vv := range t {
			out[k] = cleanValue(vv, pii)
		}
		return out
	case []any:
		out := make([]any, len(t))
		for i, vv := range t {
			out[i] = cleanValue(vv, pii)
		}
		return out
	case string:
		return clean(t, pii)
	}
	return v
}

// BatchID is the idempotency key of a batch: the same entries always give the same one.
func BatchID(org string, evs []Event) string {
	if len(evs) == 0 {
		return ""
	}
	last := evs[len(evs)-1]
	h := last.Hash
	if len(h) > 12 {
		h = h[:12]
	}
	return fmt.Sprintf("%s:%d-%d:%s", org, evs[0].Seq, last.Seq, h)
}

func tsNano(ts string) string {
	t, err := time.Parse("2006-01-02T15:04:05.000000Z07:00", ts)
	if err != nil {
		t = time.Now()
	}
	return strconv.FormatInt(t.UnixNano(), 10)
}

// ---- OTLP/HTTP logs (JSON encoding) ----

func attr(k string, v any) map[string]any {
	switch t := v.(type) {
	case int64:
		return map[string]any{"key": k, "value": map[string]any{"intValue": strconv.FormatInt(t, 10)}}
	case bool:
		return map[string]any{"key": k, "value": map[string]any{"boolValue": t}}
	}
	return map[string]any{"key": k, "value": map[string]any{"stringValue": fmt.Sprint(v)}}
}

// OTLPBody renders the batch as an ExportLogsServiceRequest (OTLP/HTTP, JSON). The trace id of an execution rides in the record's
// traceId, so the company's observability tool links the audit trail with the traces of the same request.
func OTLPBody(org string, evs []Event) []byte {
	recs := make([]map[string]any, 0, len(evs))
	for _, e := range evs {
		attrs := []map[string]any{attr("audit.seq", e.Seq), attr("audit.id", e.ID), attr("audit.hash", e.Hash), attr("audit.prev_hash", e.PrevHash),
			attr("audit.actor", e.Actor), attr("audit.action", e.Action), attr("audit.entity", e.Entity), attr("audit.entity_id", e.EntityID),
			attr("audit.pii_mode", e.PII), attr("enduser.id", e.Actor)}
		if e.RequestID != "" {
			attrs = append(attrs, attr("request.id", e.RequestID))
		}
		if e.Details != nil {
			b, _ := json.Marshal(e.Details)
			attrs = append(attrs, attr("audit.details", string(b)))
		}
		r := map[string]any{"timeUnixNano": tsNano(e.TS), "observedTimeUnixNano": strconv.FormatInt(time.Now().UnixNano(), 10),
			"severityNumber": sevNumber(e.Action), "severityText": sevText(e.Action), "body": map[string]any{"stringValue": e.Action}, "attributes": attrs}
		if len(e.TraceID) == 32 {
			r["traceId"] = e.TraceID
		}
		recs = append(recs, r)
	}
	b, _ := json.Marshal(map[string]any{"resourceLogs": []any{map[string]any{
		"resource":  map[string]any{"attributes": []map[string]any{attr("service.name", "aiworkforce-audit"), attr("organization.id", org)}},
		"scopeLogs": []any{map[string]any{"scope": map[string]any{"name": "aiworkforce.audit", "version": "1"}, "logRecords": recs}},
	}}})
	return b
}

var alarming = []string{"denied", "rejected", "revoked", "tamper", "blocked", "breach", "failed", "kill", "forbidden"}

func isAlarming(action string) bool {
	a := strings.ToLower(action)
	for _, w := range alarming {
		if strings.Contains(a, w) {
			return true
		}
	}
	return false
}

func sevNumber(action string) int {
	if isAlarming(action) {
		return 13 // WARN2
	}
	return 9 // INFO
}

func sevText(action string) string {
	if isAlarming(action) {
		return "WARN"
	}
	return "INFO"
}

// ---- CEF over syslog (RFC 5424, RFC 5425 framing) ----

func cefHeader(s string) string {
	return strings.NewReplacer(`\`, `\\`, `|`, `\|`, "\n", " ", "\r", " ").Replace(s)
}

func cefExt(s string) string {
	return strings.NewReplacer(`\`, `\\`, `=`, `\=`, "\n", `\n`, "\r", `\n`).Replace(s)
}

// CEF renders one event as an ArcSight Common Event Format line.
func CEF(e Event) string {
	sev := 3
	if isAlarming(e.Action) {
		sev = 7
	}
	ts, _ := time.Parse("2006-01-02T15:04:05.000000Z07:00", e.TS)
	ext := []string{"rt=" + strconv.FormatInt(ts.UnixMilli(), 10), "suser=" + cefExt(e.Actor), "externalId=" + strconv.FormatInt(e.Seq, 10),
		"cs1Label=orgId cs1=" + cefExt(e.OrgID), "cs2Label=entity cs2=" + cefExt(e.Entity+"/"+e.EntityID), "cs3Label=hash cs3=" + e.Hash,
		"cs4Label=prevHash cs4=" + e.PrevHash, "cs5Label=piiMode cs5=" + e.PII}
	if e.TraceID != "" {
		ext = append(ext, "cs6Label=traceId cs6="+e.TraceID)
	}
	if e.RequestID != "" {
		ext = append(ext, "requestContext="+cefExt(e.RequestID))
	}
	if e.Details != nil {
		b, _ := json.Marshal(e.Details)
		if len(b) > 4000 {
			b = append(b[:4000:4000], []byte("...")...)
		}
		ext = append(ext, "msg="+cefExt(string(b)))
	}
	return "CEF:0|AIWorkforce|AuditTrail|1|" + cefHeader(e.Action) + "|" + cefHeader(e.Action) + "|" + strconv.Itoa(sev) + "|" + strings.Join(ext, " ")
}

func sdEscape(s string) string {
	return strings.NewReplacer(`\`, `\\`, `"`, `\"`, `]`, `\]`).Replace(s)
}

// Syslog5424 renders the event as an RFC 5424 message (facility 13: log audit) carrying the CEF line, framed for TLS with octet
// counting (RFC 5425): "<length> <message>".
func Syslog5424(host string, e Event) []byte {
	pri := 13*8 + 6
	if isAlarming(e.Action) {
		pri = 13*8 + 4
	}
	if host == "" {
		host = "-"
	}
	msg := fmt.Sprintf("<%d>1 %s %s aiworkforce - AUDIT [aiwos@32473 org=\"%s\" seq=\"%d\"] %s", pri, strings.Replace(e.TS, ".000000Z", "Z", 1), host,
		sdEscape(e.OrgID), e.Seq, CEF(e))
	return []byte(strconv.Itoa(len(msg)) + " " + msg)
}
