package drive

import (
	"context"
	"encoding/json"
	"fmt"
	"path"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/officedoc"
)

// fs.redline: the output of a contract review. From a Word contract and a list of issues (clause, risk, deviation,
// suggested text, page) it writes TWO new files and never touches the contract itself:
//   - the contract again, with every suggested change as a tracked change (w:ins / w:del signed with the agent's
//     name) and a comment on each issue, so a lawyer accepts or rejects them in Word or in the app;
//   - an issues table (xlsx): clause, risk, deviation, suggested text, source (clause and page), status.
//
//	args: {path | file_id, issues: [...], output_path?, table_path?}

// ActRedline is the contract redline action of the fs tool.
const ActRedline = "redline"

const maxIssues = 200

// Issue is one finding of a review.
type Issue struct {
	Clause       string `json:"clause"`
	Risk         string `json:"risk"` // alto | medio | bajo (high | medium | low)
	Deviation    string `json:"deviation"`
	Original     string `json:"original_text"`
	Suggested    string `json:"suggested_text"`
	Page         int    `json:"page"`
	PlaybookRule string `json:"playbook_clause"`
	Standard     string `json:"standard_position"`
}

func parseIssues(raw any) ([]Issue, string) {
	var list []any
	switch v := raw.(type) {
	case string:
		if json.Unmarshal([]byte(v), &list) != nil {
			return nil, "issues must be a list"
		}
	case []any:
		list = v
	default:
		return nil, "issues is required: a list of {clause, risk, deviation, original_text, suggested_text, page}"
	}
	if len(list) == 0 || len(list) > maxIssues {
		return nil, fmt.Sprintf("issues must have between 1 and %d items", maxIssues)
	}
	var out []Issue
	for i, x := range list {
		b, _ := json.Marshal(x)
		var is Issue
		if json.Unmarshal(b, &is) != nil {
			return nil, fmt.Sprintf("issue %d is malformed", i+1)
		}
		cap := func(s string, n int) string {
			s = strings.TrimSpace(strings.ToValidUTF8(s, ""))
			if r := []rune(s); len(r) > n {
				return string(r[:n])
			}
			return s
		}
		is.Clause, is.Risk, is.Deviation = cap(is.Clause, 200), strings.ToLower(cap(is.Risk, 20)), cap(is.Deviation, 2000)
		is.Original, is.Suggested, is.PlaybookRule, is.Standard = cap(is.Original, 2000), cap(is.Suggested, 4000), cap(is.PlaybookRule, 200), cap(is.Standard, 2000)
		if is.Clause == "" || is.Deviation == "" {
			return nil, fmt.Sprintf("issue %d needs clause and deviation", i+1)
		}
		if is.Page < 0 || is.Page > 100000 {
			is.Page = 0
		}
		out = append(out, is)
	}
	return out, ""
}

func riskLabel(r string) string {
	switch r {
	case "high", "alto", "alta", "critical", "critico", "crítico":
		return "Alto"
	case "medium", "medio", "media":
		return "Medio"
	case "low", "bajo", "baja":
		return "Bajo"
	}
	return "Sin clasificar"
}

func (is Issue) source() string {
	s := is.Clause
	if is.Page > 0 {
		s += fmt.Sprintf(", p. %d", is.Page)
	}
	return s
}

func redlinePaths(f File, args map[string]any) (out, table string) {
	folder := path.Dir(f.Path)
	base := strings.TrimSuffix(f.Name, path.Ext(f.Name))
	out = argStr(args, "output_path")
	if out == "" {
		out = folder + "/" + base + " - revisión.docx"
	}
	table = argStr(args, "table_path")
	if table == "" {
		table = strings.TrimSuffix(out, path.Ext(out)) + " - tabla de riesgos.xlsx"
	}
	return
}

func (a *AgentFS) planRedline(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	f, err := a.targetFile(ctx, args, "path")
	if err != nil {
		return planErr(err)
	}
	if f.DeletedAt != nil {
		return deny("not_found", "no such file")
	}
	zs := a.zoneAll(ctx, org, sc, f.Path)
	if zs == ZonePersonDenied {
		return personDeny()
	}
	if !canRead(zs) && !autoWrite(zs) {
		return deny("not_granted", "this file is outside the areas you can read")
	}
	if officedoc.EditKind(f.Name) != officedoc.FormatDOCX {
		return deny("unsupported_type", "redline works on Word (.docx) contracts")
	}
	out, table := redlinePaths(f, args)
	pl := Plan{Path: out, Reversibility: "versioned", Risk: "medium"}
	if _, msg := parseIssues(args["issues"]); msg != "" {
		return deny("invalid_args", msg)
	}
	for _, p := range []string{out, table} {
		folder, name, perr := SplitFile(p)
		if perr != nil {
			return deny("path_invalid", perr.(*Error).Msg)
		}
		if _, cerr := CleanName(name); cerr != nil {
			return deny("name_invalid", cerr.(*Error).Msg)
		}
		c := folder + "/" + name
		z := a.zoneAll(ctx, org, sc, c)
		switch {
		case z == ZonePersonDenied:
			return personDeny()
		case z == ZoneSharedIn:
			return sharedInDeny()
		case sc.otherOfficeRefused(z):
			return otherOfficeDeny()
		case sc.writeRefused(z):
			return deny(denyCustomerIsolation, "this task works for one customer: write only in that customer's folders or your desk for it")
		case !autoWrite(z):
			pl.Approval, pl.Flags = true, []string{"outside_scope"}
			if z == ZoneOtherDesk {
				pl.Flags = append(pl.Flags, "other_agent_desk")
			}
		}
	}
	if strings.ToLower(path.Ext(out)) != ".docx" || strings.ToLower(path.Ext(table)) != ".xlsx" {
		return deny("invalid_args", "output_path must end in .docx and table_path in .xlsx")
	}
	return pl
}

func (a *AgentFS) runRedline(ctx context.Context, agentID string, args map[string]any) RunResult {
	me := AgentP(agentID)
	f, err := a.targetFile(ctx, args, "path")
	if err != nil {
		return failure(err)
	}
	if v, ok := argInt(args, "expected_version"); ok && v != f.CurrentVersion {
		e := conflict("version_conflict", "the file is at version %d, not %d: read it again", f.CurrentVersion, v)
		e.Current = f.CurrentVersion
		return failure(e)
	}
	issues, msg := parseIssues(args["issues"])
	if msg != "" {
		return RunResult{Code: "invalid_args", Summary: "invalid_args: " + msg}
	}
	rc, _, err := a.Svc.Open(ctx, f, f.CurrentVersion)
	if err != nil {
		return failure(err)
	}
	data, err := objstore.ReadAllBounded(rc, a.Svc.cfg.Limits.MaxFileBytes)
	rc.Close()
	if err != nil {
		return failure(err)
	}
	opt := officedoc.EditOptions{Author: a.signer(ctx, a.Svc.org(ctx), agentID), TrackedDefault: true}
	cur := data
	status := make([]string, len(issues))
	applied, commented, missed := 0, 0, 0
	try := func(ops []officedoc.Op) bool {
		out, e := officedoc.EditWith(f.Name, cur, ops, opt)
		if e != nil {
			return false
		}
		cur = out
		return true
	}
	for i, is := range issues {
		single := is.Original != "" && !strings.ContainsAny(is.Original, "\r\n") && utf8.RuneCountInString(is.Original) <= officedoc.MaxEditOneRunes
		if !single {
			status[i], missed = "No localizada en el texto: revisar a mano", missed+1
			continue
		}
		note := fmt.Sprintf("[Riesgo %s] %s: %s", riskLabel(is.Risk), is.Clause, is.Deviation)
		if is.Standard != "" {
			note += "\nPosición estándar: " + is.Standard
		}
		if is.PlaybookRule != "" {
			note += "\nRegla del playbook: " + is.PlaybookRule
		}
		note += "\nFuente: " + is.source()
		if !try([]officedoc.Op{{"op": "comment", "on": is.Original, "text": note}}) {
			status[i], missed = "No localizada en el texto: revisar a mano", missed+1
			continue
		}
		if is.Suggested != "" && !strings.ContainsAny(is.Suggested, "\r\n") && try([]officedoc.Op{{"op": "replace", "old": is.Original, "new": is.Suggested, "tracked": true}}) {
			status[i], applied = "Cambio propuesto en el documento", applied+1
		} else {
			status[i], commented = "Solo comentario en el documento", commented+1
		}
	}
	if applied+commented == 0 {
		return RunResult{Code: "edit_not_found", Summary: "edit_not_found: none of the original_text values was found in the contract; quote the exact text of each clause (one paragraph, one line)"}
	}
	outPath, tablePath := redlinePaths(f, args)
	rows := make([][]any, len(issues))
	for i, is := range issues {
		rows[i] = []any{is.Clause, riskLabel(is.Risk), is.Deviation, is.Suggested, is.source(), status[i]}
	}
	doc := officedoc.Doc{Title: "Revisión de " + f.Name, Sheets: []officedoc.Sheet{{Name: "Hallazgos",
		Columns: []officedoc.Column{{Header: "Cláusula"}, {Header: "Riesgo"}, {Header: "Desviación"}, {Header: "Texto sugerido"}, {Header: "Fuente (cláusula y página)"}, {Header: "Estado"}},
		Rows:    rows}}}
	if d, perr := officedoc.Prepare(doc); perr == nil {
		doc = d
	}
	tb, perr := officedoc.Build(officedoc.FormatXLSX, doc)
	if perr != nil {
		return RunResult{Code: "invalid_args", Summary: "invalid_args: the issues table could not be built"}
	}
	if int64(len(cur)) > a.Svc.cfg.Limits.MaxFileBytes {
		return RunResult{Code: "file_too_large", Summary: "file_too_large: the result exceeds the limit"}
	}
	src := fmt.Sprintf("fs.redline of %s v%d", f.Path, f.CurrentVersion)
	res1, err := a.Svc.Write(ctx, me, WriteInput{Path: outPath, Data: cur, Message: "Revisión con cambios controlados", Source: "agent_tool"})
	if err != nil {
		return failure(err)
	}
	res2, err := a.Svc.Write(ctx, me, WriteInput{Path: tablePath, Data: tb, Message: "Tabla de hallazgos", Source: "agent_tool"})
	if err != nil {
		return failure(err)
	}
	sum := fmt.Sprintf("redline of %s: %d change(s) proposed, %d comment-only, %d not located; wrote %s and %s", f.Path, applied, commented, missed, res1.File.Path, res2.File.Path)
	return RunResult{OK: true, Summary: sum, SourceNote: src, Data: map[string]any{
		"file_id": res1.File.ID, "path": res1.File.Path, "version": res1.File.CurrentVersion, "table_path": res2.File.Path, "table_file_id": res2.File.ID,
		"proposed": applied, "comment_only": commented, "not_located": missed, "source_path": f.Path, "source_version": f.CurrentVersion}}
}
