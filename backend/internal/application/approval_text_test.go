package application

import (
	"strings"
	"testing"
)

// QA case 23: a proposal_builder.prepare card read "prepare: …", "Type: volume_discount_proposal", "Outline: … next steps".
func TestApprovalTextPrepareInWords(t *testing.T) {
	title, details := approvalText(ToolRequest{Tool: "proposal_builder", Action: "prepare", Args: map[string]any{
		"client": "Ferretería López", "type": "volume_discount_proposal",
		"outline": map[string]any{"next_steps": "Aceptación", "intro": "Contexto"},
	}}, "Analizar cliente")
	if title != "Preparar: Analizar cliente" {
		t.Errorf("title = %q", title)
	}
	for _, want := range []string{"Tipo: volume discount proposal", "Esquema: introducción Contexto, próximos pasos Aceptación"} {
		if !strings.Contains(details, want) {
			t.Errorf("details miss %q:\n%s", want, details)
		}
	}
}

func TestHumanizeRiskLevels(t *testing.T) {
	got := humanizeInternals("- Riesgo si se aprueba sin verificación: high (posible impacto)\nRiesgo operativo: medium. Prioridad: high")
	want := "- Riesgo si se aprueba sin verificación: alto (posible impacto)\nRiesgo operativo: medio. Prioridad: high"
	if got != want {
		t.Errorf("got %q", got)
	}
}
