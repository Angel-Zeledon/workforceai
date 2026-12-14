package api

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

// Chat history (docs/architecture/chat-history.md). GET /conversations is the
// enriched list (title, preview, unread, linked ids, search, paging); /chats/*
// serves the two views that go hand in hand: General (the whole office stream)
// and one thread per agent. Both read the same stored messages.

func (s *server) mountChatHistory(r chi.Router) {
	if s.Chats == nil {
		return
	}
	read, write := s.can(auth.PermConversationsRead), s.can(auth.PermConversationsPost)
	// D3: a conversation of a private office's work answers like a missing one (workConversation)
	r.With(write, s.workConversation).Patch("/conversations/{id}", s.patchConversation)
	r.With(s.can(auth.PermConversationsDelete), s.workConversation).Delete("/conversations/{id}", s.deleteConversation)
	r.With(write, s.readOwnConversation).Post("/conversations/{id}/read", s.readConversation)
	r.With(read).Get("/chats/threads", s.listChatThreads)
	r.With(read).Get("/chats/threads/{key}/messages", s.listThreadMessages)
	r.With(write).Post("/chats/threads/{key}/read", s.readChatThread)
}

func intParam(w http.ResponseWriter, r *http.Request, name string) (int, bool) {
	v := r.URL.Query().Get(name)
	if v == "" {
		return 0, true
	}
	n, err := strconv.Atoi(v)
	if err != nil || n < 0 {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": name + " must be a non-negative integer"})
		return 0, false
	}
	return n, true
}

// listConversationsHistory is GET /conversations?agent_id=&q=&kind=&archived=&limit=&offset=.
// The body stays a plain array; X-Has-More / X-Next-Offset page it.
func (s *server) listConversationsHistory(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	limit, ok := intParam(w, r, "limit")
	if !ok {
		return
	}
	offset, ok := intParam(w, r, "offset")
	if !ok {
		return
	}
	r = s.work(r).context() // D3: the conversations of a private office's agents are its members'
	rows, more, next, err := s.Chats.Conversations(r.Context(), application.ChatConvQuery{
		AgentID: q.Get("agent_id"), Q: q.Get("q"), Kind: q.Get("kind"), Archived: q.Get("archived"), Limit: limit, Offset: offset})
	if err != nil {
		s.fail(w, err)
		return
	}
	w.Header().Set("Access-Control-Expose-Headers", "X-Has-More, X-Next-Offset")
	w.Header().Set("X-Has-More", strconv.FormatBool(more))
	if more {
		w.Header().Set("X-Next-Offset", strconv.Itoa(next)) // D3: past the rows left out too
	}
	writeJSON(w, http.StatusOK, list(rows))
}

func (s *server) patchConversation(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Title    *string `json:"title"`
		Archived *bool   `json:"archived"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	r = s.work(r).context() // D3: the row answered has its preview sealed like the list's
	c, err := s.Chats.Update(r.Context(), chi.URLParam(r, "id"), application.ChatConvPatch{Title: body.Title, Archived: body.Archived})
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, c)
}

func (s *server) deleteConversation(w http.ResponseWriter, r *http.Request) {
	if err := s.Chats.Delete(r.Context(), chi.URLParam(r, "id")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) readConversation(w http.ResponseWriter, r *http.Request) {
	if err := s.Chats.MarkRead(r.Context(), chi.URLParam(r, "id")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *server) listChatThreads(w http.ResponseWriter, r *http.Request) {
	r = s.work(r).context() // D3
	v, err := s.Chats.Threads(r.Context())
	if err != nil {
		s.fail(w, err)
		return
	}
	writeJSON(w, http.StatusOK, list(v))
}

// listThreadMessages is GET /chats/threads/{key}/messages?limit=&before= with key
// "general" or an agent id. Oldest first; X-Has-More / X-Next-Before as in /conversations/{id}/messages.
func (s *server) listThreadMessages(w http.ResponseWriter, r *http.Request) {
	limit, ok := intParam(w, r, "limit")
	if !ok {
		return
	}
	r = s.work(r).context()                                                            // D3
	office, err := s.enterOffice(r, strings.TrimSpace(r.URL.Query().Get("office_id"))) // ?office_id=: that office's thread only
	if err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithRequestOffice(r.Context(), office)
	if office != "" { // ?office_id=: the store pages that office's messages only
		ctx = application.WithMessageOffices(ctx, application.MessageOfficesFrom(ctx).WithOfficeAsked(office))
	}
	r = r.WithContext(ctx)
	msgs, more, next, err := s.Chats.Thread(r.Context(), application.ChatThreadQuery{
		Thread: strings.TrimSpace(chi.URLParam(r, "key")), BeforeID: r.URL.Query().Get("before"), Limit: limit})
	if err != nil {
		s.fail(w, err)
		return
	}
	w.Header().Set("Access-Control-Expose-Headers", "X-Has-More, X-Next-Before")
	w.Header().Set("X-Has-More", strconv.FormatBool(more))
	if more && next != "" {
		w.Header().Set("X-Next-Before", next) // D3: the oldest message read, also when it was left out
	}
	writeJSON(w, http.StatusOK, list(msgs))
}

func (s *server) readChatThread(w http.ResponseWriter, r *http.Request) {
	r = s.work(r).context() // D3
	if err := s.Chats.MarkThreadRead(r.Context(), chi.URLParam(r, "key")); err != nil {
		s.fail(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
