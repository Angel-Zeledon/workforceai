package slackapp

import (
	"context"
	"fmt"
	"net/url"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// ---- Slack as an entry to the assistant ----
//
// A person writes to the bot (@mention in a channel, a direct message, or /workforce <question>). The question goes
// through the SAME router as the employee chat (/asistente), acting as the platform user the Slack account maps to
// (one-time code or e-mail verified on both sides, never the Slack payload alone). Everything the web app applies
// applies here: the person's role, the agents they may use, budgets and quotas, DLP, the kill switch and the audit.

// Answer codes (Answer.Code) that the channel turns into a plain sentence in the language of the organization.
const (
	CodeNoAgent = "no_agent" // none of the enabled departments has an agent that covers it
	CodeNoRight = "forbidden"
	CodeLimit   = "limit" // the person's or the department's quota / budget
	CodeDLP     = "dlp"   // the text or a file carries data the company does not let out
	CodePaused  = "paused"
	CodeFailed  = "failed"
)

// Attachment is a file shared in Slack, already downloaded (bounded).
type Attachment struct {
	Name string
	Mime string
	Data []byte
}

// Question is what the channel asks the platform on behalf of a person.
type Question struct {
	Org    string
	UserID string // the platform user the Slack account maps to
	Text   string
	// OfficeIDs are the departments enabled for Slack; only agents of these (and of the ones below) may answer.
	OfficeIDs []string
	// Key makes a retried delivery post once (the Slack event id).
	Key         string
	Attachments []Attachment
	// Wait bounds how long to wait for the reply.
	Wait time.Duration
}

// Answer is what comes back.
type Answer struct {
	Answered  bool // false: accepted but not finished (the answer will be in the app)
	Code      string
	AgentName string
	Text      string
	Sources   []string
	RequestID string
	// Notes are warnings to show with the answer (for example a file that was left out by the DLP rules).
	Notes []string
}

// Asker is what the channel needs from the platform to answer people. The api package implements it with the same
// router and checks as the employee chat.
type Asker interface {
	Ask(ctx context.Context, q Question) (Answer, error)
}

// File limits (Slack files are downloaded only with the bot token and only from Slack's file host).
const (
	maxFiles     = 3
	maxFileBytes = 2 << 20
	askWait      = 90 * time.Second
)

// SlackFile is the part of a shared file the channel reads.
type SlackFile struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Mime     string `json:"mimetype"`
	Size     int    `json:"size"`
	URL      string `json:"url_private_download"`
	Filetype string `json:"filetype"`
}

var reMention = regexp.MustCompile(`<@[A-Z0-9]+(\|[^>]*)?>`)

// cleanQuestion removes the mention of the bot and Slack's markup noise, leaving what the person wrote.
func cleanQuestion(txt string) string {
	txt = reMention.ReplaceAllString(txt, "")
	txt = strings.NewReplacer("&amp;", "&", "&lt;", "<", "&gt;", ">").Replace(txt)
	return strings.TrimSpace(txt)
}

func cleanOffices(in []string) ([]string, error) {
	out := []string{}
	seen := map[string]bool{}
	for _, id := range in {
		id = strings.TrimSpace(id)
		if id == "" || seen[id] {
			continue
		}
		if len(id) > 80 {
			return nil, fmt.Errorf("%w: invalid department id", domain.ErrInvalid)
		}
		seen[id] = true
		out = append(out, id)
	}
	if len(out) > 200 {
		return nil, fmt.Errorf("%w: too many departments", domain.ErrInvalid)
	}
	return out, nil
}

func eventsURL(public, org string) string {
	p := "/api/v1/channels/slack/" + url.PathEscape(org) + "/events"
	if base := strings.TrimRight(public, "/"); base != "" {
		return base + p
	}
	return p
}

// EventsPath is the path of the Events API request URL of an organization (relative to the API base).
func EventsPath(org string) string { return eventsURL("", org) }

// ask runs one question end to end and returns the message to show. It never returns an error: every failure is a
// sentence the person can act on.
func (s *Service) ask(ctx context.Context, org string, rec Record, bot, team, slackUser, txt string, files []SlackFile, key string) Msg {
	loc := rec.Locale
	if !rec.Enabled || !rec.AskEnabled || s.Ask == nil {
		return Msg{Text: tr(loc, "aAskOff")}
	}
	who, why := s.resolve(ctx, org, rec, bot, team, slackUser)
	switch why {
	case "":
	case OutcomeUnlinked:
		s.auditAsk(ctx, org, "slack:"+team+":"+slackUser, "", "unlinked", "", 0)
		return Msg{Text: fmt.Sprintf(tr(loc, "rUnlinked"), DefaultCommand)}
	case OutcomeNotMember:
		return Msg{Text: tr(loc, "rNotMember")}
	default:
		return Msg{Text: tr(loc, "rFail")}
	}
	txt = cleanQuestion(txt)
	if txt == "" && len(files) == 0 {
		return Msg{Text: tr(loc, "aEmpty")}
	}
	if len(rec.OfficeIDs) == 0 {
		s.auditAsk(ctx, org, who.Member.UserID, "", "no_office_enabled", "", 0)
		return Msg{Text: tr(loc, "aNoOffice")}
	}
	if s.Controls != nil {
		if kill, _ := s.Controls(ctx, org); kill != "" && kill != "none" {
			s.auditAsk(ctx, org, who.Member.UserID, "", "kill_switch", "", 0)
			return Msg{Text: tr(loc, "aPaused")}
		}
	}
	var atts []Attachment
	var notes []string
	for i, f := range files {
		if i >= maxFiles {
			notes = append(notes, tr(loc, "aTooManyFiles"))
			break
		}
		if f.Size > maxFileBytes {
			notes = append(notes, fmt.Sprintf(tr(loc, "aFileBig"), esc(clip(f.Name, 60))))
			continue
		}
		b, err := s.Slack.Download(ctx, bot, f.URL, maxFileBytes)
		if err != nil {
			notes = append(notes, fmt.Sprintf(tr(loc, "aFileFail"), esc(clip(f.Name, 60))))
			continue
		}
		atts = append(atts, Attachment{Name: clip(oneLine(f.Name), 120), Mime: f.Mime, Data: b})
	}
	ans, err := s.Ask.Ask(ctx, Question{Org: org, UserID: who.Member.UserID, Text: txt, OfficeIDs: rec.OfficeIDs, Key: key, Attachments: atts, Wait: askWait})
	if err != nil {
		s.log().Warn("slackapp: ask", "org", org, "err", err)
		s.auditAsk(ctx, org, who.Member.UserID, "", "failed", "", len(atts))
		return Msg{Text: tr(loc, "aFail")}
	}
	ans.Notes = append(notes, ans.Notes...)
	outcome := "answered"
	switch {
	case ans.Code != "":
		outcome = ans.Code
	case !ans.Answered:
		outcome = "pending"
	}
	s.auditAsk(ctx, org, who.Member.UserID, ans.AgentName, outcome, ans.RequestID, len(atts))
	return s.answerMsg(loc, ans)
}

func (s *Service) auditAsk(ctx context.Context, org, actor, agent, outcome, request string, files int) {
	// Metadata only: the question and the answer never go into the audit entry.
	s.audit(ctx, org, domain.AuditLog{Actor: actor, Action: "channel.slack.ask", Entity: "request", EntityID: request,
		Details: map[string]any{"channel": "slack", "outcome": outcome, "agent": agent, "files": files}})
}

// answerMsg renders the reply: the text, which agent answered, the sources and «Ver traza».
func (s *Service) answerMsg(loc string, a Answer) Msg {
	switch a.Code {
	case "":
	case CodeNoAgent:
		return Msg{Text: tr(loc, "aNoAgent")}
	case CodeNoRight:
		return Msg{Text: tr(loc, "rForbidden")}
	case CodeLimit:
		return Msg{Text: tr(loc, "aLimit")}
	case CodeDLP:
		return Msg{Text: tr(loc, "aDLP")}
	case CodePaused:
		return Msg{Text: tr(loc, "aPaused")}
	default:
		return Msg{Text: tr(loc, "aFail")}
	}
	if !a.Answered {
		m := Msg{Text: tr(loc, "aPending")}
		if a.AgentName != "" {
			m.Text = fmt.Sprintf(tr(loc, "aPendingBy"), clip(oneLine(a.AgentName), 60))
		}
		return m
	}
	body := clip(a.Text, 2800)
	blocks := []map[string]any{{"type": "section", "text": mrkdwn(escText(body))}}
	meta := []string{}
	if a.AgentName != "" {
		meta = append(meta, fmt.Sprintf(tr(loc, "aBy"), esc(clip(oneLine(a.AgentName), 60))))
	}
	if len(a.Sources) > 0 {
		src := make([]string, 0, len(a.Sources))
		for i, x := range a.Sources {
			if i == 5 {
				break
			}
			src = append(src, esc(clip(oneLine(x), 60)))
		}
		meta = append(meta, tr(loc, "aSources")+": "+strings.Join(src, ", "))
	}
	for _, n := range a.Notes {
		meta = append(meta, ":warning: "+n)
	}
	if len(meta) > 0 {
		blocks = append(blocks, map[string]any{"type": "context", "elements": []map[string]any{mrkdwn(strings.Join(meta, "  ·  "))}})
	}
	if link := s.traceURL(a.RequestID); link != "" {
		blocks = append(blocks, map[string]any{"type": "actions", "block_id": "ask_trace",
			"elements": []map[string]any{{"type": "button", "action_id": ActionOpen, "text": plain(tr(loc, "aTrace")), "url": link}}})
	}
	return Msg{Text: clip(oneLine(body), 300), Blocks: blocks}
}

// escText escapes what Slack would interpret as markup or a mention in an answer (an agent's text is untrusted:
// it must not be able to ping @channel or build a link with a hidden target).
func escText(s string) string {
	return strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;").Replace(s)
}

func (s *Service) traceURL(requestID string) string {
	if requestID == "" || s.appURL() == "" {
		return ""
	}
	return s.appURL() + "/trazas?solicitud=" + url.QueryEscape(requestID)
}
