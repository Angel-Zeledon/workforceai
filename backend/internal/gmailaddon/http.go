package gmailaddon

import (
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
)

// Routes of the add-on (public; authenticated by the Google identity token), under
// /api/v1/channels/gmail/{org}/addon/:
//
//	POST context           what the panel shows: the departments enabled for Gmail and the inbound addresses
//	POST summarize         {subject, from, body}
//	POST draft-reply       {subject, from, body, instruction}  ->  a draft TEXT (nothing is ever sent)
//	POST extract-request   {subject, from, body, office_id, thread_id}  ->  a request of that department
//	POST attach            {deliverable_id}  ->  the file, base64, for the add-on to attach to a draft
//
// There is deliberately no route that sends e-mail.

func writeJSON(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}

func codeErr(w http.ResponseWriter, status int, code, msg string) {
	writeJSON(w, status, map[string]string{"code": code, "error": msg})
}

// Routes lists the paths the handler serves (the tests assert none of them sends).
var Routes = []string{"context", "summarize", "draft-reply", "extract-request", "attach"}

// Handler serves the add-on calls. orgOf reads {org} from the path.
func (s *Service) Handler(orgOf func(*http.Request) string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost {
			w.Header().Set("Allow", "POST")
			http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
			return
		}
		org := orgOf(r)
		op := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
		known := false
		for _, x := range Routes {
			known = known || x == op
		}
		if !known || org == "" {
			http.NotFound(w, r)
			return
		}
		tok := ""
		if h := r.Header.Get("Authorization"); len(h) > 7 && strings.EqualFold(h[:7], "bearer ") {
			tok = strings.TrimSpace(h[7:])
		}
		id, err := s.Authenticate(r.Context(), org, tok)
		if err != nil {
			switch {
			case errors.Is(err, ErrDisabled):
				http.NotFound(w, r)
			case errors.Is(err, ErrNotMember):
				codeErr(w, http.StatusForbidden, "not_member", "Tu cuenta de Google no corresponde a ninguna persona de esta organización. Pide que te inviten con ese correo.")
			case errors.Is(err, ErrForbidden):
				codeErr(w, http.StatusForbidden, "forbidden", "No pudimos confirmar tu identidad de Google para esta organización. Vuelve a abrir el complemento.")
			default:
				s.log().Warn("gmailaddon: authenticate", "org", org, "err", err)
				codeErr(w, http.StatusServiceUnavailable, "unavailable", "El complemento no está disponible ahora. Inténtalo en un momento.")
			}
			return
		}
		var m Mail
		var att struct {
			DeliverableID string `json:"deliverable_id"`
		}
		if op != "context" {
			raw, err := io.ReadAll(http.MaxBytesReader(w, r.Body, MaxBody))
			if err != nil {
				codeErr(w, http.StatusRequestEntityTooLarge, "too_large", "El correo es demasiado grande para procesarlo aquí.")
				return
			}
			if op == "attach" {
				err = json.Unmarshal(raw, &att)
			} else {
				err = json.Unmarshal(raw, &m)
			}
			if err != nil {
				codeErr(w, http.StatusBadRequest, "invalid", "La solicitud del complemento no es válida.")
				return
			}
		}
		var res Result
		switch op {
		case "context":
			addrs, aerr := s.Addresses(r.Context(), id)
			if aerr != nil {
				s.log().Warn("gmailaddon: addresses", "org", org, "err", aerr)
			}
			writeJSON(w, http.StatusOK, map[string]any{"locale": id.Record.Locale, "office_ids": id.Record.OfficeIDs, "inbound": addrs, "name": id.Member.Name, "sends": false})
			return
		case "summarize":
			res, err = s.Summarize(r.Context(), id, m)
		case "draft-reply":
			res, err = s.DraftReply(r.Context(), id, m)
		case "extract-request":
			res, err = s.ExtractRequest(r.Context(), id, m)
		case "attach":
			f, aerr := s.Attach(r.Context(), id, att.DeliverableID)
			if aerr != nil {
				s.fail(w, aerr)
				return
			}
			writeJSON(w, http.StatusOK, map[string]any{"name": f.Name, "mime": f.Mime, "content_base64": base64.StdEncoding.EncodeToString(f.Data), "sends": false})
			return
		}
		if err != nil {
			s.fail(w, err)
			return
		}
		res.Sends = false
		writeJSON(w, http.StatusOK, res)
	})
}

func (s *Service) fail(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, ErrNoOffice):
		codeErr(w, http.StatusConflict, "no_office", "Ningún departamento tiene activado el asistente en Gmail. Pide a quien administra la plataforma que lo active.")
	case errors.Is(err, ErrBadRequest):
		codeErr(w, http.StatusBadRequest, "invalid", "Falta el contenido del correo o la solicitud no es válida.")
	case errors.Is(err, ErrForbidden):
		codeErr(w, http.StatusForbidden, "forbidden", "Ese departamento no tiene activado el asistente en Gmail.")
	case errors.Is(err, ErrDisabled):
		codeErr(w, http.StatusNotFound, "not_found", "No encontrado.")
	default:
		if NotFound(err) {
			codeErr(w, http.StatusNotFound, "not_found", "No encontré ese archivo, o no tienes acceso a él.")
			return
		}
		s.log().Warn("gmailaddon: call failed", "err", err)
		codeErr(w, http.StatusBadGateway, "failed", "No pude completar eso ahora. Inténtalo de nuevo o usa la app.")
	}
}

// ErrFileNotFound is what a Deliverables implementation returns for a missing or out-of-reach file.
var ErrFileNotFound = errors.New("gmailaddon: deliverable not found")

// NotFound reports whether err means the file is missing or not visible to the person.
func NotFound(err error) bool { return errors.Is(err, ErrFileNotFound) }

// API is the settings API (host-authenticated, org:manage in the router).
type API struct {
	Svc   *Service
	Org   func(*http.Request) string
	Actor func(*http.Request) string
	Fail  func(http.ResponseWriter, error)
	Write func(http.ResponseWriter, int, any)
}

func (a API) Get(w http.ResponseWriter, r *http.Request) {
	v, err := a.Svc.Settings(r.Context(), a.Org(r))
	if err != nil {
		a.Fail(w, err)
		return
	}
	a.Write(w, http.StatusOK, v)
}

func (a API) Put(w http.ResponseWriter, r *http.Request) {
	var in Input
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10)).Decode(&in); err != nil {
		a.Write(w, http.StatusBadRequest, map[string]string{"code": "invalid", "error": "invalid body"})
		return
	}
	v, err := a.Svc.Save(r.Context(), a.Org(r), a.Actor(r), in)
	if err != nil {
		a.Fail(w, err)
		return
	}
	a.Write(w, http.StatusOK, v)
}

func (a API) Delete(w http.ResponseWriter, r *http.Request) {
	if err := a.Svc.Disconnect(r.Context(), a.Org(r), a.Actor(r)); err != nil {
		a.Fail(w, err)
		return
	}
	a.Write(w, http.StatusOK, map[string]bool{"disconnected": true})
}
