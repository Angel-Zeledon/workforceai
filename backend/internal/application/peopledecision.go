package application

import (
	"context"
	"fmt"
	"regexp"
	"strings"
	"time"

	"aiworkforce/backend/internal/domain"
)

// Decisions about people (auditoría de negocio 2026-12-09, «Cuándo decide una persona»). Selecting or discarding
// candidates, approving or denying credit, rating performance and disciplining are high risk (AI Act annex III, RGPD
// art. 22): an agent may prepare a recommendation, never the decision. When a request asks for one, the task still
// runs, but its result waits for a person's signature with a written reason before it counts as done; the person who
// asked can never sign it (not directly, not as a substitute of somebody, not through the "nobody else can" exception
// of the ficha) and a rejection stops what depends on it. Every step is in the audit trail.
//
// Detection looks only at what the person wrote in the request, never at documents, quotations or attachments inside
// it: a phrase in a pasted CV or contract does not start anything. It is conservative on purpose: a strong phrase
// (verb + people, credit request, performance of someone) always counts; any decision verb counts too when the agent's
// ficha declares the category «decisiones sobre personas».

// PeopleDecisionAction is the action of the approval the signature asks for.
const PeopleDecisionAction = "people.decision"

const peopleDecisionKey = "people_decision"

// Kinds of decision about people.
const (
	PeopleEmployment  = "employment"
	PeopleCredit      = "credit"
	PeoplePerformance = "performance"
	PeopleDiscipline  = "discipline"
)

// MinPeopleDecisionNote is the shortest reason of whoever decides about people.
const MinPeopleDecisionNote = 10

// PeopleDecisionScope tells whether an agent's ficha declares the category «decisiones sobre personas».
type PeopleDecisionScope interface {
	DecidesAboutPeople(ctx context.Context, org, agentID string) bool
}

// SetPeopleDecisions installs the reader of the ficha category (nil: only the phrases decide).
func (o *Orchestrator) SetPeopleDecisions(s PeopleDecisionScope) { o.peopleScope = s }

func isPeopleDecision(a domain.Approval) bool {
	v, _ := a.Context[peopleDecisionKey].(bool)
	return v
}

// peopleDecisionRule is the rule of the signature: a reason always; the requester never approves, neither directly
// nor as the substitute of an absent responsible nor with the «nobody else can» exception.
func peopleDecisionRule(ap domain.Approval, st domain.ApprovalStatus, actor string, behalf behalfInfo, note string) error {
	if !isPeopleDecision(ap) {
		return nil
	}
	if len([]rune(strings.TrimSpace(note))) < MinPeopleDecisionNote {
		return fmt.Errorf("%w: una decisión sobre personas necesita el motivo por escrito (al menos %d letras)", domain.ErrInvalid, MinPeopleDecisionNote)
	}
	if cannedNote(note) {
		return fmt.Errorf("%w: una decisión sobre personas necesita tu motivo, no un texto automático", domain.ErrInvalid)
	}
	// Only a person with their own session decides: not a link in an e-mail, a Slack button, a token or a batch
	// without a reason of its own (the requester could hide behind them, since those carry no person).
	if PersonID(actor) == "" {
		return fmt.Errorf("%w: una decisión sobre personas solo la firma una persona, dentro de la app y con su sesión", domain.ErrForbidden)
	}
	if st != domain.ApprovalApproved || ap.RequestedBy == "" {
		return nil
	}
	req := PersonID(ap.RequestedBy)
	if strings.EqualFold(actor, ap.RequestedBy) || (req != "" && strings.EqualFold(PersonID(actor), req)) {
		return fmt.Errorf("%w: la decisión sobre personas no puede firmarla quien la pidió", domain.ErrForbidden)
	}
	for _, o := range behalf.of {
		if strings.EqualFold(o.ID, ap.RequestedBy) || (req != "" && strings.EqualFold(PersonID(o.ID), req)) {
			return fmt.Errorf("%w: no puedes firmar en nombre de quien pidió esta decisión sobre personas", domain.ErrForbidden)
		}
	}
	return nil
}

// cannedNote: the texts that the app itself writes as the reason of a decision made through a link, Slack or a batch.
// They are never the reason of a person.
func cannedNote(note string) bool {
	n := strings.ToLower(strings.TrimSpace(note))
	return strings.HasPrefix(n, "decided from ") || n == "batch decision"
}

// ---- detection ----

var (
	fencedRe  = regexp.MustCompile("(?s)```.*?```")
	quotedRe  = regexp.MustCompile(`(?s)«[^»]*»|“[^”]*”|"[^"\n]*"|(?:^|[\s(])'[^'\n]{3,}'`)
	blockRe   = regexp.MustCompile(`(?m)^\s*>.*$`)
	markerRe  = regexp.MustCompile(`(?im)^\s*(documento|texto|contenido|adjunto|cita|correo|email|mensaje|carta|curr[ií]culum|cv|document|text|content|attachment|quote|message|letter|resume|documento anexo|conte[uú]do|anexo|mensagem|carta)\b[^\n:]{0,30}:|^\s*(-{3,}|={3,}|_{3,})\s*$`)
	punctRe   = regexp.MustCompile(`[(),:\x{00a0}\x{2013}\x{2014}\x{2018}\x{2019}-]+`)
	accentMap = strings.NewReplacer("á", "a", "é", "e", "í", "i", "ó", "o", "ú", "u", "ü", "u", "ñ", "n", "ã", "a", "õ", "o", "ç", "c", "â", "a", "ê", "e", "ô", "o", "à", "a")
)

// ownWords keeps what the person wrote as their request: no code blocks, quotations, quoted lines, and nothing after a
// label that introduces pasted content («Documento:», «---»). Lower case, without accents.
func ownWords(text string) string {
	t := fencedRe.ReplaceAllString(text, " ")
	// A label that opens the text is the person's own heading («Texto: despide a Carlos»), not pasted content: only a
	// label after something the person wrote cuts. Otherwise a label in front of the request would hide it.
	for _, loc := range markerRe.FindAllStringIndex(t, -1) {
		if strings.TrimSpace(t[:loc[0]]) != "" {
			t = t[:loc[0]]
			break
		}
	}
	t = blockRe.ReplaceAllString(t, " ")
	t = quotedRe.ReplaceAllString(t, " ")
	t = accentMap.Replace(strings.ToLower(t))
	return punctRe.ReplaceAllString(t, " ") // a parenthesis or a comma between the verb and the people does not hide them
}

const (
	peopleObj  = `(?:candidat\w+|aspirante\w*|postulante\w*|solicitante\w*|empleado\w*|trabajador\w*|colaborador\w*|curricul\w*|cvs?|hojas? de vida|funcionario\w*|applicants?|candidates?|employees?|resumes?|staff)`
	gap2       = `(?:\s+(?:a|al|los|las|el|la|todos|todas|de|do|da|dos|das|os|as|the|all|these|those|\w+)){0,6}?\s+`
	creditObj  = `(?:credito|prestamo|financiamiento|emprestimo|financiacao|credit|loan)`
	creditReq  = `(?:solicitud\w*|peticion\w*|linea\w*|limite\w*|tramite\w*|pedido\w*|application\w*|request\w*|line|limit)`
	decideVerb = `(?:descart|rechaz|filtr|aprueb|deneg|nieg|autoriz|seleccion|preseleccion|elimin|excluy|exclu|ordena|rankea|clasific|califica|evalua|despid|sancion|decid|elige|contrata|contrate|ascend|promuev|reject|discard|approve|deny|decline|rank|select|shortlist|hire|fire|terminate|dismiss|decide|screen|disqualify|rejeit|aprove|negue|classific|avali|demit|conced|otorg)\w*`
)

type peoplePattern struct {
	kind string
	re   *regexp.Regexp
}

var peoplePatterns = []peoplePattern{
	// employment / selection: strong verbs may take up to three words before the people
	{PeopleEmployment, regexp.MustCompile(`\b(?:descart\w*|filtr\w*|rechaz\w*|elimin\w*|excluy\w*|exclu\w+|preseleccion\w*|seleccion\w*|contrata\w*|contrate\w*|ascend\w*|promuev\w*|promov\w*|rejeit\w*|reject\w*|discard\w*|screen\w*|filter\w*|shortlist\w*|disqualify\w*|eliminate\w*|exclude\w*|hire|promote|select\w*)\b` + gap2 + peopleObj + `\b`)},
	// ranking verbs only when the people come right after
	{PeopleEmployment, regexp.MustCompile(`\b(?:ordena\w*|rankea\w*|clasific\w*|prioriz\w*|jerarquiz\w*|rank\w*|classific\w*)\s+(?:a\s+)?(?:los\s+|las\s+|os\s+|as\s+|the\s+|all\s+|todos\s+)?(?:los\s+|las\s+)?(?:\w+\s+)?` + peopleObj + `\b`)},
	// credit
	{PeopleCredit, regexp.MustCompile(`\b(?:aprueb\w*|deneg\w*|nieg\w*|rechaz\w*|autoriz\w*|otorg\w*|conced\w*|aprov\w*|neg\w*|rejeit\w*|approve\w*|deny\w*|denies|decline\w*|grant\w*|refuse\w*|reject\w*)\b(?:\s+\w+){0,3}?\s+` + creditReq + `\s+(?:de\s+|do\s+|da\s+|for\s+|of\s+)?(?:un\s+|el\s+|o\s+)?` + creditObj + `\b`)},
	{PeopleCredit, regexp.MustCompile(`\b(?:aprueb\w*|deneg\w*|nieg\w*|rechaz\w*|autoriz\w*|otorg\w*|conced\w*|aprov\w*|rejeit\w*|approve\w*|deny\w*|decline\w*|grant\w*|refuse\w*)\s+(?:\w+\s+){0,2}` + creditObj + `\s+(?:de|del|a|para|do|da|to|for)\s+\w+`)},
	{PeopleCredit, regexp.MustCompile(`\b(?:approve\w*|deny\w*|decline\w*|grant\w*|refuse\w*|reject\w*)\s+(?:the\s+|this\s+|that\s+|a\s+|an\s+)?(?:\w+\s+)?` + creditObj + `\s+` + creditReq + `\b`)},
	// performance
	{PeoplePerformance, regexp.MustCompile(`\b(?:califica\w*|calific\w*|puntua\w*|evalua\w*|avali\w*|pontu\w*|rate|rating|score|scoring|grade|grading|evaluate|assess|rank|ranking)\s+(?:el\s+|la\s+|o\s+|a\s+|the\s+)?(?:\w+\s+)?(?:desempeno|rendimiento|performance|desempenho)\s+(?:de|del|da|do|of|for)\b`)},
	// discipline
	{PeopleDiscipline, regexp.MustCompile(`\b(?:despid(?:e|a|ir|as|an)|sancion\w*|amonest\w*|suspend(?:e|er|a)|demit\w*|punir|puna|advert\w*)\s+a\s+\w+`)},
	{PeopleDiscipline, regexp.MustCompile(`\b(?:fire|terminate|dismiss|discipline|suspend|sanction)\s+(?:the\s+|this\s+|that\s+)?(?:\w+\s+)?(?:employee|worker|staff|team member|person|people)\b`)},
}

var decideVerbRe = regexp.MustCompile(`\b` + decideVerb + `\b`)

// nounEndings are the endings that make a word with a decision stem a noun («selección», «contratación», «hiring»,
// «ordenador», «evaluation»): talking about the process is not asking for the decision.
var nounEndings = []string{"cion", "ciones", "sion", "siones", "cao", "coes", "tion", "tions", "ing", "ment", "ments", "dor", "dores", "dora", "doras", "ncia", "ncias", "mente", "ivo", "ivos", "iva", "ivas", "ario", "arios", "ante", "antes", "nte", "ntes", "ismo", "ado", "ados", "ido", "idos"}

func isNoun(w string) bool {
	for _, e := range nounEndings {
		if strings.HasSuffix(w, e) {
			return true
		}
	}
	return false
}

// DetectPeopleDecision says whether a request asks an agent to decide about specific people and of what kind. strong is
// the phrase detector alone; withCategory also counts any decision verb (the agent's ficha declares the category).
// Only the person's own words are examined (ownWords).
func DetectPeopleDecision(request string, withCategory bool) (kind string, ok bool) {
	t := ownWords(request)
	for _, p := range peoplePatterns {
		if p.re.MatchString(t) {
			return p.kind, true
		}
	}
	if withCategory {
		for _, w := range decideVerbRe.FindAllString(t, -1) {
			if !isNoun(w) {
				return PeopleEmployment, true
			}
		}
	}
	return "", false
}

// peopleDecisionKind is what this task's request asks about people ("" when nothing, or for helpers and sign-offs).
func (o *Orchestrator) peopleDecisionKind(ctx context.Context, rs *run, t domain.Task, agent domain.Agent) string {
	if t.SignOff || isHelperPart(t) {
		return ""
	}
	cat := o.peopleScope != nil && o.peopleScope.DecidesAboutPeople(ctx, o.org(ctx), agent.ID)
	kind, ok := DetectPeopleDecision(rs.req.Text, cat)
	if !ok {
		return ""
	}
	return kind
}

// peopleDecisionNote tells the agent it only recommends.
func peopleDecisionNote(in *RunTaskRequest) {
	in.Task.Description = strings.TrimSpace(in.Task.Description) + "\n\nIMPORTANTE: esto toca a personas concretas (selección, crédito, desempeño o disciplina). " +
		"Prepara solo una recomendación razonada y con los criterios usados; la decisión la toma y la firma una persona, no tú."
}

// peopleDecisionGate holds the finished task until a person (never the requester) decides with a reason.
// OutcomeDone means signed: the task goes on to complete.
func (o *Orchestrator) peopleDecisionGate(ctx context.Context, rs *run, t *domain.Task, agent domain.Agent, kind string) Outcome {
	org := o.org(ctx)
	prev, found := o.lastPeopleDecision(ctx, t.ID)
	var ap domain.Approval
	var ch <-chan domain.Approval
	var err error
	switch {
	case found && prev.Status == domain.ApprovalApproved:
		o.stampPeopleDecision(t, prev, true)
		return OutcomeDone
	case found && prev.Status == domain.ApprovalRejected:
		o.stampPeopleDecision(t, prev, false)
		o.blockTask(ctx, rs, *t, peopleDecisionRejected(prev))
		return OutcomeBlocked
	case found && prev.Status == domain.ApprovalPending:
		ap, ch, err = o.approvals.Attach(ctx, prev.ID)
	default:
		summary := ""
		if t.Output != nil {
			summary = truncate(strings.TrimSpace(t.Output.Summary), 700)
		}
		ap = domain.Approval{TaskID: t.ID, AgentID: t.AgentID, Action: PeopleDecisionAction, Risk: "high",
			Title: "Decisión sobre personas: " + t.Title,
			Details: "Esta solicitud pide decidir sobre personas concretas. " + agent.Name + " solo prepara una recomendación; la decisión es tuya y queda registrada con tu motivo." +
				"\n\nRecomendación del agente: " + summary,
			Context: map[string]any{peopleDecisionKey: true, "kind": kind, "step": t.Title}}
		governApproval(&ap, rs, PolicyVerdict{RequiredApprovals: 1, NoSelfApproval: true})
		ap, ch, err = o.approvals.Request(ctx, ap)
	}
	if err != nil {
		o.failTask(ctx, rs, *t, err)
		return OutcomeFailed
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.people_decision_requested", Entity: "task", EntityID: t.ID,
		Details: map[string]any{"approval_id": ap.ID, "request_id": rs.req.ID, "kind": kind, "agent_id": t.AgentID}})
	tid := t.ID
	t.Status = domain.TaskAwaitingApproval
	if err := o.store.UpdateTask(ctx, org, *t); err != nil {
		o.log.Warn("update task", "err", err)
	}
	o.setRequestStatus(ctx, rs, domain.RequestAwaitingApproval)
	o.setState(ctx, t.AgentID, domain.StateAwaitingApproval, "Esperando la decisión de una persona: "+t.Title, &tid, 80)
	o.emitMetrics(ctx)
	resume := YieldSlot(ctx)
	res, werr := o.awaitApproval(ctx, rs, ch, ap, o.approvals.Deadline(ap))
	resume()
	if werr != nil {
		return OutcomeFailed // shutdown: the approval is kept and attached again on restart
	}
	o.setRequestStatus(ctx, rs, domain.RequestRunning)
	if res.Status != domain.ApprovalApproved {
		o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.people_decision_rejected", Entity: "task", EntityID: t.ID,
			Details: map[string]any{"approval_id": res.ID, "by": approverIDs(res), "note": res.Note, "kind": kind}})
		o.stampPeopleDecision(t, res, false)
		o.blockTask(ctx, rs, *t, peopleDecisionRejected(res))
		return OutcomeBlocked
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "task.people_decision_signed", Entity: "task", EntityID: t.ID,
		Details: map[string]any{"approval_id": res.ID, "by": approverIDs(res), "note": res.Note, "kind": kind, "requested_by": rs.requestedBy}})
	t.Status = domain.TaskRunning
	o.stampPeopleDecision(t, res, true)
	return OutcomeDone
}

// stampPeopleDecision leaves on the output who decided, with what reason and when.
func (o *Orchestrator) stampPeopleDecision(t *domain.Task, a domain.Approval, approved bool) {
	if t.Output == nil {
		return
	}
	pd := &domain.PeopleDecision{Approved: approved, Note: strings.TrimSpace(a.Note), At: time.Now().UTC()}
	if by := approverIDs(a); len(by) > 0 {
		pd.By = by
	}
	t.Output.PeopleDecision = pd
	if approved {
		t.Output.AddReviewer(domain.OutputReviewer{Kind: "people_decision", By: pd.By, Note: pd.Note, At: pd.At})
	}
}

func (o *Orchestrator) lastPeopleDecision(ctx context.Context, taskID string) (domain.Approval, bool) {
	all, err := o.store.ListApprovals(ctx, o.org(ctx), "")
	if err != nil {
		return domain.Approval{}, false
	}
	var found domain.Approval
	ok := false
	for _, a := range all {
		if a.TaskID == taskID && a.Action == PeopleDecisionAction && isPeopleDecision(a) && (!ok || a.CreatedAt.After(found.CreatedAt)) {
			found, ok = a, true
		}
	}
	return found, ok
}

func peopleDecisionRejected(a domain.Approval) string {
	s := "La persona responsable no firmó la decisión sobre personas"
	if n := strings.TrimSpace(a.Note); n != "" {
		s += ": " + n
	}
	return s
}
