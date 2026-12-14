package m365

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"strconv"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Card actions carry a signature we made for exactly that approval, decision and moment. A press whose data was edited, that
// was made for another organization or approval, or that is too old, is refused before anything is read.
const cardTTL = 7 * 24 * time.Hour

// CardSig signs one action of one approval card: HMAC-SHA256(key, org | approval | verb | expiry).
func CardSig(key []byte, org, approval, verb string, exp int64) string {
	m := hmac.New(sha256.New, key)
	fmt.Fprintf(m, "m365-card\x00%s\x00%s\x00%s\x00%d", org, approval, verb, exp)
	return hex.EncodeToString(m.Sum(nil))
}

// CheckCardSig verifies a press (constant time) and its expiry.
func CheckCardSig(key []byte, org, approval, verb string, exp int64, sig string, now time.Time) bool {
	if len(key) == 0 || sig == "" || (verb != "approve" && verb != "reject") || now.Unix() > exp {
		return false
	}
	want := CardSig(key, org, approval, verb, exp)
	return hmac.Equal([]byte(want), []byte(sig))
}

func card(body []any, actions []any) map[string]any {
	c := map[string]any{"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "version": "1.4", "body": body}
	if len(actions) > 0 {
		c["actions"] = actions
	}
	return c
}

func attach(c map[string]any, fallback string) map[string]any {
	return map[string]any{"type": "message", "text": fallback,
		"attachments": []any{map[string]any{"contentType": "application/vnd.microsoft.card.adaptive", "content": c}}}
}

func text(t string, opts map[string]any) map[string]any {
	m := map[string]any{"type": "TextBlock", "text": t, "wrap": true}
	for k, v := range opts {
		m[k] = v
	}
	return m
}

// Plain is a text message.
func Plain(s string) map[string]any { return map[string]any{"type": "message", "text": s} }

// AnswerView is what the answer card shows.
type AnswerView struct {
	Agent    string
	Text     string
	Sources  []string
	TraceURL string
	OpenURL  string
	Group    bool // answered in a conversation other people read
}

const maxCardText = 6000

// AnswerCard shows which agent answered, the answer, its sources and a link to the trace.
func AnswerCard(loc string, v AnswerView) map[string]any {
	body := []any{text(fmt.Sprintf(tr(loc, "answeredBy"), v.Agent), map[string]any{"size": "Small", "weight": "Bolder", "color": "Accent"})}
	t := v.Text
	if r := []rune(t); len(r) > maxCardText {
		t = string(r[:maxCardText]) + "…\n\n" + tr(loc, "truncated")
	}
	body = append(body, text(t, nil))
	if len(v.Sources) > 0 {
		body = append(body, text(tr(loc, "sources")+": "+strings.Join(v.Sources, " · "), map[string]any{"size": "Small", "isSubtle": true}))
	}
	if v.Group {
		body = append(body, text(tr(loc, "groupNote"), map[string]any{"size": "Small", "isSubtle": true}))
	}
	var actions []any
	if v.TraceURL != "" {
		actions = append(actions, map[string]any{"type": "Action.OpenUrl", "title": tr(loc, "trace"), "url": v.TraceURL})
	}
	if v.OpenURL != "" {
		actions = append(actions, map[string]any{"type": "Action.OpenUrl", "title": tr(loc, "openApp"), "url": v.OpenURL})
	}
	return attach(card(body, actions), fmt.Sprintf(tr(loc, "answeredBy"), v.Agent)+"\n\n"+t)
}

// ApprovalView is what the approval card shows.
type ApprovalView struct {
	Approval domain.Approval
	Agent    string
	OpenURL  string
	// Status: when set, the card is closed (decided) and shows it instead of the buttons.
	Status string
	// NeedsApp: the decision has to be made in the app (high risk): no buttons.
	NeedsApp bool
}

// ApprovalCard is an approval with Aprobar / Rechazar (and a reason). The buttons carry the signed press data.
func ApprovalCard(loc, org string, key []byte, now time.Time, v ApprovalView) map[string]any {
	ap := v.Approval
	body := []any{
		text(tr(loc, "approvalTitle"), map[string]any{"size": "Small", "weight": "Bolder", "color": "Accent"}),
		text(oneLine(ap.Title, 200), map[string]any{"weight": "Bolder", "size": "Medium"}),
	}
	facts := []any{map[string]any{"title": tr(loc, "factAgent"), "value": v.Agent}, map[string]any{"title": tr(loc, "factRisk"), "value": ap.Risk}}
	if ap.RequiredApprovals > 1 {
		facts = append(facts, map[string]any{"title": tr(loc, "factNeeds"), "value": fmt.Sprintf("%d/%d", len(ap.Decisions), ap.RequiredApprovals)})
	}
	body = append(body, map[string]any{"type": "FactSet", "facts": facts})
	if d := oneLine(ap.Details, 700); d != "" {
		body = append(body, text(d, map[string]any{"size": "Small"}))
	}
	var actions []any
	switch {
	case v.Status != "":
		body = append(body, text(v.Status, map[string]any{"weight": "Bolder"}))
	case v.NeedsApp:
		body = append(body, text(tr(loc, "needsApp"), map[string]any{"isSubtle": true}))
	default:
		exp := now.Add(cardTTL).Unix()
		body = append(body, map[string]any{"type": "Input.Text", "id": "reason", "placeholder": tr(loc, "reason"), "maxLength": 300, "isMultiline": false})
		act := func(title, verb, style string) map[string]any {
			return map[string]any{"type": "Action.Submit", "title": title, "style": style,
				"data": map[string]any{"m365": "decide", "v": verb, "a": ap.ID, "e": exp, "s": CardSig(key, org, ap.ID, verb, exp)}}
		}
		actions = append(actions, act(tr(loc, "approve"), "approve", "positive"), act(tr(loc, "reject"), "reject", "destructive"))
	}
	if v.OpenURL != "" {
		actions = append(actions, map[string]any{"type": "Action.OpenUrl", "title": tr(loc, "openApp"), "url": v.OpenURL})
	}
	return attach(card(body, actions), tr(loc, "approvalTitle")+": "+oneLine(ap.Title, 120))
}

func oneLine(s string, n int) string {
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > n {
		return string(r[:n-1]) + "…"
	}
	return s
}

func parseExp(v any) int64 {
	switch e := v.(type) {
	case float64:
		return int64(e)
	case string:
		n, _ := strconv.ParseInt(e, 10, 64)
		return n
	}
	return 0
}

// ---- texts (es / en / pt) ----

var msgs = map[string]map[string]string{
	"es": {
		"answeredBy": "Respondió %s (agente de IA)", "sources": "Fuentes", "trace": "Ver traza", "openApp": "Abrir en la app", "truncated": "La respuesta completa está en la app.",
		"groupNote":     "Respuesta para quien preguntó; la ve quien esté en esta conversación.",
		"help":          "Soy el asistente de tu empresa. Escríbeme lo que necesitas y lo paso al agente adecuado, con tus permisos. Escribe «pendientes» para ver lo que espera tu aprobación.",
		"notConnected":  "Esta cuenta de Microsoft 365 no está conectada a mymlflow Oficinas. Pide a quien administra la plataforma que la conecte en Ajustes.",
		"noAccount":     "No encuentro tu cuenta de mymlflow Oficinas con el correo %s. Entra una vez en la app con ese correo, o pide que te inviten.",
		"notMember":     "Tu cuenta ya no puede usar mymlflow Oficinas. Habla con quien administra la plataforma.",
		"officeOff":     "Microsoft 365 no está habilitado para tu departamento.",
		"privateOnly":   "Por seguridad, escríbeme en un chat privado para eso.",
		"noAgent":       "Ningún agente al que tengas acceso puede atender eso.",
		"failed":        "No pude completar eso ahora. Vuelve a intentarlo en un momento.",
		"working":       "Estoy en ello. Te aviso aquí cuando el agente termine.",
		"limit":         "Se alcanzó un límite de uso. Revisa tu cuota o el presupuesto con tu responsable.",
		"approvalTitle": "Aprobación pendiente", "factAgent": "Agente", "factRisk": "Riesgo", "factNeeds": "Aprobaciones",
		"approve": "Aprobar", "reject": "Rechazar", "reason": "Motivo (opcional)",
		"needsApp":    "Por su riesgo, esta aprobación se decide en la app.",
		"pendingNone": "No tienes nada pendiente de aprobar.", "pendingHead": "Esto espera tu aprobación:",
		"stApproved": "Aprobada por %s", "stRejected": "Rechazada por %s", "stPartial": "Falta otra aprobación (%d de %d)",
		"stClosed": "Esta aprobación ya se resolvió.",
		"rExpired": "Esta tarjeta ya no es válida. Abre la aprobación en la app.", "rForbidden": "No tienes permiso para decidir esto.",
		"rNotFound": "No encuentro esa aprobación.", "rSelf": "No puedes aprobar tu propia solicitud: lo decide otra persona.",
		"rRole": "Tu rol no alcanza para decidir esto.", "rAlready": "Ya diste tu aprobación; falta otra persona.",
		"rKill": "El interruptor general está activo: no se aprueba nada ahora.", "rReadOnly": "La empresa está en modo solo lectura.",
	},
	"en": {
		"answeredBy": "Answered by %s (AI agent)", "sources": "Sources", "trace": "View trace", "openApp": "Open in the app", "truncated": "The full answer is in the app.",
		"groupNote":     "Answer for the person who asked; everyone in this conversation can read it.",
		"help":          "I am your company's assistant. Tell me what you need and I will pass it to the right agent, with your permissions. Type \"pending\" to see what awaits your approval.",
		"notConnected":  "This Microsoft 365 account is not connected to mymlflow Office. Ask the platform administrator to connect it in Settings.",
		"noAccount":     "I cannot find your mymlflow Office account for %s. Sign in to the app once with that address, or ask to be invited.",
		"notMember":     "Your account can no longer use mymlflow Office. Talk to the platform administrator.",
		"officeOff":     "Microsoft 365 is not enabled for your department.",
		"privateOnly":   "For safety, message me in a private chat for that.",
		"noAgent":       "No agent you can use is able to handle that.",
		"failed":        "I could not complete that right now. Try again in a moment.",
		"working":       "On it. I will tell you here when the agent finishes.",
		"limit":         "A usage limit was reached. Check your quota or budget with your manager.",
		"approvalTitle": "Approval pending", "factAgent": "Agent", "factRisk": "Risk", "factNeeds": "Approvals",
		"approve": "Approve", "reject": "Reject", "reason": "Reason (optional)",
		"needsApp":    "Because of its risk, this approval is decided in the app.",
		"pendingNone": "Nothing is waiting for your approval.", "pendingHead": "These await your approval:",
		"stApproved": "Approved by %s", "stRejected": "Rejected by %s", "stPartial": "Another approval is needed (%d of %d)",
		"stClosed": "This approval is already resolved.",
		"rExpired": "This card is no longer valid. Open the approval in the app.", "rForbidden": "You are not allowed to decide this.",
		"rNotFound": "I cannot find that approval.", "rSelf": "You cannot approve your own request: someone else decides it.",
		"rRole": "Your role is not enough to decide this.", "rAlready": "You already approved; another person is needed.",
		"rKill": "The master switch is on: nothing is approved right now.", "rReadOnly": "The company is in read-only mode.",
	},
	"pt": {
		"answeredBy": "Respondeu %s (agente de IA)", "sources": "Fontes", "trace": "Ver rastro", "openApp": "Abrir no app", "truncated": "A resposta completa está no app.",
		"groupNote":     "Resposta para quem perguntou; quem estiver nesta conversa pode lê-la.",
		"help":          "Sou o assistente da sua empresa. Diga o que precisa e eu encaminho ao agente certo, com as suas permissões. Escreva «pendentes» para ver o que aguarda sua aprovação.",
		"notConnected":  "Esta conta do Microsoft 365 não está conectada ao mymlflow Escritórios. Peça a quem administra a plataforma que a conecte em Ajustes.",
		"noAccount":     "Não encontro sua conta do mymlflow Escritórios com o e-mail %s. Entre uma vez no app com esse e-mail, ou peça um convite.",
		"notMember":     "Sua conta não pode mais usar o mymlflow Escritórios. Fale com quem administra a plataforma.",
		"officeOff":     "O Microsoft 365 não está habilitado para o seu departamento.",
		"privateOnly":   "Por segurança, fale comigo em um chat privado para isso.",
		"noAgent":       "Nenhum agente ao qual você tem acesso pode atender isso.",
		"failed":        "Não consegui concluir isso agora. Tente de novo em instantes.",
		"working":       "Estou nisso. Aviso aqui quando o agente terminar.",
		"limit":         "Um limite de uso foi atingido. Veja sua cota ou o orçamento com seu responsável.",
		"approvalTitle": "Aprovação pendente", "factAgent": "Agente", "factRisk": "Risco", "factNeeds": "Aprovações",
		"approve": "Aprovar", "reject": "Rejeitar", "reason": "Motivo (opcional)",
		"needsApp":    "Pelo risco, esta aprovação é decidida no app.",
		"pendingNone": "Nada aguarda sua aprovação.", "pendingHead": "Isto aguarda sua aprovação:",
		"stApproved": "Aprovada por %s", "stRejected": "Rejeitada por %s", "stPartial": "Falta outra aprovação (%d de %d)",
		"stClosed": "Esta aprovação já foi resolvida.",
		"rExpired": "Este cartão não é mais válido. Abra a aprovação no app.", "rForbidden": "Você não tem permissão para decidir isto.",
		"rNotFound": "Não encontro essa aprovação.", "rSelf": "Você não pode aprovar o seu próprio pedido: outra pessoa decide.",
		"rRole": "Seu papel não basta para decidir isto.", "rAlready": "Você já aprovou; falta outra pessoa.",
		"rKill": "O interruptor geral está ativo: nada é aprovado agora.", "rReadOnly": "A empresa está em modo somente leitura.",
	},
}

func tr(loc, key string) string {
	if m, ok := msgs[loc]; ok {
		if s, ok := m[key]; ok {
			return s
		}
	}
	return msgs["es"][key]
}

// Tr exposes the texts to the API layer (the add-in answers).
func Tr(loc, key string) string { return tr(loc, key) }
