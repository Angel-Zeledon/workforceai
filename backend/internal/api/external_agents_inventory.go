package api

import (
	"context"
	"encoding/csv"
	"fmt"
	"strings"
	"time"

	"aiworkforce/backend/internal/intake"
	"aiworkforce/backend/internal/offices"
)

func init() {
	for lang, add := range map[string]map[string]string{
		"es": {"ext.label": "Externo · %s", "ext.a2a": "Agente A2A (tarjeta de agente)", "ext.mcp": "Servidor MCP", "ext.webhook": "Endpoint HTTP",
			"work.paused": "En pausa", "work.killed": "Detenido", "work.ext": "Trabajo real (agente externo)"},
		"en": {"ext.label": "External · %s", "ext.a2a": "A2A agent (agent card)", "ext.mcp": "MCP server", "ext.webhook": "HTTP endpoint",
			"work.paused": "Paused", "work.killed": "Stopped", "work.ext": "Real work (external agent)"},
		"pt": {"ext.label": "Externo · %s", "ext.a2a": "Agente A2A (cartão de agente)", "ext.mcp": "Servidor MCP", "ext.webhook": "Endpoint HTTP",
			"work.paused": "Em pausa", "work.killed": "Interrompido", "work.ext": "Trabalho real (agente externo)"},
	} {
		for k, v := range add {
			intakeWords[lang][k] = v
		}
	}
}

// writeExtInventory adds the external agents to the inventory of AI systems (the CSV of the direction).
func (s *server) writeExtInventory(ctx context.Context, org string, cw *csv.Writer, words map[string]string, m *offices.Model) {
	list := func(codes []string) string {
		out := make([]string, 0, len(codes))
		for _, c := range codes {
			out = append(out, words[c])
		}
		return strings.Join(out, "; ")
	}
	for _, a := range s.extForInventory(ctx, org) {
		office := ""
		if m != nil {
			if of, ok := m.Office(a.OfficeID); ok {
				office = of.Name
			}
		}
		_, reasons := intake.Assess(a.Data, a.Actions)
		why := []string{}
		for _, c := range reasons {
			why = append(why, words[c])
		}
		decidedAt := ""
		if !a.DecidedAt.IsZero() {
			decidedAt = a.DecidedAt.UTC().Format(time.DateOnly)
		}
		work := words["work.ext"]
		switch {
		case a.Killed:
			work = words["work.killed"]
		case a.Paused:
			work = words["work.paused"]
		case a.Status != intake.StatusApproved:
			work = words["work.test"]
		}
		_ = cw.Write([]string{csvCell(a.Name), csvCell(fmt.Sprintf(words["ext.label"], a.Platform)), csvCell(office), csvCell(a.OwnerName), csvCell(a.Purpose),
			list(a.Data), words["ext."+a.EndpointType], list(a.Actions), words[a.Level], strings.Join(why, "; "), words[a.Status], words[a.Route],
			csvCell(a.DecidedBy), decidedAt, work})
	}
}
