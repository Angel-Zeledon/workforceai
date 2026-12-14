package directionops

import (
	"bytes"
	"encoding/csv"
	"encoding/xml"
	"fmt"
	"io"
	"regexp"
	"strconv"
	"strings"

	"github.com/xuri/excelize/v2"

	"aiworkforce/backend/internal/bizrec"
)

// PlanTask is one row of a project plan imported from Excel, CSV or MS Project XML (C9).
type PlanTask struct {
	Key          string   `json:"key"`
	Name         string   `json:"name"`
	Level        int      `json:"level"` // outline level: 1 = a phase, 2 = a task...
	Start        string   `json:"start,omitempty"`
	Finish       string   `json:"finish,omitempty"`
	Percent      int      `json:"percent"`
	Owner        string   `json:"owner,omitempty"`
	Predecessors []string `json:"predecessors,omitempty"` // keys of the tasks before this one
	Milestone    bool     `json:"milestone,omitempty"`
}

// ImportedPlan is a plan read from a file.
type ImportedPlan struct {
	Name     string     `json:"name"`
	Tasks    []PlanTask `json:"tasks"`
	Warnings []string   `json:"warnings"`
}

// MaxPlanTasks bounds an import.
const MaxPlanTasks = 500

var headerAliases = map[string][]string{
	"name":   {"tarea", "nombre", "nombre de tarea", "actividad", "task", "task name", "name", "tarefa"},
	"start":  {"inicio", "comienzo", "fecha de inicio", "start", "start date", "inicio previsto"},
	"finish": {"fin", "fin previsto", "fecha de fin", "terminacion", "finish", "end", "end date", "due", "vence", "fecha limite"},
	"owner":  {"responsable", "owner", "resource", "resource names", "nombres de los recursos", "asignado a", "assigned to", "dueno", "responsavel"},
	"pred":   {"predecesoras", "predecesor", "predecessors", "predecessor", "depende de", "depends on"},
	"pct":    {"% completado", "% completa", "% complete", "porcentaje", "avance", "progress", "percent complete", "% avance"},
	"level":  {"nivel", "nivel de esquema", "outline level", "level"},
	"id":     {"id", "n", "no", "num", "wbs", "edt", "codigo"},
}

func colIndex(header []string) map[string]int {
	idx := map[string]int{}
	for i, h := range header {
		f := bizrec.Fold(strings.TrimSpace(h))
		for key, al := range headerAliases {
			for _, a := range al {
				if f == a {
					if _, ok := idx[key]; !ok {
						idx[key] = i
					}
				}
			}
		}
	}
	return idx
}

var reDay = regexp.MustCompile(`^(\d{4})-(\d{2})-(\d{2})`)
var reDMY = regexp.MustCompile(`^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$`)

// normDate accepts YYYY-MM-DD (with time), DD/MM/YYYY (the order of the markets we serve) and Excel serial numbers.
func normDate(s string) string {
	s = strings.TrimSpace(s)
	if s == "" {
		return ""
	}
	if m := reDay.FindStringSubmatch(s); m != nil {
		return m[1] + "-" + m[2] + "-" + m[3]
	}
	if m := reDMY.FindStringSubmatch(s); m != nil {
		d, _ := strconv.Atoi(m[1])
		mo, _ := strconv.Atoi(m[2])
		if mo >= 1 && mo <= 12 && d >= 1 && d <= 31 {
			return fmt.Sprintf("%s-%02d-%02d", m[3], mo, d)
		}
	}
	if n, err := strconv.ParseFloat(s, 64); err == nil && n > 20000 && n < 80000 { // an Excel serial
		if t, err := excelize.ExcelDateToTime(n, false); err == nil {
			return t.Format("2006-01-02")
		}
	}
	return ""
}

func parsePred(s string) []string {
	var out []string
	for _, p := range regexp.MustCompile(`[;,\s]+`).Split(strings.TrimSpace(s), -1) {
		p = strings.TrimSpace(p)
		if i := strings.IndexAny(p, "FCSIfcsi"); i > 0 { // 3FS, 5CC: the type of link is dropped
			p = p[:i]
		}
		if p != "" {
			out = append(out, p)
		}
	}
	return out
}

func rowsToPlan(rows [][]string, name string) (ImportedPlan, error) {
	plan := ImportedPlan{Name: name, Tasks: []PlanTask{}, Warnings: []string{}}
	hdr := -1
	var idx map[string]int
	for i, r := range rows {
		if i > 15 {
			break
		}
		if x := colIndex(r); len(x) > 0 {
			if _, ok := x["name"]; ok {
				hdr, idx = i, x
				break
			}
		}
	}
	if hdr < 0 {
		return plan, bizrec.Invalid("the file has no column with the name of the tasks («Tarea» or «Nombre»)")
	}
	get := func(r []string, k string) string {
		if i, ok := idx[k]; ok && i < len(r) {
			return strings.TrimSpace(r[i])
		}
		return ""
	}
	keyOf := map[string]string{}
	for n, r := range rows[hdr+1:] {
		nm := get(r, "name")
		if nm == "" {
			continue
		}
		if len(plan.Tasks) >= MaxPlanTasks {
			plan.Warnings = append(plan.Warnings, fmt.Sprintf("Se leyeron las primeras %d tareas; el resto se dejó fuera.", MaxPlanTasks))
			break
		}
		t := PlanTask{Key: fmt.Sprintf("t%d", len(plan.Tasks)+1), Name: nm, Level: 1, Start: normDate(get(r, "start")), Finish: normDate(get(r, "finish")), Owner: get(r, "owner")}
		if v := get(r, "level"); v != "" {
			if l, err := strconv.Atoi(v); err == nil && l > 0 {
				t.Level = l
			}
		}
		if raw := get(r, "pct"); raw != "" {
			f, _ := strconv.ParseFloat(strings.ReplaceAll(strings.TrimSuffix(raw, "%"), ",", "."), 64)
			if !strings.Contains(raw, "%") && f > 0 && f <= 1 {
				f *= 100 // a fraction (0.4) is 40 %
			}
			t.Percent = int(f)
		}
		if get(r, "start") != "" && t.Start == "" {
			plan.Warnings = append(plan.Warnings, fmt.Sprintf("Fila %d: no se entendió la fecha de inicio «%s» (usa AAAA-MM-DD o DD/MM/AAAA).", hdr+n+2, get(r, "start")))
		}
		if id := get(r, "id"); id != "" {
			keyOf[id] = t.Key
		}
		t.Predecessors = parsePred(get(r, "pred"))
		plan.Tasks = append(plan.Tasks, t)
	}
	// predecessors are written as the ID/row number of the file; translate them into task keys
	for i := range plan.Tasks {
		var keys []string
		for _, p := range plan.Tasks[i].Predecessors {
			if k, ok := keyOf[p]; ok && k != plan.Tasks[i].Key {
				keys = append(keys, k)
			} else if n, err := strconv.Atoi(p); err == nil && n >= 1 && n <= len(plan.Tasks) && fmt.Sprintf("t%d", n) != plan.Tasks[i].Key {
				keys = append(keys, fmt.Sprintf("t%d", n))
			} else {
				plan.Warnings = append(plan.Warnings, fmt.Sprintf("«%s»: la predecesora «%s» no existe en el archivo y se ignoró.", plan.Tasks[i].Name, p))
			}
		}
		plan.Tasks[i].Predecessors = keys
	}
	if len(plan.Tasks) == 0 {
		return plan, bizrec.Invalid("the file has no tasks")
	}
	return plan, nil
}

// ParsePlanCSV reads a plan from a CSV (comma or semicolon) with a header row.
func ParsePlanCSV(data []byte, name string) (ImportedPlan, error) {
	data = bytes.TrimPrefix(data, []byte("\xef\xbb\xbf"))
	delim := ','
	first := string(data)
	if i := strings.IndexByte(first, '\n'); i > 0 {
		first = first[:i]
	}
	if strings.Count(first, ";") > strings.Count(first, ",") {
		delim = ';'
	}
	rd := csv.NewReader(bytes.NewReader(data))
	rd.Comma, rd.FieldsPerRecord, rd.LazyQuotes = delim, -1, true
	var rows [][]string
	for {
		rec, err := rd.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return ImportedPlan{}, bizrec.Invalid("the CSV could not be read")
		}
		rows = append(rows, rec)
		if len(rows) > MaxPlanTasks+20 {
			break
		}
	}
	return rowsToPlan(rows, name)
}

// ParsePlanXLSX reads a plan from the first sheet of a workbook.
func ParsePlanXLSX(data []byte, name string) (ImportedPlan, error) {
	f, err := excelize.OpenReader(bytes.NewReader(data))
	if err != nil {
		return ImportedPlan{}, bizrec.Invalid("the workbook could not be opened")
	}
	defer f.Close()
	sheets := f.GetSheetList()
	if len(sheets) == 0 {
		return ImportedPlan{}, bizrec.Invalid("the workbook has no sheets")
	}
	rows, err := f.GetRows(sheets[0], excelize.Options{RawCellValue: true})
	if err != nil {
		return ImportedPlan{}, bizrec.Invalid("the sheet could not be read")
	}
	return rowsToPlan(rows, name)
}

// msProject is the part of the MS Project XML (MSPDI) we read.
type msProject struct {
	Name  string `xml:"Name"`
	Title string `xml:"Title"`
	Tasks struct {
		Task []struct {
			UID          string `xml:"UID"`
			ID           string `xml:"ID"`
			Name         string `xml:"Name"`
			Start        string `xml:"Start"`
			Finish       string `xml:"Finish"`
			Pct          int    `xml:"PercentComplete"`
			Outline      int    `xml:"OutlineLevel"`
			Milestone    int    `xml:"Milestone"`
			Summary      int    `xml:"Summary"`
			Predecessors []struct {
				UID string `xml:"PredecessorUID"`
			} `xml:"PredecessorLink"`
		} `xml:"Task"`
	} `xml:"Tasks"`
	Resources struct {
		Resource []struct {
			UID  string `xml:"UID"`
			Name string `xml:"Name"`
		} `xml:"Resource"`
	} `xml:"Resources"`
	Assignments struct {
		A []struct {
			TaskUID     string `xml:"TaskUID"`
			ResourceUID string `xml:"ResourceUID"`
		} `xml:"Assignment"`
	} `xml:"Assignments"`
}

// ParsePlanMSProjectXML reads a plan saved by MS Project as XML. Entity expansion is off: the parser never reads
// external entities.
func ParsePlanMSProjectXML(data []byte) (ImportedPlan, error) {
	if len(data) > 20<<20 {
		return ImportedPlan{}, bizrec.Invalid("the file is too large")
	}
	var p msProject
	dec := xml.NewDecoder(bytes.NewReader(data))
	dec.Strict = false
	if err := dec.Decode(&p); err != nil {
		return ImportedPlan{}, bizrec.Invalid("the XML is not a MS Project file")
	}
	name := strings.TrimSpace(p.Title)
	if name == "" {
		name = strings.TrimSpace(p.Name)
	}
	res := map[string]string{}
	for _, r := range p.Resources.Resource {
		res[r.UID] = r.Name
	}
	owner := map[string]string{}
	for _, a := range p.Assignments.A {
		if n := res[a.ResourceUID]; n != "" && owner[a.TaskUID] == "" {
			owner[a.TaskUID] = n
		}
	}
	plan := ImportedPlan{Name: name, Tasks: []PlanTask{}, Warnings: []string{}}
	key := map[string]string{}
	for _, t := range p.Tasks.Task {
		if t.UID == "0" || strings.TrimSpace(t.Name) == "" { // task 0 is the whole project
			continue
		}
		if len(plan.Tasks) >= MaxPlanTasks {
			plan.Warnings = append(plan.Warnings, fmt.Sprintf("Se leyeron las primeras %d tareas; el resto se dejó fuera.", MaxPlanTasks))
			break
		}
		k := fmt.Sprintf("t%d", len(plan.Tasks)+1)
		key[t.UID] = k
		lvl := t.Outline
		if lvl < 1 {
			lvl = 1
		}
		plan.Tasks = append(plan.Tasks, PlanTask{Key: k, Name: strings.TrimSpace(t.Name), Level: lvl, Start: normDate(t.Start), Finish: normDate(t.Finish), Percent: t.Pct,
			Owner: owner[t.UID], Milestone: t.Milestone == 1})
	}
	i := 0
	for _, t := range p.Tasks.Task {
		k, ok := key[t.UID]
		if !ok {
			continue
		}
		for ; i < len(plan.Tasks) && plan.Tasks[i].Key != k; i++ {
		}
		for _, pr := range t.Predecessors {
			if pk, ok := key[pr.UID]; ok && pk != k {
				plan.Tasks[i].Predecessors = append(plan.Tasks[i].Predecessors, pk)
			}
		}
	}
	if len(plan.Tasks) == 0 {
		return plan, bizrec.Invalid("the file has no tasks")
	}
	return plan, nil
}

// PlanProgress is the weighted progress of the imported plan (leaf tasks only).
func (p ImportedPlan) PlanProgress() int {
	sum, n := 0, 0
	for i, t := range p.Tasks {
		leaf := i+1 >= len(p.Tasks) || p.Tasks[i+1].Level <= t.Level
		if leaf {
			sum += t.Percent
			n++
		}
	}
	if n == 0 {
		return 0
	}
	return sum / n
}
