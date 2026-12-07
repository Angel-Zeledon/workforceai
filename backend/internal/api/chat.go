package api

import (
	"cmp"
	"context"
	"net/http"
	"path"
	"slices"
	"strconv"
	"strings"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/drive"
)

// maxChatAttachments is application's limit of files per chat message (more is a 400 there).
const maxChatAttachments = 10

// postChat is POST /api/v1/messages {conversation, text}: the user talks to the
// office ("office") or to one agent ("agent:<id>"). The message is stored and
// the turn (routing, replies, maybe a request) runs asynchronously; everything
// that follows arrives as WebSocket events (docs/architecture/chat-routing.md).
func (s *server) postChat(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Conversation string `json:"conversation"`
		Text         string `json:"text"`
		// ClientMessageID is an alternative to the Idempotency-Key header.
		ClientMessageID string `json:"client_message_id"`
		// Attachments are drive paths the user uploaded for this message (max 10; more is a 400); the agents read them with fs.read.
		Attachments []string `json:"attachments"`
		// CustomerID (B12, optional) scopes any request this message creates to one customer, like POST /requests:
		// the scope is stored before the request exists and its tasks only see that customer's memories and files.
		CustomerID string `json:"customer_id"`
		// Folder (D2, optional) is a department folder (/Offices/<office>/...) the agent works in: it reads from it
		// and saves there what it produces. Only for a conversation with one agent (agent:<id>) and a folder inside
		// /Offices/<office> (else 400 folder_invalid); a folder that is missing or that the person may not read is the
		// same 404 not_found.
		Folder string `json:"folder"`
		// GoalID (F1, optional) is the company goal any request this message creates contributes to, like
		// POST /requests (a goal that is not linkable answers 400 at once).
		GoalID string `json:"goal_id"`
		// Helpers (optional, office conversation only) asks for temporary helpers without a position: the assistant
		// coordinates and the request is offered split into parts (HELPERS_ENABLED; 404 while it is off).
		Helpers bool `json:"helpers"`
		// OfficeID (optional) is the office the message is written in: the person must be able to enter it (else 404),
		// only the agents that work for it answer, and the message, its request and its tasks keep it.
		OfficeID string `json:"office_id"`
	}
	if err := s.decode(w, r, &body); err != nil {
		s.fail(w, err)
		return
	}
	if !s.quotaGate(w, r) { // the person's monthly quota is used: nothing new starts
		return
	}
	if body.Conversation == "" {
		body.Conversation = domain.ChatOffice
	}
	if err := s.checkAgentUse(r, body.Conversation); err != nil { // E2: an agent the person may not use
		s.fail(w, err)
		return
	}
	if domain.PublicChatConv(body.Conversation) == domain.ChatOffice {
		if err := s.checkMentions(r, body.Text); err != nil { // D3: nor called by @name in the office chat
			s.fail(w, err)
			return
		}
		r = s.work(r).context() // and the office chat routes only to the agents the person may use
	}
	// A retry or double click with the same Idempotency-Key (or client_message_id) gets the first turn back.
	key := r.Header.Get("Idempotency-Key")
	if key == "" {
		key = body.ClientMessageID
	}
	office, err := s.enterOffice(r, strings.TrimSpace(body.OfficeID))
	if err != nil {
		s.fail(w, err)
		return
	}
	ctx := application.WithRequestOffice(application.WithGoal(application.WithCustomer(r.Context(), body.CustomerID), body.GoalID), office)
	ctx = application.WithActorName(ctx, s.authorName(ctx)) // E0: the author shown on the message and told to the agent
	if body.Helpers {
		if s.Orch == nil || !s.Orch.HelpersEnabled() {
			s.fail(w, notFound("helpers", "disabled"))
			return
		}
		if domain.PublicChatConv(body.Conversation) != domain.ChatOffice {
			s.fail(w, errInvalid("helpers without a position are asked in the office conversation"))
			return
		}
		ctx = application.WithHelpersFree(ctx)
	}
	if len(body.Attachments) > 0 {
		// a path the person may not read (an office folder) is dropped exactly like one that does not resolve; more
		// than the limit is left whole so the count is refused as before, whatever is hidden
		if len(body.Attachments) <= maxChatAttachments {
			body.Attachments = driveVisible(s, r, body.Attachments, func(p string) string { return path.Clean("/" + strings.TrimSpace(p)) })
		}
		ctx = application.WithAttachments(ctx, body.Attachments)
	}
	if strings.TrimSpace(body.Folder) != "" {
		// a work folder belongs to a request to one agent; the office chat (or anything else) has no single worker
		if id, ok := strings.CutPrefix(domain.PublicChatConv(body.Conversation), domain.ChatAgentPrefix); !ok || id == "" {
			s.driveFail(w, &drive.Error{Code: "folder_invalid", Kind: domain.ErrInvalid, Msg: "folder is only accepted in a conversation with one agent (agent:<id>)"})
			return
		}
		folder, err := s.workFolder(r, body.Folder)
		if err != nil {
			s.driveFail(w, err)
			return
		}
		ctx = application.WithWorkFolder(ctx, folder)
	}
	turn, replayed, err := s.Orch.PostChatKeyed(ctx, body.Conversation, body.Text, key)
	if err != nil {
		s.fail(w, err)
		return
	}
	if replayed {
		w.Header().Set("Idempotent-Replayed", "true")
	}
	writeJSON(w, http.StatusAccepted, turn)
}

// workFolder checks the work folder of a chat message and returns it as the drive spells it. ".." is resolved first,
// so the check is made on the final path. A folder the person may not see and a path that names a file answer
// exactly like a missing folder (a private office's folder is never revealed).
func (s *server) workFolder(r *http.Request, raw string) (string, error) {
	p, err := drive.CleanPath(path.Clean("/" + strings.TrimSpace(raw)))
	if err != nil {
		return "", err
	}
	if s.Drive == nil || !s.Drive.InOfficeFolder(r.Context(), p) {
		return "", &drive.Error{Code: "folder_invalid", Kind: domain.ErrInvalid, Msg: "folder must be a department folder"}
	}
	if err := s.driveNeed(r, p, drive.AccessRead); err != nil {
		return "", err
	}
	f, err := s.Drive.FolderByPath(r.Context(), p)
	if err != nil {
		return "", err
	}
	return f.Path, nil
}

// authorName is the display name of the signed-in person ("" without authentication): their account name,
// else the part of their e-mail before the @, else the directory's label.
func (s *server) authorName(ctx context.Context) string {
	p, ok := auth.PrincipalFrom(ctx)
	if !ok {
		return ""
	}
	if s.Auth != nil {
		if v, err := s.Auth.Me(ctx, p); err == nil {
			if n := strings.TrimSpace(v.Name); n != "" {
				return n
			}
			if local, _, ok := strings.Cut(v.Email, "@"); ok && local != "" {
				return local
			}
		}
	}
	return s.personName(ctx, p.OrgID, p.UserID)
}

// listMessages is GET /conversations/{id}/messages. Without query parameters it
// returns every message (oldest first), as before. With ?limit=N (max 200) it
// returns the newest N; ?before=<message id> returns the N messages older than
// that one. The body stays a plain array; the headers X-Has-More and
// X-Next-Before say whether older messages exist and which id to pass next.
func (s *server) listMessages(w http.ResponseWriter, r *http.Request) {
	limit := 0
	if v := r.URL.Query().Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 {
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": "limit must be a positive integer"})
			return
		}
		limit = n
	}
	before := r.URL.Query().Get("before")
	if before != "" && limit == 0 {
		limit = 50
	}
	officeAsked := strings.TrimSpace(r.URL.Query().Get("office_id"))
	if _, err := s.enterOffice(r, officeAsked); err != nil {
		s.fail(w, err)
		return
	}
	keepOffice, err := s.officeMessages(r, officeAsked)
	if err != nil {
		s.fail(w, err)
		return
	}
	id := chi.URLParam(r, "id")
	if ok, err := s.work(r).conversationID(id, true); err != nil || !ok { // D3: a private office's conversation
		s.fail(w, cmp.Or(err, notFound("conversation", id)))
		return
	}
	readCtx := s.work(r).context().Context() // the stores leave out the offices the person cannot see, before paging
	if officeAsked != "" {
		readCtx = application.WithMessageOffices(readCtx, application.MessageOfficesFrom(readCtx).WithOfficeAsked(officeAsked))
	}
	msgs, more, err := s.Queries.ChatMessages(readCtx, id, before, limit)
	if err != nil {
		s.fail(w, err)
		return
	}
	next := "" // the oldest message read: the next page starts after it
	if len(msgs) > 0 {
		next = msgs[0].ID
	}
	if application.IsChatConversation(id) {
		// D3: using a private office's agent opens one's own thread, not the history shared before private threads;
		// in a shared chat (the office, that earlier history) what a private office's agent said or was told is that
		// office's (sealed live too), like in the threads (ChatHistory.Thread), unless it was the person's own turn
		ctx := s.work(r).context().Context()
		agent, direct := strings.CutPrefix(domain.PublicChatConv(id), domain.ChatAgentPrefix)
		visible := func(page []domain.Message) []domain.Message {
			own := application.OwnTurns(ctx, page)
			return slices.DeleteFunc(page, func(m domain.Message) bool {
				if !keepOffice(m) {
					return true
				}
				if direct && !m.SharedLegacy {
					return false // the person's own thread
				}
				return direct && !application.WorkVisible(ctx, agent) || application.NamesHiddenAgent(ctx, m) && !own[m.TurnID]
			})
		}
		msgs = visible(msgs)
		// a page that left messages out is filled from older ones (up to a few reads); the cursor always moves on
		for reads := 1; limit > 0 && more && len(msgs) < limit && next != "" && reads < maxFillReads; reads++ {
			older, m, err := s.Queries.ChatMessages(readCtx, id, next, limit-len(msgs))
			if err != nil {
				s.fail(w, err)
				return
			}
			if more = m; len(older) == 0 {
				more = false
				break
			}
			next = older[0].ID
			msgs = append(visible(older), msgs...)
		}
	}
	if limit > 0 {
		w.Header().Set("Access-Control-Expose-Headers", "X-Has-More, X-Next-Before")
		w.Header().Set("X-Has-More", strconv.FormatBool(more))
		if more && next != "" {
			w.Header().Set("X-Next-Before", next)
		}
	}
	writeJSON(w, http.StatusOK, list(msgs))
}

// maxFillReads bounds the reads of a page that leaves out what the person may not see (D3, like application's).
const maxFillReads = 10
