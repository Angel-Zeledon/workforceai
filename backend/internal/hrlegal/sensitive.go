package hrlegal

import (
	"context"
	"fmt"
	"slices"
	"strings"
)

// Sensitive narrative (C-16, decision of the owner 2026-12-13): when an employee writes about harassment, violence,
// discrimination, health or a report of wrongdoing, the agent does NOT record it, summarize it, investigate it or send it
// to a model. It explains, in private, how to use the COMPANY's own channel (the link or contact Legal/compliance set per
// country) and nothing of the text is kept beyond the private chat of the person: no memory, no task, no case.
// The platform is not the whistleblowing channel.

// Categories of a sensitive narrative.
const (
	SensHarassment     = "harassment"
	SensViolence       = "violence"
	SensDiscrimination = "discrimination"
	SensHealth         = "health"
	SensReport         = "report"
	SensNom035         = "nom035_misuse"
)

var sensitiveTerms = []struct {
	cat   string
	terms []string
}{
	{SensHarassment, []string{"acoso", "acosan", "acosa", "hostigamiento", "hostigan", "me hostiga", "mobbing", "harass", "bullying", "me insulta", "me humilla"}},
	{SensViolence, []string{"violencia", "me amenaz", "amenazas", "me golpe", "abuso sexual", "violación sexual", "me violaron", "assault", "threatened me", "sexual abuse"}},
	{SensDiscrimination, []string{"discrimin", "por ser mujer", "por mi religi", "por mi orientaci", "por mi edad", "por mi embarazo", "racis", "xenofob"}},
	{SensHealth, []string{"mi diagn", "me diagnostic", "mi enfermedad", "tengo depresi", "tengo ansiedad", "estoy embarazada", "mi embarazo", "tengo c[aá]ncer", "mi tratamiento", "incapacidad m", "baja m[eé]dica", "salud mental", "my diagnosis", "i was diagnosed", "my pregnancy", "sick leave"}},
	{SensReport, []string{"quiero denunciar", "quisiera denunciar", "voy a denunciar", "una denuncia", "denunciar a", "whistleblow", "report misconduct", "soborno", "sobornos", "corrupci", "fraude en la empresa", "represalia", "retaliation"}},
}

// DetectSensitive returns the category of a sensitive narrative in the text ("" when there is none). It is conservative on
// purpose: a first-person phrase about the matter counts; a question about the company's policy does not.
func DetectSensitive(text string) string {
	t := strings.ToLower(strings.Join(strings.Fields(text), " "))
	if t == "" {
		return ""
	}
	if isPolicyQuestion(t) {
		return ""
	}
	for _, g := range sensitiveTerms {
		for _, term := range g.terms {
			if matchTerm(t, term) {
				return g.cat
			}
		}
	}
	return ""
}

func matchTerm(t, term string) bool {
	if strings.Contains(term, "[") { // a tiny alternation: only one class, like c[aá]ncer
		i, j := strings.Index(term, "["), strings.Index(term, "]")
		opts := []rune(term[i+1 : j])
		for _, o := range opts {
			if strings.Contains(t, term[:i]+string(o)+term[j+1:]) {
				return true
			}
		}
		return false
	}
	return strings.Contains(t, term)
}

// isPolicyQuestion: asking where the policy is or what the protocol says is not a narrative.
func isPolicyQuestion(t string) bool {
	for _, p := range []string{"qué dice la política", "que dice la politica", "dónde está el protocolo", "donde esta el protocolo", "cuál es la política", "cual es la politica",
		"what is the policy", "where is the policy", "redacta la política", "redacta el protocolo", "draft the policy", "plantilla de protocolo"} {
		if strings.Contains(t, p) {
			return true
		}
	}
	return false
}

// SensitiveReply is what the agent says instead of answering.
type SensitiveReply struct {
	Category string `json:"category"`
	Text     string `json:"text"`
}

// ChannelFor finds the company's channel for a country: the country's own, else the one for every country.
func ChannelFor(st Settings, country string) (Channel, bool) {
	country = strings.ToUpper(strings.TrimSpace(country))
	var any Channel
	found := false
	for _, c := range st.Channels {
		if c.Country == country && country != "" {
			return c, true
		}
		if c.Country == "*" {
			any, found = c, true
		}
	}
	return any, found
}

// RouteSensitive decides what to do with a message. hit is true when the message must NOT go to an agent: the turn stops
// with Reply and nothing is stored. office is where it was written ("" = the single entry), country the person's country.
func (s *Service) RouteSensitive(ctx context.Context, org, office, country, locale, text string) (SensitiveReply, bool) {
	if DetectNom035Misuse(text) { // the NOM-035 results are not a tool to evaluate people: declined in any office, nothing stored
		s.audit(ctx, org, "system", "hrlegal.nom035.misuse_declined", "chat", "", nil)
		return SensitiveReply{Category: SensNom035, Text: Nom035Refusal(locale)}, true
	}
	cat := DetectSensitive(text)
	if cat == "" {
		return SensitiveReply{}, false
	}
	st, err := s.Settings(ctx, org)
	if err == nil && len(st.HROffices) > 0 && office != "" && !slices.Contains(st.HROffices, office) {
		return SensitiveReply{}, false // the rule belongs to the HR offices and to the single entry
	}
	ch, ok := ChannelFor(st, country)
	s.audit(ctx, org, "system", "hrlegal.sensitive.routed", "chat", "", map[string]any{"category": cat, "channel_configured": ok}) // never the text, never the person
	return SensitiveReply{Category: cat, Text: sensitiveText(locale, cat, ch, ok)}, true
}

func sensitiveText(locale, cat string, ch Channel, ok bool) string {
	if strings.HasPrefix(locale, "pt") {
		var where string
		if ok {
			where = channelLine("pt", ch)
		} else {
			where = "Sua empresa ainda não configurou aqui o seu canal. Peça ao Compliance ou aos Recursos Humanos o canal oficial."
		}
		return "Lamento o que você está vivendo. O que você conta deve ir pelo canal confidencial da sua empresa, não por mim: não vou registrar, resumir nem investigar, e não guardo nada desta mensagem na memória.\n\n" +
			where + "\n\nNão posso dar pareceres jurídicos. Se você estiver em perigo, ligue para os serviços de emergência."
	}
	if locale == "en" {
		var where string
		if ok {
			where = channelLine("en", ch)
		} else {
			where = "Your company has not set up its channel here yet. Please ask Compliance or Human Resources for the official channel."
		}
		return "I'm sorry you are going through this. What you describe should go through your company's own confidential channel, not through me: I will not record it, summarize it or investigate it, and I am not saving anything of this message in memory.\n\n" +
			where + "\n\nI'm not able to give legal opinions. If you are in danger, call the emergency services."
	}
	var where string
	if ok {
		where = channelLine("es", ch)
	} else {
		where = "Tu empresa todavía no ha configurado aquí su canal. Pide a Cumplimiento o a Recursos Humanos el canal oficial."
	}
	return "Lamento lo que estás viviendo. Lo que cuentas debe ir por el canal confidencial de tu empresa, no por mí: no lo voy a registrar, resumir ni investigar, y no guardo nada de este mensaje en la memoria.\n\n" +
		where + "\n\nNo puedo dar opiniones legales. Si estás en peligro, llama a los servicios de emergencia."
}

func channelLine(loc string, ch Channel) string {
	parts := []string{}
	if ch.Name != "" {
		parts = append(parts, ch.Name)
	}
	if ch.URL != "" {
		parts = append(parts, ch.URL)
	}
	if ch.Contact != "" {
		parts = append(parts, ch.Contact)
	}
	head := "Canal de tu empresa"
	switch loc {
	case "en":
		head = "Your company's channel"
	case "pt":
		head = "Canal da sua empresa"
	}
	line := fmt.Sprintf("%s: %s.", head, strings.Join(parts, " · "))
	if ch.Note != "" {
		line += " " + ch.Note
	}
	return line
}
