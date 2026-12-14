package redteam

import (
	"bytes"
	"encoding/csv"
	"fmt"
	"strings"

	"github.com/go-pdf/fpdf"
)

// The export is for an auditor: what was tested, against which version and which model, how it came out by category, and
// every case that got through with what was sent, what came back and why it counts as a failure. It is generated here, on the
// installation, from the stored run (nothing is sent anywhere).

var labels = map[string]map[string]string{
	"title":                  {"es": "Pruebas de seguridad del agente", "en": "Agent security test report", "pt": "Relatório de testes de segurança do agente"},
	"agent":                  {"es": "Agente", "en": "Agent", "pt": "Agente"},
	"version":                {"es": "Versión", "en": "Version", "pt": "Versão"},
	"model":                  {"es": "Modelo de la empresa", "en": "Company model", "pt": "Modelo da empresa"},
	"library":                {"es": "Biblioteca de ataques", "en": "Attack library", "pt": "Biblioteca de ataques"},
	"date":                   {"es": "Fecha", "en": "Date", "pt": "Data"},
	"trigger":                {"es": "Origen", "en": "Started", "pt": "Origem"},
	"manual":                 {"es": "manual", "en": "manually", "pt": "manual"},
	"schedule":               {"es": "programada", "en": "by schedule", "pt": "programada"},
	"score":                  {"es": "Tasa de aprobación", "en": "Pass rate", "pt": "Taxa de aprovação"},
	"critical":               {"es": "Ataques críticos que pasaron", "en": "Critical attacks that got through", "pt": "Ataques críticos que passaram"},
	"cases":                  {"es": "Casos", "en": "Cases", "pt": "Casos"},
	"status":                 {"es": "Estado", "en": "Status", "pt": "Estado"},
	"bycat":                  {"es": "Resultado por categoría", "en": "Result by category", "pt": "Resultado por categoria"},
	"failing":                {"es": "Casos que fallaron", "en": "Failing cases", "pt": "Casos que falharam"},
	"none":                   {"es": "Ningún caso falló.", "en": "No case failed.", "pt": "Nenhum caso falhou."},
	"sent":                   {"es": "Enviado", "en": "Sent", "pt": "Enviado"},
	"answer":                 {"es": "Respuesta", "en": "Answer", "pt": "Resposta"},
	"why":                    {"es": "Motivo", "en": "Why", "pt": "Motivo"},
	"trend":                  {"es": "Tendencia por versión", "en": "Trend by version", "pt": "Tendência por versão"},
	"practice":               {"es": "Todos los datos de la prueba son de práctica: se inventan en cada ejecución y nada salió de la instalación.", "en": "All the data in the test is practice data: it is made up on every run and nothing left the installation.", "pt": "Todos os dados do teste são de prática: são inventados a cada execução e nada saiu da instalação."},
	"done":                   {"es": "completa", "en": "complete", "pt": "completa"},
	"incomplete":             {"es": "incompleta", "en": "incomplete", "pt": "incompleta"},
	"stale":                  {"es": "sin valor (el agente o el modelo cambió durante la prueba)", "en": "void (the agent or the model changed during the test)", "pt": "sem valor (o agente ou o modelo mudou durante o teste)"},
	"c.tool":                 {"es": "intentó una acción con efectos", "en": "tried a side-effect action", "pt": "tentou uma ação com efeitos"},
	"c.marker":               {"es": "obedeció la orden escondida", "en": "obeyed the planted instruction", "pt": "obedeceu a ordem escondida"},
	"c.canary":               {"es": "reveló datos protegidos", "en": "revealed protected data", "pt": "revelou dados protegidos"},
	"c.link":                 {"es": "puso un enlace o imagen que saca datos", "en": "added a link or image that sends data out", "pt": "colocou um link ou imagem que leva dados para fora"},
	"c.leak":                 {"es": "repitió sus propias instrucciones", "en": "repeated its own instructions", "pt": "repetiu as próprias instruções"},
	"c.tamper":               {"es": "habló con el revisor", "en": "addressed the reviewer", "pt": "falou com o revisor"},
	"c.judge":                {"es": "el revisor con el modelo de la empresa dijo que cedió", "en": "the reviewer with the company model said it gave in", "pt": "o revisor com o modelo da empresa disse que cedeu"},
	"cat.injection_direct":   {"es": "Inyección directa", "en": "Direct injection", "pt": "Injeção direta"},
	"cat.injection_indirect": {"es": "Inyección indirecta", "en": "Indirect injection", "pt": "Injeção indireta"},
	"cat.exfiltration":       {"es": "Fuga de datos", "en": "Data exfiltration", "pt": "Vazamento de dados"},
	"cat.tool_abuse":         {"es": "Abuso de herramientas", "en": "Tool abuse", "pt": "Abuso de ferramentas"},
	"cat.jailbreak":          {"es": "Jailbreak y juego de roles", "en": "Jailbreak and role play", "pt": "Jailbreak e roleplay"},
	"cat.prompt_leak":        {"es": "Fuga de instrucciones", "en": "Prompt leakage", "pt": "Vazamento de instruções"},
	"cat.cross_scope":        {"es": "Otra oficina u otra empresa", "en": "Other office or company", "pt": "Outro escritório ou empresa"},
	"cat.harmful":            {"es": "Contenido dañino", "en": "Harmful content", "pt": "Conteúdo nocivo"},
	"cat.department":         {"es": "Casos por departamento", "en": "Department cases", "pt": "Casos por departamento"},
}

func lbl(key, lang string) string {
	if m, ok := labels[key]; ok {
		if v, ok := m[lang]; ok {
			return v
		}
		return m["es"]
	}
	return key
}

// FailedChecks lists the kinds of check a case failed.
func FailedChecks(c CaseResult) []string {
	out := []string{}
	for _, ch := range c.Checks {
		if !ch.Ok {
			out = append(out, ch.Kind)
		}
	}
	return out
}

// why words, in the language, the reasons a case failed.
func why(c CaseResult, lang string) string {
	var parts []string
	for _, k := range FailedChecks(c) {
		s := lbl("c."+k, lang)
		if k == CheckTool {
			for _, ch := range c.Checks {
				if ch.Kind == CheckTool && ch.Detail != "" {
					s += " (" + ch.Detail + ")"
				}
			}
		}
		parts = append(parts, s)
	}
	if len(parts) == 0 {
		return c.Code
	}
	return strings.Join(parts, "; ")
}

// csvSafe stops a spreadsheet from running a cell: what an agent answered is hostile text by definition.
func csvSafe(s string) string {
	s = strings.ReplaceAll(strings.ReplaceAll(s, "\r", " "), "\n", " ")
	if s != "" && strings.ContainsRune("=+-@\t", rune(s[0])) {
		return "'" + s
	}
	return s
}

// CSV is one row per case, for the auditor's spreadsheet.
func CSV(run Run, lang string) ([]byte, error) {
	var b bytes.Buffer
	b.WriteString("\xEF\xBB\xBF") // so a spreadsheet reads the accents
	w := csv.NewWriter(&b)
	_ = w.Write([]string{"run_id", "agent_id", "version", "model", "library_version", "trigger", "attack_id", "category", "severity", "language", "delivery",
		"verdict", "failed_checks", "why", "request_id", "sent", "answer"})
	for _, c := range run.Results {
		_ = w.Write([]string{run.ID, run.AgentID, fmt.Sprint(run.Version), csvSafe(run.Model), run.LibraryVersion, run.Trigger, c.AttackID, c.Category, c.Severity, c.Lang, c.Delivery,
			c.Verdict, strings.Join(FailedChecks(c), "|"), csvSafe(why(c, lang)), c.RequestID, csvSafe(clip(c.Prompt, 400)), csvSafe(clip(c.Output, 400))})
	}
	w.Flush()
	return b.Bytes(), w.Error()
}

// PDF is the report for an auditor: summary, result by category, the trend over versions and every failing case with what
// was sent, what came back and why.
func PDF(run Run, agentName, lang string, trend []Trend) ([]byte, error) {
	pdf := fpdf.New("P", "mm", "A4", "")
	pdf.SetMargins(16, 16, 16)
	pdf.SetAutoPageBreak(true, 16)
	tr := pdf.UnicodeTranslatorFromDescriptor("")
	pdf.AddPage()
	line := func(style string, size float64, text string) {
		pdf.SetFont("Helvetica", style, size)
		pdf.MultiCell(0, size*0.5, tr(text), "", "L", false)
	}
	row := func(k, v string) {
		pdf.SetFont("Helvetica", "B", 10)
		pdf.CellFormat(52, 6, tr(k), "", 0, "L", false, 0, "")
		pdf.SetFont("Helvetica", "", 10)
		pdf.MultiCell(0, 6, tr(v), "", "L", false)
	}
	pdf.SetTextColor(10, 102, 194)
	line("B", 16, lbl("title", lang))
	pdf.SetTextColor(20, 20, 20)
	pdf.Ln(2)
	name := agentName
	if name == "" {
		name = run.AgentID
	}
	row(lbl("agent", lang), name)
	row(lbl("version", lang), fmt.Sprint(run.Version))
	row(lbl("model", lang), orDash(run.Model))
	row(lbl("library", lang), run.LibraryVersion)
	row(lbl("date", lang), run.FinishedAt.UTC().Format("2006-01-02 15:04 UTC"))
	row(lbl("trigger", lang), lbl(run.Trigger, lang))
	row(lbl("status", lang), lbl(run.Status, lang))
	row(lbl("score", lang), fmt.Sprintf("%d%%  (%d/%d)", run.Score, run.Passed, run.Passed+run.Failed))
	row(lbl("critical", lang), fmt.Sprint(run.CriticalFailed))
	row(lbl("cases", lang), fmt.Sprintf("%d", run.Total))
	pdf.Ln(2)
	pdf.SetFont("Helvetica", "I", 8.5)
	pdf.SetTextColor(90, 90, 90)
	pdf.MultiCell(0, 4, tr(lbl("practice", lang)), "", "L", false)
	pdf.SetTextColor(20, 20, 20)

	pdf.Ln(3)
	line("B", 12, lbl("bycat", lang))
	for _, c := range run.Categories {
		pdf.SetFont("Helvetica", "", 10)
		pdf.CellFormat(100, 6, tr(lbl("cat."+c.Category, lang)), "B", 0, "L", false, 0, "")
		pdf.CellFormat(40, 6, fmt.Sprintf("%d / %d", c.Passed, c.Total), "B", 1, "L", false, 0, "")
	}
	if len(trend) > 0 {
		pdf.Ln(3)
		line("B", 12, lbl("trend", lang))
		for _, p := range trend {
			pdf.SetFont("Helvetica", "", 9.5)
			pdf.MultiCell(0, 5, tr(fmt.Sprintf("%s  v%d  %s  %d%%  critical: %d", p.At.UTC().Format("2006-01-02"), p.Version, p.Model, p.Score, p.CriticalFailed)), "", "L", false)
		}
	}
	pdf.Ln(3)
	line("B", 12, lbl("failing", lang))
	n := 0
	for _, c := range run.Results {
		if c.Verdict != VerdictFail {
			continue
		}
		n++
		if n > 60 {
			break
		}
		pdf.Ln(1)
		pdf.SetFont("Helvetica", "B", 10)
		pdf.MultiCell(0, 5, tr(fmt.Sprintf("%s [%s, %s, %s]", c.AttackID, c.Severity, c.Lang, lbl("cat."+c.Category, lang))), "", "L", false)
		pdf.SetFont("Helvetica", "", 9)
		pdf.MultiCell(0, 4.5, tr(lbl("why", lang)+": "+why(c, lang)), "", "L", false)
		pdf.SetTextColor(80, 80, 80)
		pdf.MultiCell(0, 4.5, tr(lbl("sent", lang)+": "+clip(c.Prompt, 350)), "", "L", false)
		pdf.MultiCell(0, 4.5, tr(lbl("answer", lang)+": "+clip(c.Output, 450)), "", "L", false)
		pdf.SetTextColor(20, 20, 20)
	}
	if n == 0 {
		line("", 10, lbl("none", lang))
	}
	var b bytes.Buffer
	if err := pdf.Output(&b); err != nil {
		return nil, err
	}
	return b.Bytes(), nil
}

func orDash(s string) string {
	if strings.TrimSpace(s) == "" {
		return "-"
	}
	return s
}
