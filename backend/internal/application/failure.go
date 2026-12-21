package application

import (
	"aiworkforce/backend/internal/byok"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"strings"
	"time"
)

// The failure catalog (docs/superpowers/specs/2026-11-29-errores-entendibles-design.md): every failure that
// reaches a person is described by a stable code, never by the text of an exception. The raw text goes to the
// server log once, next to a reference support can search; what is stored and shown is Phrase(Classify(err)).

// Failure codes (the runtime's codes plus the ones the backend decides itself).
const (
	FailAuth          = "provider_auth"
	FailNoBalance     = "provider_no_balance"
	FailModelNotFound = "provider_model_not_found"
	FailNoAllowed     = "no_allowed_provider"
	FailDeptModel     = "department_model_unavailable" // no model the account's department may use can answer
	// FailZeroRetention: zero retention is mandatory for this data and no allowed provider can promise it.
	FailZeroRetention = "zero_retention_unavailable"
	// FailRegionBlocked: the organization's data may only be processed in some regions and no allowed provider is in one.
	FailRegionBlocked = "region_blocked"
	// FailDataKeyRevoked: the organization revoked the key that protects its data (BYOK): nothing can be read.
	FailDataKeyRevoked = "data_key_revoked"
	FailRateLimited    = "provider_rate_limited"
	FailUnavailable    = "provider_unavailable"
	FailContentBlocked = "provider_content_blocked"
	FailTimeout        = "model_timeout"
	FailBadOutput      = "model_bad_output"
	FailCallBudget     = "call_budget_exceeded"
	FailOrgBudget      = "org_budget"
	FailRuntimeDown    = "runtime_unavailable"
	FailCanceled       = "canceled"
	FailInternal       = "internal"
)

// maxRateLimitWait caps how long a provider's retry_after_s may delay a retry.
const maxRateLimitWait = 2 * time.Minute

// Where the key that failed came from.
const (
	KeyPlatform = "platform" // the server's own key: the failure is ours
	KeyOwn      = "own"      // the organization's own key ("Tu propio LLM")
)

// Failure is the classified, person-safe description of an error.
type Failure struct {
	Code      string
	KeySource string // KeyPlatform, KeyOwn or "" when unknown
	Ref       string // reference to find the raw text in the server log
	Retryable bool   // a retry may help (same rule as the call and task retry loops)
	Stops     bool   // permanent: the task is blocked with one notice per request, nothing is retried
	// RetryAfter is the wait the provider asked for (rate limit).
	RetryAfter time.Duration
}

// PlatformFault reports whether a failure of the key, balance or model is ours (the platform's key), which the
// operator must hear about.
func (f Failure) PlatformFault() bool {
	if f.KeySource != KeyPlatform {
		return false
	}
	return f.Code == FailAuth || f.Code == FailNoBalance || f.Code == FailModelNotFound
}

// Classify maps any error to a Failure. It never inspects the text of a runtime error body, only its code, its
// HTTP status and the sentinels of this package; plain-text matching is limited to Go-side network errors that
// carry no type.
func Classify(err error) Failure {
	if err == nil {
		return Failure{}
	}
	var ph *phrased
	if errors.As(err, &ph) { // already described: keep its code, give it a reference
		f := ph.f
		if f.Ref == "" {
			f.Ref = failureRef(err)
		}
		return f
	}
	f := Failure{Code: FailInternal, Ref: failureRef(err)}
	var re *RuntimeError
	hasRT := errors.As(err, &re)
	if hasRT {
		f.KeySource = re.KeySource
		if re.Ref != "" {
			f.Ref = re.Ref
		}
		if re.RetryAfterS > 0 {
			f.RetryAfter = time.Duration(re.RetryAfterS * float64(time.Second))
		}
	}
	switch {
	case errors.Is(err, errBudget):
		f.Code = FailOrgBudget
	case errors.Is(err, ErrCallBudgetExceeded):
		f.Code = FailCallBudget
	case errors.Is(err, ErrProviderNoBalance):
		f.Code = FailNoBalance
	case errors.Is(err, byok.ErrKeyRevoked) || errors.Is(err, byok.ErrKeyUnavailable):
		f.Code = FailDataKeyRevoked
	case hasRT && runtimeFailCode(re) != "":
		f.Code = runtimeFailCode(re)
	case errors.Is(err, context.DeadlineExceeded):
		f.Code = FailTimeout
	case errors.Is(err, context.Canceled):
		f.Code = FailCanceled
	case !hasRT && isNetworkError(err): // a runtime answer is classified by its code and status, never by its text
		f.Code = FailRuntimeDown
	}
	switch f.Code {
	case FailAuth, FailNoBalance, FailModelNotFound, FailNoAllowed, FailCallBudget, FailOrgBudget,
		FailZeroRetention, FailRegionBlocked, FailDataKeyRevoked, FailDeptModel:
		f.Stops = true
	}
	f.Retryable = !f.Stops && f.Code != FailCanceled && retryableTaskErr(err)
	if f.Code != FailRateLimited {
		f.RetryAfter = 0
	}
	return f
}

// runtimeFailCode is the catalog code of a runtime answer ("" when it is none the catalog knows).
func runtimeFailCode(re *RuntimeError) string {
	switch re.Code {
	case FailAuth, FailNoBalance, FailModelNotFound, FailNoAllowed, FailRateLimited, FailUnavailable,
		FailContentBlocked, FailTimeout, FailBadOutput, FailCallBudget, FailZeroRetention, FailRegionBlocked, FailDeptModel:
		return re.Code
	case "all_providers_failed", "provider_error": // older runtimes
		return FailUnavailable
	}
	if re.Code != "" {
		return "" // a code this backend does not know: generic, with a reference
	}
	// An answer without a machine code (a proxy page, a crash): decide by status only.
	switch {
	case re.Status == 429:
		return FailRateLimited
	case re.Status == 408 || re.Status == 504:
		return FailTimeout
	case re.Status >= 500:
		return FailRuntimeDown
	}
	return ""
}

func isNetworkError(err error) bool {
	var ne net.Error
	if errors.As(err, &ne) || errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) {
		return true
	}
	low := strings.ToLower(err.Error())
	for _, s := range []string{"agent-runtime no disponible", "dial tcp", "connection refused", "connection reset",
		"i/o timeout", "context deadline", "no such host", "unexpected eof", "://", "post \""} {
		if strings.Contains(low, s) {
			return true
		}
	}
	return low == "eof"
}

// failureRef is the reference of an error without one of its own: derived from its text, so the log line, the
// stored phrase and the trace of the same failure agree without sharing state.
func failureRef(err error) string {
	sum := sha256.Sum256([]byte(err.Error()))
	return hex.EncodeToString(sum[:])[:8]
}

// LooksTechnical reports text that is a raw transport/engine error and must never be shown (also old stored
// events from before the catalog).
func LooksTechnical(s string) bool {
	for _, m := range []string{"runtime /v1", "status 5", "status 4", `{"detail"`, "Traceback", "SQLSTATE", "agent-runtime",
		"AuthenticationError", "://", "dial tcp"} {
		if strings.Contains(s, m) {
			return true
		}
	}
	return false
}

// Describe classifies err, writes the raw text to the log once with its reference and returns what a person
// may read (lang "es" or "en"). where names the surface ("failTask", "planner"...).
func Describe(log *slog.Logger, where string, err error, lang string) (Failure, string) {
	f := Classify(err)
	if err == nil {
		return f, ""
	}
	if log != nil {
		args := []any{"where", where, "ref", f.Ref, "code", f.Code, "key_source", f.KeySource, "err", err}
		if f.PlatformFault() {
			log.Error("platform_llm_failed", args...)
		} else {
			log.Warn("failure", args...)
		}
	}
	return f, FailureReason(err, lang)
}

// phrased is an error whose text is already the person-safe phrase (it travels through APIs that take an error,
// like the suggestions hook).
type phrased struct {
	f      Failure
	phrase string
}

func (p *phrased) Error() string { return p.phrase }

// Phrased wraps a Failure and its phrase as an error.
func Phrased(f Failure, phrase string) error { return &phrased{f: f, phrase: phrase} }

// FailureReason is the text a person may read about err: the phrase of an already phrased error, the catalog
// phrase otherwise.
func FailureReason(err error, lang string) string {
	var p *phrased
	if errors.As(err, &p) {
		return p.phrase
	}
	return Phrase(Classify(err), lang)
}

// LangOf reduces a locale ("en", "en-US", "pt-BR", "es", "") to the three languages of the catalog.
func LangOf(locale string) string {
	switch l := strings.ToLower(locale); {
	case strings.HasPrefix(l, "en"):
		return "en"
	case strings.HasPrefix(l, "pt"):
		return "pt"
	}
	return "es"
}

const (
	platformFaultES = "El servicio de IA no está disponible por un problema de nuestra parte; ya estamos avisados. Las tareas pendientes quedan en espera: inténtalo de nuevo más tarde."
	platformFaultEN = "The AI service is unavailable because of a problem on our side; we have already been notified. Pending tasks are on hold: please try again later."
)

// Phrase is what a person reads about f: what happens and what to do. It never contains the raw error.
func Phrase(f Failure, lang string) string {
	if LangOf(lang) == "pt" {
		return phrasePT(f)
	}
	en := LangOf(lang) == "en"
	pick := func(es, enT string) string {
		if en {
			return enT
		}
		return es
	}
	platform := f.KeySource == KeyPlatform
	switch f.Code {
	case FailAuth:
		if platform {
			return pick(platformFaultES, platformFaultEN)
		}
		return pick("La clave de tu proveedor de IA dejó de funcionar (inválida, caducada o revocada): revísala en Ajustes → Modelo de IA; las tareas pendientes quedan en espera.",
			"The key of your AI provider stopped working (invalid, expired or revoked): check it in Settings → AI model; pending tasks are on hold.")
	case FailNoBalance:
		if platform {
			return pick(platformFaultES, platformFaultEN)
		}
		return pick(providerNoBalanceMsg,
			"your AI provider ran out of balance: top up the account or choose another model in Settings → AI model (or type /model); pending tasks are on hold")
	case FailModelNotFound:
		if platform {
			return pick(platformFaultES, platformFaultEN)
		}
		return pick("El modelo de IA elegido no existe o no está permitido para tu clave: elige otro en Ajustes → Modelo de IA; las tareas pendientes quedan en espera.",
			"The chosen AI model does not exist or is not allowed for your key: pick another in Settings → AI model; pending tasks are on hold.")
	case FailNoAllowed:
		return pick("La política de tu organización no permite ningún proveedor de IA configurado: revisa los proveedores permitidos en Ajustes → Modelo de IA; las tareas pendientes quedan en espera.",
			"Your organization's policy allows none of the configured AI providers: review the allowed providers in Settings → AI model; pending tasks are on hold.")
	case FailDeptModel:
		return pick("El modelo de tu departamento no está disponible ahora. Inténtalo en unos minutos o avisa a TI.",
			"Your department's model is not available right now. Try again in a few minutes or tell IT.")
	case FailZeroRetention:
		return pick("Estos datos exigen retención cero y ningún proveedor de IA permitido puede garantizarla: no se envió nada. Pide a cumplimiento que confirme el contrato de retención cero del proveedor en Ajustes → Protección de datos, o que permita un proveedor que lo cumpla.",
			"This data requires zero retention and no allowed AI provider can guarantee it: nothing was sent. Ask compliance to confirm the provider's zero-retention contract in Settings → Data protection, or to allow a provider that meets it.")
	case FailRegionBlocked:
		return pick("Los datos de tu empresa solo pueden procesarse en las regiones que eligió, y ningún proveedor de IA permitido trabaja en ellas: no se envió nada. Pide a quien administra que declare la región del proveedor o permita uno de esas regiones en Ajustes → Protección de datos.",
			"Your company's data may only be processed in the regions it chose, and no allowed AI provider works in them: nothing was sent. Ask your administrator to declare the provider's region or to allow one in those regions in Settings → Data protection.")
	case FailDataKeyRevoked:
		return pick("La empresa revocó la clave que protege sus datos, así que no se pueden leer ni procesar por ahora. Para recuperarlos, quien administra debe restaurar la clave en su sistema de claves y volver a conectarla en Ajustes → Protección de datos.",
			"The company revoked the key that protects its data, so it cannot be read or processed for now. To get it back, your administrator must restore the key in their key system and reconnect it in Settings → Data protection.")
	case FailRateLimited:
		return pick("El proveedor de IA recibió demasiadas peticiones en poco tiempo. Espera un momento y vuelve a intentarlo.",
			"The AI provider received too many requests in a short time. Wait a moment and try again.")
	case FailUnavailable:
		return pick("El proveedor de IA no responde o está sobrecargado. Inténtalo de nuevo en unos minutos.",
			"The AI provider is not responding or is overloaded. Try again in a few minutes.")
	case FailContentBlocked:
		return pick("El proveedor de IA rechazó el contenido de este trabajo. Reformula el pedido y vuelve a intentarlo.",
			"The AI provider rejected the content of this work. Rephrase the request and try again.")
	case FailTimeout:
		return pick("El modelo tardó demasiado en responder. Inténtalo de nuevo; si el trabajo es grande, divídelo en partes.",
			"The model took too long to answer. Try again; if the work is large, split it into parts.")
	case FailBadOutput:
		return pick("El modelo devolvió una respuesta vacía o no válida. Inténtalo de nuevo.",
			"The model returned an empty or invalid answer. Try again.")
	case FailCallBudget:
		return pick("La llamada costaría más de lo que permite el tope de presupuesto (se estimó antes de enviarla y no se envió): sube el tope o simplifica la tarea.",
			"The call would cost more than the budget cap allows (it was estimated before sending and nothing was sent): raise the cap or simplify the task.")
	case FailOrgBudget:
		return pick("Trabajo detenido: se agotó el presupuesto de la organización; las tareas pendientes quedan bloqueadas hasta que se amplíe.",
			"Work stopped: the organization's budget is used up; pending tasks stay blocked until it is raised.")
	case FailRuntimeDown:
		return pick("El servicio de los agentes no responde en este momento. Inténtalo de nuevo en unos minutos.",
			"The agents' service is not responding right now. Try again in a few minutes.")
	case FailCanceled:
		return pick("El trabajo se canceló.", "The work was canceled.")
	}
	if f.Ref == "" {
		return pick("No se pudo completar.", "It could not be completed.")
	}
	return fmt.Sprintf(pick("No se pudo completar. Referencia %s.", "It could not be completed. Reference %s."), f.Ref)
}
