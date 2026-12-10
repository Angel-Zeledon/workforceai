package api

import (
	"net/http"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/chatread"
	"aiworkforce/backend/internal/domain"
)

// Reading the chats of the employees (internal/chatread, docs/auditoria-negocio/estructura-y-personas.md #3):
//
//	GET    /me/chat-privacy                      any member: what can be read of THEIR chats, by whom, on which basis, and
//	                                              (where the rule shows it) every read of them
//	GET    /settings/chat-read                   Cumplimiento (and the owner): the rules and the countries of the people
//	PUT    /settings/chat-read/rules             Cumplimiento: a rule of a country ("*" = everybody else); audited
//	DELETE /settings/chat-read/rules?country=XX  Cumplimiento: removes it (its people fall back to the default); audited
//	PUT    /settings/chat-read/people            TI or Cumplimiento: the country of a person; audited
//
// By default no personal chat is readable by anybody but its owner. The leader of a department never reads the text of
// a personal chat (private threads belong to their owner in the chat store); the one path that could, the compliance
// search and export, asks chatread, which is the only thing this file configures.
func (s *server) mountChatRead(r interface {
	Get(pattern string, h http.HandlerFunc)
	Put(pattern string, h http.HandlerFunc)
	Delete(pattern string, h http.HandlerFunc)
}) {
	if s.ChatRead == nil {
		return
	}
	r.Get("/me/chat-privacy", s.myChatPrivacy)
	r.Get("/settings/chat-read", s.guardFn(s.getChatRead, auth.FuncCompliance))
	r.Put("/settings/chat-read/rules", s.guardFn(s.putChatReadRule, auth.FuncCompliance))
	r.Delete("/settings/chat-read/rules", s.guardFn(s.deleteChatReadRule, auth.FuncCompliance))
	r.Put("/settings/chat-read/people", s.guardFn(s.putChatReadCountry, auth.FuncCompliance, auth.FuncPlatform))
}

// guardFn wraps a handler with the function guard (everybody when sign-in is off).
func (s *server) guardFn(h http.HandlerFunc, fs ...auth.Function) http.HandlerFunc {
	g := s.requireFunction(fs...)
	return func(w http.ResponseWriter, r *http.Request) { g(h).ServeHTTP(w, r) }
}

// GET /me/chat-privacy: the notice every person sees about their own chats.
func (s *server) myChatPrivacy(w http.ResponseWriter, r *http.Request) {
	n, err := s.ChatRead.NoticeFor(r.Context(), s.org(r), s.callerID(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, n)
}

func (s *server) getChatRead(w http.ResponseWriter, r *http.Request) {
	org := s.org(r)
	rules, err := s.ChatRead.Rules(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	cs, err := s.ChatRead.Store.Countries(r.Context(), org)
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"rules": rules, "countries": cs, "default_mode": chatread.ModeNone})
}

type chatReadRuleIn struct {
	Country        string `json:"country"`
	Mode           string `json:"mode"`
	LegalBasis     string `json:"legal_basis"`
	NotifyEmployee *bool  `json:"notify_employee"` // absent: shown to the employee (the default of a rule that allows reading)
}

func (s *server) putChatReadRule(w http.ResponseWriter, r *http.Request) {
	var in chatReadRuleIn
	if err := s.decode(w, r, &in); err != nil {
		return
	}
	notify := in.NotifyEmployee == nil || *in.NotifyEmployee
	org := s.org(r)
	before, _ := s.ChatRead.Rules(r.Context(), org)
	was := chatread.ModeNone
	for _, b := range before {
		if b.Country == normCountry(in.Country) {
			was = b.Mode
		}
	}
	rule, err := s.ChatRead.Put(r.Context(), org, chatread.Rule{Country: in.Country, Mode: in.Mode, LegalBasis: in.LegalBasis, NotifyEmployee: notify}, s.callerID(r))
	if err != nil {
		s.fail(w, err)
		return
	}
	s.auditChatRead(r, "chat_read.rule_changed", rule.Country, map[string]any{"country": rule.Country, "from": was, "mode": rule.Mode,
		"legal_basis": rule.LegalBasis, "notify_employee": rule.NotifyEmployee})
	writeJSON(w, http.StatusOK, rule)
}

func (s *server) deleteChatReadRule(w http.ResponseWriter, r *http.Request) {
	country := r.URL.Query().Get("country")
	if country == "" {
		codeErr(w, http.StatusBadRequest, "invalid", "choose a country")
		return
	}
	if err := s.ChatRead.Delete(r.Context(), s.org(r), country); err != nil {
		s.fail(w, err)
		return
	}
	s.auditChatRead(r, "chat_read.rule_removed", normCountry(country), map[string]any{"country": normCountry(country)})
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) putChatReadCountry(w http.ResponseWriter, r *http.Request) {
	var in struct {
		UserID  string `json:"user_id"`
		Country string `json:"country"`
	}
	if err := s.decode(w, r, &in); err != nil {
		return
	}
	if err := s.ChatRead.SetCountry(r.Context(), s.org(r), in.UserID, in.Country, s.callerID(r)); err != nil {
		s.fail(w, err)
		return
	}
	s.auditChatRead(r, "chat_read.country_set", in.UserID, map[string]any{"user_id": in.UserID, "country": normCountry(in.Country)})
	writeJSON(w, http.StatusOK, map[string]any{"user_id": in.UserID, "country": normCountry(in.Country)})
}

func normCountry(c string) string {
	out := make([]byte, 0, 2)
	for i := 0; i < len(c); i++ {
		ch := c[i]
		if ch >= 'a' && ch <= 'z' {
			ch -= 32
		}
		if ch != ' ' {
			out = append(out, ch)
		}
	}
	return string(out)
}

func (s *server) auditChatRead(r *http.Request, action, id string, d map[string]any) {
	if s.Rec == nil {
		return
	}
	d["at"] = time.Now().UTC().Format(time.RFC3339)
	s.Rec.Audit(application.WithOrg(r.Context(), s.org(r)), domain.AuditLog{Actor: s.actor(r), Action: action, Entity: "chat_read", EntityID: id, Details: d})
}
