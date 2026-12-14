package slackapp

import (
	"context"
	"encoding/json"
	"net/http"
	"strings"
	"time"
)

// ---- Events API (public; authenticated by the Slack signature) ----
//
//	POST /api/v1/channels/slack/{org}/events   Event Subscriptions request URL (app_mention, message.im)
//
// Same order of checks as the interactions: signature and replay window first, then the workspace, then the person.
// The ack goes back at once (Slack wants it within 3 s and re-sends otherwise); the answer is posted afterwards with
// chat.postMessage, in the thread of the mention or in the direct message.

type eventEnvelope struct {
	Type      string `json:"type"`
	Challenge string `json:"challenge"`
	TeamID    string `json:"team_id"`
	EventID   string `json:"event_id"`
	Event     struct {
		Type        string      `json:"type"`
		Subtype     string      `json:"subtype"`
		User        string      `json:"user"`
		Team        string      `json:"team"`
		UserTeam    string      `json:"user_team"`
		SourceTeam  string      `json:"source_team"`
		BotID       string      `json:"bot_id"`
		Text        string      `json:"text"`
		TS          string      `json:"ts"`
		ThreadTS    string      `json:"thread_ts"`
		Channel     string      `json:"channel"`
		ChannelType string      `json:"channel_type"`
		Files       []SlackFile `json:"files"`
	} `json:"event"`
}

// EventsHandler serves the Event Subscriptions request URL. orgOf reads {org} from the path.
func (s *Service) EventsHandler(orgOf func(*http.Request) string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		org := orgOf(r)
		rec, bot, body, ok := s.readVerified(w, r, org)
		if !ok {
			return
		}
		var env eventEnvelope
		if err := json.Unmarshal(body, &env); err != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		// The URL check Slack makes when the administrator saves the request URL. It is signed too, so only the
		// owner of the signing secret can pass it.
		if env.Type == "url_verification" {
			w.Header().Set("Content-Type", "application/json")
			_ = json.NewEncoder(w).Encode(map[string]string{"challenge": env.Challenge})
			return
		}
		if env.Type != "event_callback" {
			w.WriteHeader(http.StatusOK)
			return
		}
		// A workspace other than the one of the bot token never gets in, even with a valid signature.
		if rec.TeamID == "" || env.TeamID != rec.TeamID {
			s.log().Warn("slackapp: event from another workspace", "org", org)
			http.Error(w, "forbidden", http.StatusForbidden)
			return
		}
		w.WriteHeader(http.StatusOK)
		if r.Header.Get("X-Slack-Retry-Num") != "" {
			return // Slack re-sends when our ack was late; the first delivery is being handled
		}
		e := env.Event
		// Never answer ourselves or another bot, and never a message edit / delete.
		if e.BotID != "" || e.User == "" || e.User == rec.BotUserID || (e.Subtype != "" && e.Subtype != "file_share" && e.Subtype != "thread_broadcast") {
			return
		}
		// A person of another workspace in a shared (Slack Connect) channel is not one of ours.
		if (e.UserTeam != "" && e.UserTeam != rec.TeamID) || (e.SourceTeam != "" && e.SourceTeam != rec.TeamID) {
			s.log().Warn("slackapp: event from an external user", "org", org)
			return
		}
		switch {
		case e.Type == "app_mention":
		case e.Type == "message" && e.ChannelType == "im":
		default:
			return
		}
		key := "ev:" + env.EventID
		if env.EventID == "" {
			key = "ev:" + e.Channel + ":" + e.TS
		}
		claimed, err := s.Store.Claim(r.Context(), org, key, s.now())
		if err != nil {
			s.log().Warn("slackapp: claim", "org", org, "err", err)
			return
		}
		if !claimed {
			return
		}
		ctx := context.WithoutCancel(r.Context())
		s.spawn(func() {
			c, cancel := context.WithTimeout(ctx, askWait+30*time.Second)
			defer cancel()
			thread := ""
			if e.Type == "app_mention" {
				thread = e.ThreadTS
				if thread == "" {
					thread = e.TS
				}
			}
			msg := s.ask(c, org, rec, bot, env.TeamID, e.User, e.Text, e.Files, env.EventID)
			if _, _, err := s.Slack.PostReply(c, bot, e.Channel, thread, msg); err != nil {
				s.log().Warn("slackapp: reply", "org", org, "err", slackCode(err))
			}
			_ = s.Store.SetOutcome(c, org, key, "answered")
		})
	})
}

// nonQuestion lists the first words that are NOT a question.
var nonQuestion = map[string]bool{"vincular": true, "link": true, "desvincular": true, "unlink": true, "estado": true, "status": true,
	"pendientes": true, "pending": true, "pendentes": true, "ayuda": true, "help": true, "ajuda": true}

// commandQuestion returns the question a slash command carries ("" when it is another command). "preguntar <q>", "ask <q>" and
// a bare "<q>" all ask.
func commandQuestion(txt string) string {
	txt = strings.TrimSpace(txt)
	if txt == "" {
		return ""
	}
	first, rest, _ := strings.Cut(txt, " ")
	switch strings.ToLower(first) {
	case "preguntar", "ask", "perguntar":
		return strings.TrimSpace(rest)
	}
	if nonQuestion[strings.ToLower(first)] {
		return ""
	}
	return txt
}
