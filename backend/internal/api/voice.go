package api

import (
	"context"
	"errors"
	"io"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/go-chi/chi/v5"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/uiassist"
	"aiworkforce/backend/internal/voice"
)

// VoiceDeps is what dictation needs from the platform.
type VoiceDeps struct {
	// Transcriber is the platform's transcription (nil = none configured: the mic then only works on the device).
	Transcriber voice.Transcriber
	// Policy reads the data rules of a department (zero retention, regions) and whether the company is paused.
	Policy func(ctx context.Context, org, office string) (p voice.Policy, paused bool)
	// Member says whether the person works in the department ("general" is everybody's).
	Member func(ctx context.Context, org, user, office string) bool
	// Settings is what the company decided about voice (nil = the defaults, not stored).
	Settings voice.SettingsStore
	// Speaker reads answers aloud through the platform (nil = only the browser's own voice).
	Speaker voice.Speaker
	// Assist gives the interface assistant the company's model for a department (nil = rules only).
	Assist func(ctx context.Context, org, office string) uiassist.Model
}

// Dictation in the composer (internal/voice).
//
//	GET  /voice/policy?office=ID           what the microphone may use for this department: {device, server, reason}
//	POST /voice/transcribe?office=ID&lang= the audio as the body (audio/*): {text}. The policy is checked again here. The audio is
//	                                       never stored or logged: it lives in memory for this request only.
func (s *server) mountVoice(r chi.Router) {
	if s.Voice == nil {
		return
	}
	s.mountVoiceMode(r)
	r.Get("/voice/policy", s.voicePolicy)
	r.With(s.can(auth.PermRequestsCreate)).Post("/voice/transcribe", s.voiceTranscribe)
}

func (s *server) voiceDecision(r *http.Request, office string) (voice.Decision, bool) {
	if office == "" {
		office = "general"
	}
	if s.Voice.Member != nil && !s.Voice.Member(r.Context(), s.org(r), s.uid(r), office) {
		return voice.Decision{}, false
	}
	prov := ""
	if s.Voice.Transcriber != nil {
		prov = s.Voice.Transcriber.Provider()
	}
	var pol voice.Policy
	paused := false
	if s.Voice.Policy != nil {
		pol, paused = s.Voice.Policy(r.Context(), s.org(r), office)
	}
	d := voice.Decide(prov, pol, paused)
	if d.Server { // the runtime knows the company's provider policy (own keys, allowed providers, region, zero retention)
		if ck, ok := s.Voice.Transcriber.(voice.Checker); ok {
			if reason := ck.Check(r.Context(), s.org(r), office); reason != "" {
				d.Server, d.Reason = false, reason
			}
		}
	}
	return d, true
}

func (s *server) voicePolicy(w http.ResponseWriter, r *http.Request) {
	d, ok := s.voiceDecision(r, strings.TrimSpace(r.URL.Query().Get("office")))
	if !ok {
		s.fail(w, domain.ErrNotFound)
		return
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, d)
}

var voiceMessages = map[string]string{
	voice.ReasonNoProvider:    "La empresa no tiene la transcripción de voz activada. Puedes dictar solo si tu navegador lo hace en tu equipo.",
	voice.ReasonZeroRetention: "Tu departamento exige que ningún proveedor guarde datos, y el proveedor de voz no lo garantiza. Escribe tu mensaje, o dicta si tu navegador lo hace en tu equipo.",
	voice.ReasonRegion:        "Tu empresa limita en qué región se procesan los datos, y el proveedor de voz no cumple esa regla. Escribe tu mensaje, o dicta si tu navegador lo hace en tu equipo.",
	voice.ReasonPolicyUnknown: "No pudimos comprobar las reglas de datos de tu departamento, así que la voz está desactivada por seguridad. Inténtalo de nuevo en unos minutos.",
	voice.ReasonDataPolicy:    "Una regla de protección de datos de tu departamento impide dictar este contenido. Escribe tu mensaje.",
	voice.ReasonKillSwitch:    "La empresa pausó el trabajo de los agentes, así que la voz está desactivada por ahora.",
}

var voiceLimiter = struct {
	sync.Mutex
	hits map[string][]time.Time
}{hits: map[string][]time.Time{}}

// voiceAllowed is a small per-person limit (30 dictations a minute): audio is the costly input.
func voiceAllowed(key string) bool {
	voiceLimiter.Lock()
	defer voiceLimiter.Unlock()
	now := time.Now()
	keep := voiceLimiter.hits[key][:0]
	for _, t := range voiceLimiter.hits[key] {
		if now.Sub(t) < time.Minute {
			keep = append(keep, t)
		}
	}
	if len(keep) >= 30 {
		voiceLimiter.hits[key] = keep
		return false
	}
	voiceLimiter.hits[key] = append(keep, now)
	return true
}

func (s *server) voiceTranscribe(w http.ResponseWriter, r *http.Request) {
	office := strings.TrimSpace(r.URL.Query().Get("office"))
	d, ok := s.voiceDecision(r, office)
	if !ok {
		s.fail(w, domain.ErrNotFound)
		return
	}
	if !s.voiceSettings(r).Enabled { // the company turned voice off
		writeJSON(w, http.StatusForbidden, map[string]string{"error": voiceModeMessages["off"], "code": "voice_off", "message": voiceModeMessages["off"]})
		return
	}
	if !d.Server {
		msg := voiceMessages[d.Reason]
		writeJSON(w, http.StatusForbidden, map[string]string{"error": msg, "code": "voice_" + d.Reason, "message": msg})
		return
	}
	if !voiceAllowed(s.org(r) + "|" + s.uid(r)) {
		writeJSON(w, http.StatusTooManyRequests, map[string]string{"error": "rate", "code": "rate_limited", "message": "Has dictado muchas veces seguidas. Espera un momento e inténtalo de nuevo."})
		return
	}
	body := http.MaxBytesReader(w, r.Body, voice.MaxAudioBytes+1)
	audio, err := io.ReadAll(body)
	if err != nil || len(audio) > voice.MaxAudioBytes {
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "too_big", "code": "audio_too_big", "message": "El audio es demasiado largo. Dicta mensajes más cortos."})
		return
	}
	lang := strings.TrimSpace(r.URL.Query().Get("lang"))
	if len(lang) > 10 {
		lang = ""
	}
	text, err := s.Voice.Transcriber.Transcribe(r.Context(), s.org(r), office, audio, r.Header.Get("Content-Type"), lang)
	audio = nil // never kept
	var blocked *voice.Blocked
	switch {
	case errors.As(err, &blocked):
		msg := voiceMessages[blocked.Reason]
		writeJSON(w, http.StatusForbidden, map[string]string{"error": msg, "code": "voice_" + blocked.Reason, "message": msg})
		return
	case errors.Is(err, voice.ErrBudget):
		writeJSON(w, http.StatusPaymentRequired, map[string]string{"error": "budget", "code": "voice_budget", "message": "El presupuesto de tu departamento se agotó, así que la voz está en pausa. Escribe tu mensaje o pide a tu responsable que lo amplíe."})
		return
	case errors.Is(err, voice.ErrTooBig):
		writeJSON(w, http.StatusRequestEntityTooLarge, map[string]string{"error": "too_big", "code": "audio_too_big", "message": "El audio es demasiado largo. Dicta mensajes más cortos."})
		return
	case err != nil:
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": "voice", "code": "voice_unavailable", "message": "No pudimos entender el audio. Inténtalo de nuevo o escribe tu mensaje."})
		return
	}
	if s.Rec != nil { // what is recorded: that it happened and where, never the audio or the text
		s.Rec.Audit(r.Context(), domain.AuditLog{Actor: s.actor(r), Action: "voice.transcribed", Entity: "voice", EntityID: s.uid(r),
			Details: map[string]any{"office_id": office, "provider": s.Voice.Transcriber.Provider(), "chars": len([]rune(text))}})
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, http.StatusOK, map[string]string{"text": text})
}
