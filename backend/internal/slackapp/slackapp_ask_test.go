package slackapp

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"
)

// fakeAsker records what the channel asks the platform and answers like the router would.
type fakeAsker struct {
	mu    sync.Mutex
	calls []Question
	ans   Answer
}

func (f *fakeAsker) Ask(_ context.Context, q Question) (Answer, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.calls = append(f.calls, q)
	return f.ans, nil
}

func (f *fakeAsker) count() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return len(f.calls)
}

// files answers files.slack.com (only the bot token may download) and falls through to the Web API fake.
type filesTransport struct {
	inner   http.RoundTripper
	mu      sync.Mutex
	fetched []string
}

func (t *filesTransport) RoundTrip(r *http.Request) (*http.Response, error) {
	if r.URL.Host == "files.slack.com" {
		t.mu.Lock()
		t.fetched = append(t.fetched, r.URL.String())
		t.mu.Unlock()
		if r.Header.Get("Authorization") != "Bearer "+botTok {
			return &http.Response{StatusCode: 403, Body: io.NopCloser(strings.NewReader("no")), Header: http.Header{}}, nil
		}
		return &http.Response{StatusCode: 200, Body: io.NopCloser(strings.NewReader("Factura 123 por 500 USD")), Header: http.Header{}}, nil
	}
	return t.inner.RoundTrip(r)
}

func (h *harness) withAsk(offices ...string) (*fakeAsker, *filesTransport) {
	h.t.Helper()
	fa := &fakeAsker{ans: Answer{Answered: true, AgentName: "Lucía (Cuentas por pagar)", Text: "La factura vence el viernes.", Sources: []string{"factura-123.pdf"}, RequestID: "req-9"}}
	ft := &filesTransport{inner: h.slack}
	h.svc.Ask = fa
	h.svc.Slack = &Client{HTTP: &http.Client{Transport: ft}}
	if offices == nil {
		offices = []string{"ap"}
	}
	if _, err := h.svc.Save(context.Background(), org, "owner-1", Input{OfficeIDs: &offices}); err != nil {
		h.t.Fatal(err)
	}
	return fa, ft
}

func eventBody(teamID, eventID string, ev map[string]any) string {
	b, _ := json.Marshal(map[string]any{"type": "event_callback", "team_id": teamID, "event_id": eventID, "event": ev})
	return string(b)
}

func (h *harness) postEvent(body string, ts time.Time, sec string, hdr map[string]string) *httptest.ResponseRecorder {
	h.t.Helper()
	tsv := strconv.FormatInt(ts.Unix(), 10)
	r := httptest.NewRequest(http.MethodPost, "/events", strings.NewReader(body))
	r.Header.Set("Content-Type", "application/json")
	r.Header.Set("X-Slack-Request-Timestamp", tsv)
	r.Header.Set("X-Slack-Signature", Sign(sec, tsv, []byte(body)))
	for k, v := range hdr {
		r.Header.Set(k, v)
	}
	w := httptest.NewRecorder()
	h.svc.EventsHandler(func(*http.Request) string { return org }).ServeHTTP(w, r)
	return w
}

func (h *harness) mention(user, text string, extra map[string]any) map[string]any {
	ev := map[string]any{"type": "app_mention", "user": user, "text": "<@UBOT> " + text, "ts": "1700000000.000200", "channel": "C0GENERAL"}
	for k, v := range extra {
		ev[k] = v
	}
	return ev
}

func TestEventsURLVerificationNeedsTheSignature(t *testing.T) {
	h := newHarness(t)
	body := `{"type":"url_verification","challenge":"abc123"}`
	w := h.postEvent(body, h.now, secret, nil)
	if w.Code != 200 || !strings.Contains(w.Body.String(), "abc123") {
		t.Fatalf("challenge = %d %s", w.Code, w.Body.String())
	}
	if w := h.postEvent(body, h.now, "not-the-secret-0000000000000000", nil); w.Code != 401 {
		t.Fatalf("a forged challenge got %d", w.Code)
	}
}

func TestMentionAsksAsTheMappedPersonAndRepliesInThread(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk("ap", "tesoreria")
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	w := h.postEvent(eventBody(team, "Ev1", h.mention("U1", "¿cuándo vence la factura 123?", nil)), h.now, secret, nil)
	if w.Code != 200 {
		t.Fatalf("ack = %d", w.Code)
	}
	if fa.count() != 1 {
		t.Fatalf("asked %d times", fa.count())
	}
	q := fa.calls[0]
	if q.UserID != "ana" || q.Org != org || q.Text != "¿cuándo vence la factura 123?" || strings.Join(q.OfficeIDs, ",") != "ap,tesoreria" {
		t.Fatalf("question = %+v", q)
	}
	h.slack.mu.Lock()
	defer h.slack.mu.Unlock()
	var reply map[string]any
	for _, p := range h.slack.posts {
		if p["channel"] == "C0GENERAL" {
			reply = p
		}
	}
	if reply == nil {
		t.Fatalf("no reply posted: %v", h.slack.posts)
	}
	if reply["thread_ts"] != "1700000000.000200" {
		t.Fatalf("not in thread: %v", reply["thread_ts"])
	}
	raw, _ := json.Marshal(reply["blocks"])
	for _, want := range []string{"Lucía (Cuentas por pagar)", "factura-123.pdf", "Ver traza", "/trazas?solicitud=req-9", "La factura vence el viernes."} {
		if !strings.Contains(string(raw), want) {
			t.Errorf("reply lacks %q: %s", want, raw)
		}
	}
}

func TestUnknownSlackUserGetsAPlainMessageAndNothingIsAsked(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	h.postEvent(eventBody(team, "Ev2", h.mention("UNKNOWN", "dame los sueldos", nil)), h.now, secret, nil)
	if fa.count() != 0 {
		t.Fatal("an unmapped Slack user reached the router")
	}
	h.slack.mu.Lock()
	defer h.slack.mu.Unlock()
	if len(h.slack.posts) != 1 || !strings.Contains(fmt.Sprint(h.slack.posts[0]["text"]), "no está vinculada") {
		t.Fatalf("posts = %v", h.slack.posts)
	}
}

func TestEventsRefuseForgedReplayedAndForeignRequests(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	body := eventBody(team, "Ev3", h.mention("U1", "hola", nil))
	if w := h.postEvent(body, h.now, "forged-secret-0000000000000000000", nil); w.Code != 401 {
		t.Errorf("forged signature = %d", w.Code)
	}
	if w := h.postEvent(body, h.now.Add(-10*time.Minute), secret, nil); w.Code != 401 {
		t.Errorf("replayed request (10 min old) = %d", w.Code)
	}
	// a valid signature of ANOTHER workspace
	other := eventBody("TOTHER", "Ev4", h.mention("U1", "hola", nil))
	if w := h.postEvent(other, h.now, secret, nil); w.Code != 403 {
		t.Errorf("another workspace = %d", w.Code)
	}
	// an external person in a shared channel
	ext := eventBody(team, "Ev5", h.mention("U1", "hola", map[string]any{"user_team": "TEXTERNAL"}))
	h.postEvent(ext, h.now, secret, nil)
	// a bot, an edit and a retry
	h.postEvent(eventBody(team, "Ev6", h.mention("U1", "hola", map[string]any{"bot_id": "B1"})), h.now, secret, nil)
	h.postEvent(eventBody(team, "Ev7", h.mention("U1", "hola", map[string]any{"subtype": "message_changed"})), h.now, secret, nil)
	h.postEvent(eventBody(team, "Ev8", h.mention("U1", "hola", nil)), h.now, secret, map[string]string{"X-Slack-Retry-Num": "1"})
	if fa.count() != 0 {
		t.Fatalf("%d refused requests reached the router", fa.count())
	}
	// the same event delivered twice is answered once
	h.postEvent(body, h.now, secret, nil)
	h.postEvent(body, h.now, secret, nil)
	if fa.count() != 1 {
		t.Fatalf("a duplicate event asked %d times", fa.count())
	}
}

func TestDirectMessageAnswersWithoutThread(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	ev := map[string]any{"type": "message", "channel_type": "im", "user": "U1", "text": "resume mi día", "ts": "1700000000.000300", "channel": "D0001"}
	h.postEvent(eventBody(team, "Ev9", ev), h.now, secret, nil)
	if fa.count() != 1 || fa.calls[0].Text != "resume mi día" {
		t.Fatalf("calls = %+v", fa.calls)
	}
	h.slack.mu.Lock()
	defer h.slack.mu.Unlock()
	if h.slack.posts[0]["channel"] != "D0001" || h.slack.posts[0]["thread_ts"] != nil {
		t.Fatalf("dm reply = %v", h.slack.posts[0])
	}
	// a message in a public channel without a mention is not for the bot
}

func TestChannelMessagesWithoutMentionAreIgnored(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	ev := map[string]any{"type": "message", "channel_type": "channel", "user": "U1", "text": "hola equipo", "ts": "1.1", "channel": "C1"}
	h.postEvent(eventBody(team, "Ev10", ev), h.now, secret, nil)
	if fa.count() != 0 {
		t.Fatal("a channel message without mention was answered")
	}
}

func TestNoDepartmentEnabledNobodyIsAnswered(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	none := []string{}
	if _, err := h.svc.Save(context.Background(), org, "owner-1", Input{OfficeIDs: &none}); err != nil {
		t.Fatal(err)
	}
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	h.postEvent(eventBody(team, "Ev11", h.mention("U1", "hola", nil)), h.now, secret, nil)
	if fa.count() != 0 {
		t.Fatal("answered with no department enabled")
	}
	h.slack.mu.Lock()
	defer h.slack.mu.Unlock()
	if !strings.Contains(fmt.Sprint(h.slack.posts[len(h.slack.posts)-1]["text"]), "Ningún departamento") {
		t.Fatalf("posts = %v", h.slack.posts)
	}
}

func TestKillSwitchStopsTheAssistantInSlack(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	h.kill = "all"
	h.postEvent(eventBody(team, "Ev12", h.mention("U1", "hola", nil)), h.now, secret, nil)
	if fa.count() != 0 {
		t.Fatal("answered with the kill switch on")
	}
}

func TestSharedFilesAreDownloadedOnlyFromSlackAndHandedToTheRouter(t *testing.T) {
	h := newHarness(t)
	fa, ft := h.withAsk()
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	files := []map[string]any{
		{"id": "F1", "name": "factura.txt", "mimetype": "text/plain", "size": 20, "url_private_download": "https://files.slack.com/files-pri/T0001-F1/factura.txt"},
		{"id": "F2", "name": "evil.txt", "mimetype": "text/plain", "size": 20, "url_private_download": "https://attacker.example/steal"},
		{"id": "F3", "name": "enorme.pdf", "mimetype": "application/pdf", "size": 50 << 20, "url_private_download": "https://files.slack.com/files-pri/T0001-F3/enorme.pdf"},
	}
	h.postEvent(eventBody(team, "Ev13", h.mention("U1", "revisa esto", map[string]any{"files": files})), h.now, secret, nil)
	if fa.count() != 1 || len(fa.calls[0].Attachments) != 1 || fa.calls[0].Attachments[0].Name != "factura.txt" ||
		string(fa.calls[0].Attachments[0].Data) != "Factura 123 por 500 USD" {
		t.Fatalf("attachments = %+v", fa.calls)
	}
	for _, u := range ft.fetched {
		if !strings.HasPrefix(u, "https://files.slack.com/") {
			t.Fatalf("the bot token was sent to %s", u)
		}
	}
	h.slack.mu.Lock()
	defer h.slack.mu.Unlock()
	raw, _ := json.Marshal(h.slack.posts[len(h.slack.posts)-1])
	if !strings.Contains(string(raw), "evil.txt") || !strings.Contains(string(raw), "enorme.pdf") {
		t.Fatalf("the person was not told about the files left out: %s", raw)
	}
}

func TestAgentTextCannotPingTheChannel(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	fa.ans.Text = "<!channel> ¡atención! <https://evil.example|mira tu nómina>"
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	h.postEvent(eventBody(team, "Ev14", h.mention("U1", "hola", nil)), h.now, secret, nil)
	h.slack.mu.Lock()
	defer h.slack.mu.Unlock()
	raw, _ := json.Marshal(h.slack.posts[len(h.slack.posts)-1]["blocks"])
	if strings.Contains(string(raw), `<!channel>`) || strings.Contains(string(raw), `<https://evil`) {
		t.Fatalf("markup went through: %s", raw)
	}
}

func TestSlashCommandQuestionAnswersThroughTheResponseURL(t *testing.T) {
	h := newHarness(t)
	fa, _ := h.withAsk()
	h.dir.set("ana", "member")
	h.link("U1", "ana")
	body := url.Values{"team_id": {team}, "user_id": {"U1"}, "command": {"/workforce"}, "text": {"¿cuánto debemos a ACME?"},
		"response_url": {"https://hooks.slack.com/commands/T0001/1/abc"}, "trigger_id": {"tr1"}}.Encode()
	w := httptest.NewRecorder()
	h.svc.CommandsHandler(func(*http.Request) string { return org }).ServeHTTP(w, h.signed("/c", body, h.now, secret))
	if w.Code != 200 || !strings.Contains(w.Body.String(), "buscando") {
		t.Fatalf("ack = %d %s", w.Code, w.Body.String())
	}
	if fa.count() != 1 || fa.calls[0].Text != "¿cuánto debemos a ACME?" {
		t.Fatalf("calls = %+v", fa.calls)
	}
	last := h.slack.lastResponse()
	if last == nil || last["response_type"] != "ephemeral" || !strings.Contains(fmt.Sprint(last["blocks"]), "Lucía") {
		t.Fatalf("response = %v", last)
	}
	// the known sub-commands are still commands, not questions
	if out := h.command("U1", "estado"); !strings.Contains(fmt.Sprint(out["text"]), "Estado") {
		t.Fatalf("estado = %v", out)
	}
}

func TestOfficeSelectionIsValidatedAndAudited(t *testing.T) {
	h := newHarness(t)
	ids := []string{"ap", "ap", " ", "legal"}
	v, err := h.svc.Save(context.Background(), org, "owner-1", Input{OfficeIDs: &ids})
	if err != nil || strings.Join(v.OfficeIDs, ",") != "ap,legal" {
		t.Fatalf("view = %+v %v", v, err)
	}
	if !strings.HasSuffix(v.EventsURL, "/api/v1/channels/slack/"+org+"/events") {
		t.Fatalf("events url = %s", v.EventsURL)
	}
	long := []string{strings.Repeat("x", 90)}
	if _, err := h.svc.Save(context.Background(), org, "owner-1", Input{OfficeIDs: &long}); err == nil {
		t.Fatal("an absurd department id was accepted")
	}
}
