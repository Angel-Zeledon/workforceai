package api

import (
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"aiworkforce/backend/internal/desk"
	"aiworkforce/backend/internal/textfold"
)

// /ventanilla <departamento> <pregunta> (docs/superpowers/specs/2026-12-07-uso-corporativo-de-la-ia.md, change 1): the
// same as «Preguntar a un departamento» of the screen, from the chat box. The department name may have several words
// («RR. HH.»), so it is matched against the departments with an open desk, the longest name first.

func init() {
	cmdHandlers["desk"] = handler{run: cmdDesk, available: func(s *server) bool { return s.Desk != nil }}
}

func cmdDesk(c *cmdCall) (*cmdResult, *cmdFail) {
	m := c.s.deskModel(c.r)
	var doors []deskDoor
	if m != nil {
		on, err := c.s.Desk.Enabled(c.ctx, c.org)
		if err != nil {
			return nil, c.serviceFail(err)
		}
		for _, st := range on {
			if o, ok := m.Office(st.OfficeID); ok && st.AgentID != "" {
				doors = append(doors, deskDoor{OfficeID: o.ID, Name: o.Name, General: o.General})
			}
		}
	}
	names := make([]string, len(doors))
	for i, d := range doors {
		names[i] = d.Name
	}
	text := strings.TrimSpace(c.str("text"))
	how := c.t3("Escribe /ventanilla <departamento> <tu pregunta>.", "Type /desk <department> <your question>.", "Digite /guiche <departamento> <sua pergunta>.")
	if len(doors) == 0 {
		return msgResult(c.t3("Ventanilla", "Help desk", "Guichê"), c.t3("Ningún departamento tiene la ventanilla abierta todavía.", "No department has opened its help desk yet.", "Nenhum departamento abriu o guichê ainda."), nil), nil
	}
	list := strings.Join(names, ", ")
	// the longest name that starts the text wins («RR. HH.» before «RR»)
	slices.SortFunc(doors, func(a, b deskDoor) int { return len(b.Name) - len(a.Name) })
	fold := textfold.Fold(text)
	var door *deskDoor
	var question string
	for i, d := range doors {
		n := textfold.Fold(d.Name)
		if rest, ok := strings.CutPrefix(fold, n); ok && (rest == "" || rest[0] == ' ' || rest[0] == ':' || rest[0] == ',') {
			door, question = &doors[i], strings.TrimLeft(string([]rune(text)[len([]rune(n)):]), " :,")
			break
		}
	}
	if door == nil || strings.TrimSpace(question) == "" {
		return msgResult(c.t3("Ventanilla", "Help desk", "Guichê"), how+" "+c.t3("Departamentos con ventanilla: ", "Departments with a help desk: ", "Departamentos com guichê: ")+list+".", nil), nil
	}
	if c.s.quotaOver(c.r) {
		return nil, fail(http.StatusPaymentRequired, "person_quota_reached", quotaReachedMsg, "You reached your monthly quota. Ask your manager for more to start something new.")
	}
	who, ok := c.s.deskPerson(c.r, m)
	if !ok {
		return nil, fail(http.StatusForbidden, "forbidden", "Solo una persona puede preguntar a la ventanilla.", "Only a person can ask the help desk.")
	}
	q, err := c.s.Desk.Ask(c.ctx, c.org, door.OfficeID, door.Name, who, question)
	switch {
	case err == nil:
	case errors.Is(err, desk.ErrRateLimited):
		return nil, fail(http.StatusTooManyRequests, "desk_rate_limited", deskRateMsg, "You asked many questions in a row. Wait a while before asking again.")
	case errors.Is(err, desk.ErrNotFound):
		return nil, fail(http.StatusNotFound, "not_found", "Ese departamento no tiene la ventanilla abierta.", "That department has not opened its help desk.")
	case errors.Is(err, desk.ErrInvalid):
		return nil, fail(http.StatusBadRequest, "invalid", "Escribe tu pregunta en pocas palabras (hasta 800 caracteres).", "Write your question briefly (up to 800 characters).")
	default:
		return nil, c.serviceFail(err)
	}
	if q.Status == desk.StatusEscalated {
		if o, ok := m.Office(door.OfficeID); ok {
			c.s.deskTellStaff(c.ctx, m, o, q)
		}
		return msgResult(door.Name, fmt.Sprintf(c.t3("Lo pasé a %s: una persona del departamento te responderá. La respuesta te llegará en «Preguntar a un departamento».", "I passed it to %s: a person of the department will answer. The answer will reach you in “Ask a department”.", "Passei para %s: uma pessoa do departamento vai responder. A resposta chegará em «Perguntar a um departamento»."), door.Name), map[string]any{"question_id": q.ID, "status": q.Status}), nil
	}
	return msgResult(door.Name, q.Answer+"\n\n"+c.t3("Fuente: ", "Source: ", "Fonte: ")+strings.Join(q.Cites, ", "), map[string]any{"question_id": q.ID, "status": q.Status, "cites": q.Cites}), nil
}
