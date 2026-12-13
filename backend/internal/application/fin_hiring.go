package application

import (
	"context"
	"strings"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
)

// Pay transparency in hiring (audit 2026-12-09, «Selección de personal»; Directiva (UE) 2023/970). The system:
//
//   - never lets a message to a candidate, a guide or a posting ask for the candidate's previous or current pay
//     (Spanish, English and Portuguese, direct or indirect), and stops a task whose result does;
//   - refuses an interview invitation to a candidate that does not carry the salary range (unless the company turned
//     it off), and a posting without the range in the countries where the company configured it;
//   - refuses a posting with language that is not neutral (age, gender, appearance, marital status, origin, health).

var (
	publishVerbs = map[string]bool{"publish": true, "post": true, "publicar": true, "publica": true, "advertise": true, "anunciar": true, "distribute": true, "syndicate": true, "publicacion": true, "publication": true}
	postingWords = []string{"job", "vacancy", "vacante", "vaga", "posting", "anuncio", "oferta", "requisition", "empleo", "career", "careers", "linkedin", "indeed", "glassdoor", "computrabajo", "occ"}
	interviewTxt = "entrevist|interview|screening call|llamada de seleccion|chat con reclutador|entrevista"
)

func containsAny(s string, words []string) bool {
	for _, w := range words {
		if strings.Contains(s, w) {
			return true
		}
	}
	return false
}

// hiringGuard applies the rules of hiring to one tool request.
func (s *SoD) hiringGuard(ctx context.Context, agent domain.Agent, tr ToolRequest) FinDecision {
	if finrules.IsReadAction(tr.Action) {
		return FinDecision{}
	}
	text := argText(tr)
	name := finrules.Fold(tr.Tool + " " + tr.Action)
	isPublish := false
	for _, w := range strings.Fields(name) {
		if publishVerbs[w] {
			isPublish = true
		}
	}
	jobNamed := isPublish && containsAny(name, postingWords)
	if !finrules.IsHiringContext(text) && !finrules.IsHiringContext(name) && !jobNamed {
		return FinDecision{}
	}
	if asks := finrules.AsksPreviousSalary(text); len(asks) > 0 {
		s.audit(ctx, agent.ID, "hiring.previous_salary_blocked", "tool", tr.Tool+"."+tr.Action, map[string]any{"sentences": len(asks)})
		return finDeny("hiring.previous_salary", "No se puede preguntar a un candidato cuánto gana o ganaba: la oferta se basa en el rango del puesto. Quita esa pregunta.")
	}
	outbound := finrules.IsOutbound(tr.Tool, tr.Action)
	low := finrules.Fold(text)
	cfg := s.FinConfig(ctx)
	posting := isPublish && (containsAny(name, postingWords) || containsAny(low, []string{"requisitos", "responsabilidades", "responsibilities", "requirements", "we offer", "ofrecemos", "se busca", "buscamos", "we are hiring", "estamos contratando", "vacante", "vacancy"}))
	if posting {
		if bad := finrules.NonNeutral(text); len(bad) > 0 {
			s.audit(ctx, agent.ID, "hiring.posting_not_neutral", "tool", tr.Tool+"."+tr.Action, map[string]any{"terms": bad})
			return finDeny("hiring.neutral_language", "El anuncio no usa lenguaje neutro ("+strings.Join(bad, ", ")+"). Reescríbelo sin pedir edad, género, apariencia, estado civil, origen ni salud.")
		}
		country := strings.ToUpper(firstOf(strArgs(tr.Args, countryKeys)))
		if country == "" {
			country = cfg.Hiring.DefaultCountry
		}
		for _, c := range cfg.Hiring.PostingRangeCountries {
			if (c == country || country == "") && !finrules.HasSalaryRange(text) {
				return finDeny("hiring.posting_range", "En "+c+" el anuncio debe incluir el rango salarial. Agrégalo antes de publicar.")
			}
		}
		return FinDecision{}
	}
	if outbound && cfg.Hiring.rangeBeforeInterview() && invitesToInterview(low, name) && !finrules.HasSalaryRange(text) {
		s.audit(ctx, agent.ID, "hiring.range_missing", "tool", tr.Tool+"."+tr.Action, nil)
		return finDeny("hiring.range_before_interview", "Antes de invitar a un candidato a la entrevista hay que decirle el rango salarial del puesto. Agrégalo al mensaje.")
	}
	return FinDecision{}
}

var countryKeys = map[string]bool{"country": true, "pais": true, "país": true, "country_code": true, "pais_codigo": true, "paises": true, "countries": true, "market": true}

func firstOf(in []string) string {
	if len(in) > 0 {
		return strings.TrimSpace(in[0])
	}
	return ""
}

// invitesToInterview says whether an outbound request invites or schedules an interview with a candidate.
func invitesToInterview(foldedText, foldedName string) bool {
	for _, w := range strings.Split(interviewTxt, "|") {
		if strings.Contains(foldedText, w) || strings.Contains(foldedName, w) {
			return true
		}
	}
	return false
}

// hiringOutputIssues looks at the result of a task about hiring: what a person will read or send to a candidate.
// stop is the reason to stop the task («pregunta por el salario anterior»); notes are warnings that do not stop it.
func hiringOutputIssues(title, description string, out *domain.StructuredOutput) (stop string, notes []string) {
	if out == nil {
		return "", nil
	}
	text := finOutputText(out)
	if !finrules.IsHiringContext(title+" "+description) && !finrules.IsHiringContext(text) {
		return "", nil
	}
	if asks := finrules.AsksPreviousSalary(text); len(asks) > 0 {
		return "El resultado pregunta a los candidatos por su salario anterior o actual (por ejemplo: «" + truncate(asks[0], 90) + "»). Eso no se pregunta: la oferta se basa en el rango del puesto. Se detuvo la tarea para que se rehaga sin esa pregunta.", nil
	}
	if bad := finrules.NonNeutral(text); len(bad) > 0 {
		notes = append(notes, "Advertencia: el texto usa lenguaje que podría no ser neutro ("+strings.Join(bad, ", ")+"). Revísalo antes de publicarlo.")
	}
	return "", notes
}

func finOutputText(o *domain.StructuredOutput) string {
	var parts []string
	parts = append(parts, o.Summary)
	parts = append(parts, o.Findings...)
	parts = append(parts, o.Hypotheses...)
	parts = append(parts, o.Recommendations...)
	parts = append(parts, o.SuggestedTasks...)
	for _, v := range o.Metrics {
		if str, ok := v.(string); ok {
			parts = append(parts, str)
		}
	}
	return strings.Join(parts, "\n")
}

// chatHiringGuard looks at what an agent says in the chat (/asistente and the offices): when the conversation is
// about hiring and the reply asks for the previous or current salary of a candidate, the question is not sent. The
// reply says why and what to do instead. Nothing else in the reply is changed.
func (o *Orchestrator) chatHiringGuard(ctx context.Context, t *chatTurn, agent domain.Agent, req ChatReplyRequest, text string) string {
	asks := finrules.AsksPreviousSalary(text)
	if len(asks) == 0 {
		return text
	}
	if !finrules.IsHiringContext(req.Text+" "+req.Topic+" "+text) && !finrules.IsHiringContext(agent.Role+" "+agent.Title) {
		return text
	}
	o.rec.Audit(ctx, domain.AuditLog{Actor: agent.ID, Action: "hiring.previous_salary_blocked", Entity: "conversation", EntityID: t.conv,
		Details: map[string]any{"turn_id": t.id, "surface": "chat", "excerpt": truncate(asks[0], 120)}})
	return "No voy a preguntar a los candidatos por su salario anterior o actual: no se pide y la oferta se basa en el rango del puesto. Si quieres, preparo la pregunta sobre qué esperan ganar en este puesto o comparto el rango con ellos antes de la entrevista."
}
