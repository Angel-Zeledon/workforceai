package api

import (
	"encoding/json"
	"errors"
	"net/http"
	"regexp"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/uiassist"
	"aiworkforce/backend/internal/voice"
)

// Voice mode and the interface assistant (internal/voice, internal/uiassist).
//
//	GET  /voice/mode?office=ID     what this person may use: {enabled, ui_control, can_change, dictation, speak, settings}
//	PUT  /voice/settings           {enabled, ui_control, server_speech}: platform administration (TI) or compliance only
//	POST /voice/speak?office=ID    {text, lang, voice} -> audio (the platform voice), only where the department's rules allow
//	POST /assist/plan              {utterance, via, route, targets, forms, ...} -> a validated plan for the screen to run
//
// Nothing here stores audio or what was said: the utterance is the request text of this call; the audit keeps that it
// happened, how (voice or text), where the plan came from and the kinds of steps, never the words.
func (s *server) mountVoiceMode(r chi.Router) {
	r.Get("/voice/mode", s.voiceMode)
	r.With(s.requireFunction(auth.FuncPlatform, auth.FuncCompliance)).Put("/voice/settings", s.putVoiceSettings)
	r.With(s.can(auth.PermRequestsCreate)).Post("/voice/speak", s.voiceSpeak)
	r.With(s.can(auth.PermRequestsCreate)).Post("/assist/plan", s.assistPlan)
	r.With(s.can(auth.PermRequestsCreate)).Post("/assist/event", s.assistEvent)
}

func (s *server) voiceSettings(r *http.Request) voice.Settings {
	if s.Voice.Settings == nil {
		return voice.DefaultSettings()
	}
	v, ok, err := s.Voice.Settings.Get(r.Context(), s.org(r))
	if err != nil {
		return voice.Settings{} // fail closed: the rules cannot be read, so voice is off
	}
	if !ok {
		return voice.DefaultSettings()
	}
	return v
}

func (s *server) canChangeVoice(r *http.Request) bool {
	if !s.AuthEnabled {
		return true
	}
	p, ok := auth.PrincipalFrom(r.Context())
	return ok && (p.HasFunction(auth.FuncPlatform) || p.HasFunction(auth.FuncCompliance))
}

type speakDecision struct {
	Device bool   `json:"device"`
	Server bool   `json:"server"`
	Reason string `json:"reason,omitempty"`
}

// speakDecisionFor: the browser's voice is always possible (nothing leaves the device); the platform voice only when the
// company turned it on, the company is not paused and the department's provider policy allows it.
func (s *server) speakDecisionFor(r *http.Request, set voice.Settings, office string) speakDecision {
	d := speakDecision{Device: true}
	switch {
	case !set.ServerSpeech || s.Voice.Speaker == nil:
		d.Reason = voice.ReasonNoProvider
	default:
		paused := false
		if s.Voice.Policy != nil {
			_, paused = s.Voice.Policy(r.Context(), s.org(r), office)
		}
		if paused {
			d.Reason = voice.ReasonKillSwitch
		} else if reason := s.Voice.Speaker.Check(r.Context(), s.org(r), office); reason != "" {
			d.Reason = reason
		} else {
			d.Server = true
		}
	}
	return d
}

func (s *server) voiceMode(w http.ResponseWriter, r *http.Request) {
	office := strings.TrimSpace(r.URL.Query().Get("office"))
	if office == "" {
		office = "general"
	}
	set := s.voiceSettings(r)
	dict, ok := s.voiceDecision(r, office)
	if !ok {
		s.fail(w, domain.ErrNotFound)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, map[string]any{
		"enabled": set.Enabled, "ui_control": set.Enabled && set.UIControl, "can_change": s.canChangeVoice(r),
		"dictation": dict, "speak": s.speakDecisionFor(r, set, office), "settings": set,
	})
}

func (s *server) putVoiceSettings(w http.ResponseWriter, r *http.Request) {
	var in voice.Settings
	if err := s.decode(w, r, &in); err != nil {
		s.fail(w, err)
		return
	}
	if s.Voice.Settings == nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{"error": "no store", "code": "voice_settings_unavailable", "message": "Esta instalación no guarda los ajustes de voz."})
		return
	}
	old := s.voiceSettings(r)
	in.UpdatedBy, in.UpdatedAt = s.uid(r), time.Now().UTC()
	if err := s.Voice.Settings.Put(r.Context(), s.org(r), in); err != nil {
		s.fail(w, err)
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "voice.settings_changed", Entity: "voice", EntityID: s.org(r),
			Details: map[string]any{"from": map[string]bool{"enabled": old.Enabled, "ui_control": old.UIControl, "server_speech": old.ServerSpeech},
				"to": map[string]bool{"enabled": in.Enabled, "ui_control": in.UIControl, "server_speech": in.ServerSpeech}}})
	}
	writeJSON(w, http.StatusOK, in)
}

type speakBody struct {
	Text  string `json:"text"`
	Lang  string `json:"lang"`
	Voice string `json:"voice"`
}

func (s *server) voiceSpeak(w http.ResponseWriter, r *http.Request) {
	office := strings.TrimSpace(r.URL.Query().Get("office"))
	if office == "" {
		office = "general"
	}
	if s.Voice.Member != nil && !s.Voice.Member(r.Context(), s.org(r), s.uid(r), office) {
		s.fail(w, domain.ErrNotFound)
		return
	}
	set := s.voiceSettings(r)
	if !set.Enabled {
		writeJSON(w, http.StatusForbidden, map[string]string{"error": "off", "code": "voice_off", "message": voiceModeMessages["off"]})
		return
	}
	d := s.speakDecisionFor(r, set, office)
	if !d.Server {
		msg := voiceMessages[d.Reason]
		if d.Reason == voice.ReasonNoProvider || msg == "" {
			msg = voiceModeMessages["speakOff"]
		}
		writeJSON(w, http.StatusForbidden, map[string]string{"error": msg, "code": "voice_" + d.Reason, "message": msg})
		return
	}
	if !voiceAllowed("speak|" + s.org(r) + "|" + s.uid(r)) {
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate", "code": "rate_limited", "message": "Has pedido muchas lecturas seguidas. Espera un momento."})
		return
	}
	var in speakBody
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 64<<10)).Decode(&in); err != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	text := voice.CleanText(in.Text)
	if utf8.RuneCountInString(text) > voice.MaxSpeakRunes {
		text = string([]rune(text)[:voice.MaxSpeakRunes])
	}
	if text == "" {
		s.fail(w, domain.ErrInvalid)
		return
	}
	lang := strings.TrimSpace(in.Lang)
	if len(lang) > 10 {
		lang = ""
	}
	audio, mime, err := s.Voice.Speaker.Speak(r.Context(), s.org(r), office, text, lang, strings.TrimSpace(in.Voice))
	text = ""
	var blocked *voice.Blocked
	switch {
	case errors.As(err, &blocked):
		msg := voiceMessages[blocked.Reason]
		writeJSON(w, http.StatusForbidden, map[string]string{"error": msg, "code": "voice_" + blocked.Reason, "message": msg})
		return
	case errors.Is(err, voice.ErrBudget):
		writeJSON(w, http.StatusPaymentRequired, map[string]string{"error": "budget", "code": "voice_budget", "message": voiceMessages_budget})
		return
	case err != nil:
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "voice", "code": "voice_unavailable", "message": voiceModeMessages["speakFail"]})
		return
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "voice.spoken", Entity: "voice", EntityID: s.uid(r),
			Details: map[string]any{"office_id": office, "via": "voice", "bytes": len(audio)}})
	}
	w.Header().Set("Cache-Control", "no-store")
	w.Header().Set("Content-Type", mime)
	_, _ = w.Write(audio)
}

var voiceMessages_budget = "El presupuesto de tu departamento se agotó, así que la voz del sistema está en pausa. Tu navegador puede leer las respuestas en tu equipo."

var voiceModeMessages = map[string]string{
	"off":       "La empresa desactivó la voz. Escribe tu mensaje.",
	"speakOff":  "La empresa no activó la voz del sistema: las respuestas se leen con la voz de tu navegador.",
	"speakFail": "No pudimos leer la respuesta en voz alta. Léela en pantalla.",
	"uiOff":     "La empresa desactivó el control de la pantalla por voz.",
	"rate":      "Has dado muchas órdenes seguidas. Espera un momento e inténtalo de nuevo.",
}

// ---- interface assistant ----

type assistBody struct {
	uiassist.Request
	Office string `json:"office,omitempty"`
}

// assistWho is the person behind the request, as the planner sees them: what they may open comes from their permissions,
// their functions of direction and the departments they belong to or lead.
type assistWho struct {
	open   bool // no authentication (the open demo): nothing is filtered
	p      auth.Principal
	model  *offices.Model
	viewer offices.Viewer
	leader bool
}

func (s *server) assistPerson(r *http.Request) (assistWho, error) {
	if !s.AuthEnabled {
		return assistWho{open: true}, nil
	}
	p, ok := auth.PrincipalFrom(r.Context())
	if !ok {
		return assistWho{}, domain.ErrForbidden
	}
	m, v, err := s.agentModel(r)
	if err != nil {
		return assistWho{}, err
	}
	w := assistWho{p: p, model: m, viewer: v}
	if p.SeesAllDepartments() {
		w.leader = true
	} else if m != nil {
		for _, o := range m.OfficesOf(p.UserID) {
			if o != offices.GeneralID && m.IsLead(p.UserID, o) {
				w.leader = true
				break
			}
		}
	}
	return w, nil
}

func (w assistWho) Allows(a uiassist.Access) bool {
	if w.open {
		return true
	}
	if a.Perm != "" && !w.p.Can(auth.Permission(a.Perm)) {
		return false
	}
	if a.AnyFunc && !w.p.HasAnyFunction(auth.AllFunctions...) {
		return false
	}
	if len(a.Funcs) > 0 {
		var fs []auth.Function
		for _, f := range a.Funcs {
			fs = append(fs, auth.Function(f))
		}
		if !w.p.HasAnyFunction(fs...) {
			return false
		}
	}
	if a.Leader && !w.leader {
		return false
	}
	return true
}

func (w assistWho) InOffice(office string) bool {
	if w.open || w.model == nil {
		return true
	}
	if office == "" {
		return false
	}
	return w.viewer.Admin || w.model.IsMember(w.p.UserID, office) || w.model.IsLead(w.p.UserID, office)
}

func stepKinds(p uiassist.Plan) []string {
	out := make([]string, 0, len(p.Steps))
	for _, st := range p.Steps {
		out = append(out, st.Kind)
	}
	return out
}

var assistLimiterKey = "assist|"

func (s *server) assistPlan(w http.ResponseWriter, r *http.Request) {
	var in assistBody
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 256<<10)).Decode(&in); err != nil {
		s.fail(w, domain.ErrInvalid)
		return
	}
	set := s.voiceSettings(r)
	if !set.Enabled || !set.UIControl {
		writeJSON(w, http.StatusForbidden, map[string]string{"error": "off", "code": "voice_off", "message": voiceModeMessages["uiOff"]})
		return
	}
	if !voiceAllowed(assistLimiterKey + s.org(r) + "|" + s.uid(r)) {
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate", "code": "rate_limited", "message": voiceModeMessages["rate"]})
		return
	}
	who, err := s.assistPerson(r)
	if err != nil {
		s.fail(w, err)
		return
	}
	office := strings.TrimSpace(in.Office)
	if office == "" {
		office = "general"
	}
	if s.Voice.Member != nil && !s.Voice.Member(r.Context(), s.org(r), s.uid(r), office) {
		office = "general"
	}
	paused := false
	if s.Voice.Policy != nil {
		_, paused = s.Voice.Policy(r.Context(), s.org(r), office)
	}
	opt := uiassist.Options{ReadOnly: paused}
	if !paused && s.Voice.Assist != nil { // the kill switch also stops the model: nothing is spent while the company is paused
		opt.Model = s.Voice.Assist(r.Context(), s.org(r), office)
	}
	via := in.Via
	if via != "voice" {
		via = "text"
	}
	plan, err := uiassist.Make(r.Context(), in.Request, who, opt)
	if err != nil {
		msg := uiassist.Explain(err, in.Locale)
		writeJSON(w, http.StatusUnprocessableEntity, map[string]string{"error": msg, "code": "assist_invalid", "message": msg})
		return
	}
	if s.Rec != nil { // that it happened, how and what kinds of steps: never the words
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "ui.assist.plan", Entity: "voice", EntityID: s.uid(r),
			Details: map[string]any{"via": via, "source": plan.Source, "intent": plan.Intent, "steps": stepKinds(plan), "chars": utf8.RuneCountInString(in.Utterance),
				"refused": plan.Notice != "", "read_only": paused}})
	}
	if plan.Steps == nil {
		plan.Steps = []uiassist.Step{}
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, plan)
}

// assistEvents are the only things the screen may report: they happen on the browser (a plan ran, the person confirmed or
// undid it, a question was asked by voice) and the audit should know them. Ids only: never words.
var assistEvents = map[string]bool{"ran": true, "confirmed": true, "declined": true, "undone": true, "ask": true, "speak_device": true}

var evIDRe = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$`)

func (s *server) assistEvent(w http.ResponseWriter, r *http.Request) {
	var in struct {
		Kind   string   `json:"kind"`
		Via    string   `json:"via"`
		Form   string   `json:"form"`
		Action string   `json:"action"`
		Steps  []string `json:"steps"`
	}
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 8<<10)).Decode(&in); err != nil || !assistEvents[in.Kind] {
		s.fail(w, domain.ErrInvalid)
		return
	}
	if !voiceAllowed("assistev|" + s.org(r) + "|" + s.uid(r)) {
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate", "code": "rate_limited", "message": voiceModeMessages["rate"]})
		return
	}
	via := "text"
	if in.Via == "voice" {
		via = "voice"
	}
	d := map[string]any{"via": via}
	if evIDRe.MatchString(in.Form) {
		d["form"] = in.Form
	}
	if evIDRe.MatchString(in.Action) {
		d["action"] = in.Action
	}
	var kinds []string
	for _, k := range in.Steps {
		if evIDRe.MatchString(k) && len(kinds) < uiassist.MaxSteps {
			kinds = append(kinds, k)
		}
	}
	if len(kinds) > 0 {
		d["steps"] = kinds
	}
	if s.Rec != nil {
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "ui.assist." + in.Kind, Entity: "voice", EntityID: s.uid(r), Details: d})
	}
	w.WriteHeader(http.StatusNoContent)
}
