package drive

import (
	"context"
	"fmt"
	"path"
	"strings"
)

// «Mi plantilla» for agents (internal/doctemplate): the department keeps its model files (its Excel reconciliation, its
// offer letter) and a deliverable of that kind comes out IN that file. Two actions:
//
//	fs.templates      read-only: the templates this agent may use, what each serves and the fields it takes
//	fs.fill_template  path, template, values?, tables?, message?, tags?   fills a copy of the template and writes it
//
// fill_template is a write like write_document: the same zones and approvals (own desk, office folder and assigned
// projects free; anywhere else a human approves), the bytes are built by the backend from the template (never taken from
// the agent), and a fill whose validation report has errors writes nothing and tells the agent what to correct. The
// template is looked up through the agent's OWN department (and the ones above it) and the person it works for: a
// template of another department does not exist for it.

const (
	// ActFillTemplate fills a template and writes the result.
	ActFillTemplate = "fill_template"
	// ActTemplates lists the templates the agent may use.
	ActTemplates = "templates"
)

// TemplateFill is a filled deliverable.
type TemplateFill struct {
	Data       []byte
	Ext        string // ".xlsx"
	Template   string // name
	TemplateID string
	Version    int
	HasErrors  bool   // the report has errors: Data is empty
	Report     string // the validation report, readable
	Warnings   int
}

// TemplateSource is what the drive needs of the templates registry (implemented in cmd/server over internal/doctemplate).
type TemplateSource interface {
	// Fill fills the template named by selector (id, name or kind of deliverable) for an agent of the office working for the
	// person ("" = nobody). An unknown or not usable template is an error whose text the agent can read.
	Fill(ctx context.Context, org, office, person, selector string, values map[string]any, tables map[string][]map[string]any) (TemplateFill, error)
	// Describe is the list the agent reads (fs.templates).
	Describe(ctx context.Context, org, office, person string) string
}

// TermChecker looks for forbidden words (the department's glossary) in what an agent writes; every finding is one line.
type TermChecker interface {
	Check(ctx context.Context, org, office, text string) []string
}

// maxGlossaryCheckBytes bounds the text looked at.
const maxGlossaryCheckBytes = 200_000

// glossaryNote returns " Glosario: ..." with the forbidden words found in text, or "".
func (a *AgentFS) glossaryNote(ctx context.Context, org string, sc scope, text string) string {
	if a.Terms == nil || text == "" {
		return ""
	}
	if len(text) > maxGlossaryCheckBytes {
		text = text[:maxGlossaryCheckBytes]
	}
	found := a.Terms.Check(ctx, org, sc.officeID, text)
	if len(found) == 0 {
		return ""
	}
	if len(found) > 5 {
		found = found[:5]
	}
	return " Glosario del departamento: " + strings.Join(found, " ")
}

// glossaryNoteFor is glossaryNote for a call that has no scope at hand (it works the scope out; any error reads as no note).
func (a *AgentFS) glossaryNoteFor(ctx context.Context, agentID, text string) string {
	if a.Terms == nil || strings.TrimSpace(text) == "" {
		return ""
	}
	sc, err := a.scopeOf(ctx, agentID)
	if err != nil {
		return ""
	}
	return a.glossaryNote(ctx, a.Svc.org(ctx), sc, text)
}

// valuesText is the text the agent put into a template, for the glossary check.
func valuesText(args map[string]any) string {
	var b strings.Builder
	var walk func(v any)
	walk = func(v any) {
		switch x := v.(type) {
		case string:
			b.WriteString(x)
			b.WriteString("\n")
		case map[string]any:
			for _, e := range x {
				walk(e)
			}
		case []any:
			for _, e := range x {
				walk(e)
			}
		}
	}
	walk(args["values"])
	walk(args["tables"])
	return b.String()
}

func mapArg(args map[string]any, k string) map[string]any {
	m, _ := args[k].(map[string]any)
	return m
}

func tablesArg(args map[string]any) map[string][]map[string]any {
	raw := mapArg(args, "tables")
	if raw == nil {
		return nil
	}
	out := map[string][]map[string]any{}
	for name, v := range raw {
		list, ok := v.([]any)
		if !ok {
			continue
		}
		for _, r := range list {
			if row, ok := r.(map[string]any); ok {
				out[name] = append(out[name], row)
			}
		}
	}
	return out
}

func (a *AgentFS) planFillTemplate(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	if a.Templates == nil {
		return deny("templates_unavailable", "this organization has no document templates")
	}
	p := argStr(args, "path")
	folder, name, err := SplitFile(p)
	if err != nil {
		return deny("path_invalid", err.(*Error).Msg)
	}
	c := folder + "/" + name
	if _, err := CleanName(name); err != nil {
		return deny("name_invalid", err.(*Error).Msg)
	}
	if _, ok := TypeOf(name); !ok {
		return deny("unsupported_type", "the path must end in the extension of the template (.xlsx or .docx)")
	}
	if tags := argTags(args); tags != nil {
		if _, err := CleanTags(tags); err != nil {
			return deny("tags_invalid", err.(*Error).Msg)
		}
	}
	sel := strings.TrimSpace(argStr(args, "template"))
	if sel == "" {
		return deny("invalid_args", "template is required: the id, the name or the kind of deliverable (see fs.templates)")
	}
	if z := a.zoneAll(ctx, org, sc, c); z == ZonePersonDenied {
		return personDeny()
	} else if z == ZoneSharedIn {
		return sharedInDeny()
	} else if sc.otherOfficeRefused(z) {
		return otherOfficeDeny()
	}
	pl := Plan{Path: c, Reversibility: "versioned", Risk: "medium"}
	fill, ferr := a.Templates.Fill(ctx, org, sc.officeID, sc.person, sel, mapArg(args, "values"), tablesArg(args))
	if ferr != nil {
		pl.docErr = ferr.Error()
		return pl
	}
	if fill.HasErrors {
		pl.docErr = "the template was not filled; correct this and call again:\n" + fill.Report
		return pl
	}
	if !strings.EqualFold(path.Ext(name), fill.Ext) {
		pl.docErr = fmt.Sprintf("the template «%s» produces %s files: the path must end in %s", fill.Template, fill.Ext, fill.Ext)
		return pl
	}
	if int64(len(fill.Data)) > a.Svc.cfg.Limits.MaxFileBytes {
		return deny("file_too_large", fmt.Sprintf("the file exceeds the limit of %d MB", a.Svc.cfg.Limits.MaxFileBytes>>20))
	}
	pl.data, pl.Bytes = fill.Data, len(fill.Data)
	pl.glossText = valuesText(args)
	pl.note = fmt.Sprintf(" Plantilla «%s» (versión %d).", fill.Template, fill.Version)
	pl.noteData = map[string]any{"template": fill.Template, "template_id": fill.TemplateID, "template_version": fill.Version, "warnings": fill.Warnings, "report": fill.Report}
	if fill.Warnings > 0 {
		pl.note += " Observaciones:\n" + fill.Report
	}
	if z := a.zoneAll(ctx, org, sc, c); sc.writeRefused(z) {
		return deny(denyCustomerIsolation, "this task works for one customer: write only in that customer's folders or your desk for it")
	} else if !autoWrite(z) {
		pl.Approval, pl.Flags = true, []string{"outside_scope"}
		if z == ZoneOtherDesk {
			pl.Flags = append(pl.Flags, "other_agent_desk")
		}
	}
	return pl
}

func (a *AgentFS) runFillTemplate(ctx context.Context, me Principal, pl Plan, args map[string]any) RunResult {
	if pl.docErr != "" {
		return RunResult{Code: "invalid_args", Summary: "invalid_args: " + pl.docErr}
	}
	res, err := a.Svc.Write(ctx, me, WriteInput{Path: pl.Path, Data: pl.data, Message: firstNonEmpty(argStr(args, "message"), "Plantilla: "+fmt.Sprint(pl.noteData["template"])), Tags: argTags(args), Source: "agent_tool"})
	if err != nil {
		return failure(err)
	}
	sum := fmt.Sprintf("wrote %s (version %d, %d bytes) from a template.", res.File.Path, res.File.CurrentVersion, res.File.Size) + pl.note
	data := map[string]any{"file_id": res.File.ID, "path": res.File.Path, "version": res.File.CurrentVersion, "created": res.Created}
	for k, v := range pl.noteData {
		data[k] = v
	}
	return RunResult{OK: true, Summary: sum, Data: data}
}

func (a *AgentFS) runTemplates(ctx context.Context, org string, sc scope) RunResult {
	if a.Templates == nil {
		return RunResult{OK: true, Summary: "no templates", Text: "Esta organización no tiene plantillas de documentos."}
	}
	txt := a.Templates.Describe(ctx, org, sc.officeID, sc.person)
	if strings.TrimSpace(txt) == "" {
		return RunResult{OK: true, Summary: "no templates", Text: "Tu departamento no tiene plantillas de documentos: crea el archivo con write_document."}
	}
	return RunResult{OK: true, Summary: "templates listed", Text: txt, SourceNote: "fs.templates"}
}

func firstNonEmpty(a, b string) string {
	if strings.TrimSpace(a) != "" {
		return a
	}
	return b
}
