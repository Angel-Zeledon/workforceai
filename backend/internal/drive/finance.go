package drive

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"path"
	"strings"

	"aiworkforce/backend/internal/bankstmt"
	"aiworkforce/backend/internal/finreport"
	"aiworkforce/backend/internal/officedoc"
)

// fs.finance_report: deterministic finance work on the person's own files (internal/finreport). The agent names the
// files and the kind of report; the BACKEND reads them, computes everything in code (CFDI register, reconciliation,
// journal entries in import layouts, contabilidad electrónica pre-check) and writes the result into the drive, with the same
// zones and approvals as every write. Sources are checked like fs.read: a file of another office, or outside what the
// person can see, is refused. Nothing is sent or posted anywhere.

// ActFinanceReport is the fs action.
const ActFinanceReport = "finance_report"

const maxFinanceSourceBytes = 128 << 20

// FinMappings (optional) remembers the column mapping per bank account (the store lives in internal/infrastructure).
type FinMappings interface {
	Get(ctx context.Context, org, office, account, role string) (bankstmt.Mapping, bool)
	Put(ctx context.Context, org, office, account, role, by string, m bankstmt.Mapping) error
}

type finPlan struct {
	office string
	out    finreport.Output
	names  []string // drive path of each output file, in order
}

func finSourceList(args map[string]any) ([]finreport.Source, []string, error) {
	raw, ok := args["sources"].([]any)
	if !ok || len(raw) == 0 {
		return nil, nil, fmt.Errorf("sources must be a list of files: paths or {path, role}")
	}
	var srcs []finreport.Source
	var paths []string
	for _, x := range raw {
		switch v := x.(type) {
		case string:
			srcs = append(srcs, finreport.Source{Name: path.Base(v)})
			paths = append(paths, v)
		case map[string]any:
			p, _ := v["path"].(string)
			role, _ := v["role"].(string)
			if p == "" {
				return nil, nil, fmt.Errorf("every source needs a path")
			}
			srcs = append(srcs, finreport.Source{Name: path.Base(p), Role: strings.ToLower(strings.TrimSpace(role))})
			paths = append(paths, p)
		default:
			return nil, nil, fmt.Errorf("sources must be a list of files: paths or {path, role}")
		}
	}
	if len(srcs) > finreport.MaxSources {
		return nil, nil, fmt.Errorf("too many sources (maximum %d): put them in a ZIP", finreport.MaxSources)
	}
	return srcs, paths, nil
}

func (a *AgentFS) planFinanceReport(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	kind := strings.ToLower(argStr(args, "kind"))
	known := false
	for _, k := range finreport.Kinds {
		known = known || k == kind
	}
	if !known {
		return deny("invalid_args", "kind must be one of "+strings.Join(finreport.Kinds, ", "))
	}
	p := argStr(args, "path")
	folder, name, err := SplitFile(p)
	if err != nil {
		return deny("path_invalid", err.(*Error).Msg)
	}
	if _, err := CleanName(name); err != nil {
		return deny("name_invalid", err.(*Error).Msg)
	}
	wantExt := "xlsx"
	if kind == finreport.KindPolizas && strings.ToLower(argStr(args, "format")) != "contpaqi" {
		wantExt = "csv"
	}
	if officedoc.FormatOfName(name) != wantExt {
		return deny("unsupported_type", fmt.Sprintf("finance_report %s writes a .%s file: the path must end in .%s", kind, wantExt, wantExt))
	}
	out := folder + "/" + name
	pl := Plan{Path: out, Reversibility: "versioned", Risk: "medium"}
	srcs, paths, err := finSourceList(args)
	if err != nil {
		pl.docErr = err.Error()
		return pl
	}
	// every source is read under the same rules as fs.read; a folder stands for the files directly inside it (the month's
	// XML invoices in one folder: the drive does not store ZIP files, a ZIP goes through the upload of the app)
	var all []finreport.Source
	for i, sp := range paths {
		f, ferr := a.Svc.FileByPath(ctx, sp)
		if ferr != nil {
			lst, lerr := a.Svc.List(ctx, sp)
			if lerr != nil {
				return planErr(ferr)
			}
			cp := lst.Folder.Path
			switch z := a.zoneAll(ctx, org, sc, cp); {
			case z == ZonePersonDenied:
				return personDeny()
			case z == ZonePositionOut:
				return outsideDeny("no such folder")
			case !canRead(z):
				return deny("not_granted", "the folder "+cp+" is outside the areas you can read; tell the person and offer to give you access to it (or to ask for it)")
			}
			n := 0
			for _, lf := range lst.Files {
				if z := a.zoneAll(ctx, org, sc, lf.Path); !canRead(z) || lf.DeletedAt != nil {
					continue
				}
				b, d := a.finRead(ctx, lf)
				if d != nil {
					return *d
				}
				all = append(all, finreport.Source{Name: lf.Name, Role: srcs[i].Role, Data: b})
				n++
				if len(all) > finreport.MaxSources {
					return deny("invalid_args", fmt.Sprintf("the folder %s has more than %d files: split it by month", cp, finreport.MaxSources))
				}
			}
			if n == 0 {
				return deny("invalid_args", "the folder "+cp+" has no files you can read")
			}
			continue
		}
		z := a.zoneAll(ctx, org, sc, f.Path)
		switch {
		case f.DeletedAt == nil && z == ZonePersonDenied:
			return personDeny()
		case f.DeletedAt == nil && z == ZonePositionOut:
			return outsideDeny("no such file")
		case f.DeletedAt != nil || !canRead(z):
			return deny("not_granted", "the file "+f.Path+" is outside the areas you can read; tell the person and offer to give you access to its folder (or to ask for it)")
		}
		b, d := a.finRead(ctx, f)
		if d != nil {
			return *d
		}
		srcs[i].Data = b
		all = append(all, srcs[i])
	}
	srcs = all
	req := finreport.Request{Kind: kind, Sources: srcs, Args: args, Mappings: map[string]bankstmt.Mapping{}}
	account := strings.TrimSpace(argStr(args, "account"))
	if raw, ok := args["mappings"].(map[string]any); ok {
		for role, v := range raw {
			b, _ := json.Marshal(v)
			var m bankstmt.Mapping
			if json.Unmarshal(b, &m) != nil || len(m.Cols) == 0 {
				pl.docErr = "mappings." + role + " must be {header_row, cols: {date, amount | debit+credit, description...: column number from 0}, date_order?, decimal?, invert_sign?}"
				return pl
			}
			req.Mappings[role] = m
		}
	} else if a.FinMappings != nil && account != "" {
		for _, role := range []string{"bank", "ledger"} {
			if m, ok := a.FinMappings.Get(ctx, org, sc.officeID, account, role); ok {
				req.Mappings[role] = m
			}
		}
	}
	res, err := finreport.Build(req)
	if err != nil {
		var nm *finreport.NeedsMappingError
		if errors.As(err, &nm) {
			head := strings.Join(nm.Guess.Headers, " | ")
			if head == "" && len(nm.Guess.Preview) > 0 {
				head = strings.Join(nm.Guess.Preview[0], " | ")
			}
			return deny("needs_mapping", fmt.Sprintf("the columns of the %q file were not recognized (first rows: %s). Ask the person which column is the date, the amount (or debits and credits) and the description, then call again with mappings.%s = {header_row, cols:{date, amount|debit+credit, description, reference?, balance?}} (column numbers from 0)", nm.Role, head, nm.Role))
		}
		pl.docErr = err.Error()
		return pl
	}
	if len(res.Files) == 0 {
		pl.docErr = "the report produced no file"
		return pl
	}
	ext := path.Ext(name)
	base := strings.TrimSuffix(name, ext)
	total := 0
	fp := &finPlan{out: res, office: sc.officeID}
	// «Mi plantilla»: when the department keeps its own Excel for this deliverable, the reconciliation comes out in it
	// (the first file is replaced by the filled copy); without one, the standard workbook is delivered.
	if res.Recon != nil && a.Templates != nil && len(res.Files) > 0 {
		sel, explicit := strings.TrimSpace(argStr(args, "template")), true
		if sel == "" {
			sel, explicit = "conciliacion", false
		}
		vals, tabs := res.Recon.Tables()
		fill, ferr := a.Templates.Fill(ctx, org, sc.officeID, sc.person, sel, vals, tabs)
		switch {
		case ferr == nil && !fill.HasErrors && strings.EqualFold(fill.Ext, ".xlsx"):
			res.Files[0].Data = fill.Data
			res.Summary += fmt.Sprintf(" Entregado en tu plantilla «%s» (versión %d).", fill.Template, fill.Version)
			fp.out = res
		case explicit && ferr != nil:
			pl.docErr = ferr.Error()
			return pl
		case explicit && fill.HasErrors:
			pl.docErr = "the template was not filled; correct this and call again:\n" + fill.Report
			return pl
		}
	}
	for i, f := range res.Files {
		n := name
		if i > 0 {
			n = fmt.Sprintf("%s-%d%s", base, i+1, ext)
		}
		fp.names = append(fp.names, folder+"/"+n)
		total += len(f.Data)
		if int64(len(f.Data)) > a.Svc.cfg.Limits.MaxFileBytes {
			return deny("file_too_large", fmt.Sprintf("the file exceeds the limit of %d MB", a.Svc.cfg.Limits.MaxFileBytes>>20))
		}
	}
	pl.fin, pl.Bytes = fp, total
	pl.note = res.Summary
	pl.noteData = res.Data
	if z := a.zoneAll(ctx, org, sc, out); z == ZonePersonDenied {
		return personDeny()
	} else if z == ZoneSharedIn {
		return sharedInDeny()
	} else if sc.otherOfficeRefused(z) {
		return otherOfficeDeny()
	} else if sc.writeRefused(z) {
		return deny(denyCustomerIsolation, "this task works for one customer: write only in that customer's folders or your desk for it")
	} else if !autoWrite(z) {
		pl.Approval, pl.Flags = true, []string{"outside_scope"}
		if z == ZoneOtherDesk {
			pl.Flags = append(pl.Flags, "other_agent_desk")
		}
	}
	return pl
}

func (a *AgentFS) runFinanceReport(ctx context.Context, me Principal, pl Plan, args map[string]any) RunResult {
	if pl.docErr != "" {
		return RunResult{Code: "invalid_args", Summary: "invalid_args: " + pl.docErr}
	}
	if pl.fin == nil {
		return RunResult{Code: "invalid_args", Summary: "invalid_args: nothing to write"}
	}
	var written []map[string]any
	for i, f := range pl.fin.out.Files {
		res, err := a.Svc.Write(ctx, me, WriteInput{Path: pl.fin.names[i], Data: f.Data, Message: argStr(args, "message"), Tags: argTags(args), Source: "agent_tool"})
		if err != nil {
			return failure(err)
		}
		written = append(written, map[string]any{"file_id": res.File.ID, "path": res.File.Path, "version": res.File.CurrentVersion})
	}
	// a mapping the person confirmed (passed explicitly) is remembered for the next file of the same account
	if raw, ok := args["mappings"].(map[string]any); ok && a.FinMappings != nil {
		if account := strings.TrimSpace(argStr(args, "account")); account != "" {
			for role := range raw {
				if m, ok := pl.fin.out.MappingUsed[role]; ok {
					_ = a.FinMappings.Put(ctx, a.Svc.org(ctx), pl.fin.office, account, role, me.ID, m)
				}
			}
		}
	}
	data := map[string]any{"file_id": written[0]["file_id"], "path": written[0]["path"], "version": written[0]["version"], "files": written, "pending_confirmations": pl.fin.out.Pending}
	for k, v := range pl.noteData {
		data[k] = v
	}
	if len(pl.fin.out.Warnings) > 0 {
		w := pl.fin.out.Warnings
		if len(w) > 8 {
			w = w[:8]
		}
		data["warnings"] = w
	}
	return RunResult{OK: true, Summary: fmt.Sprintf("wrote %s (%d file(s)): %s Tell the person these numbers as computed here; never recompute them, and say that suggested matches wait for a person's confirmation", written[0]["path"], len(written), pl.note), Data: data}
}

func (a *AgentFS) finRead(ctx context.Context, f File) ([]byte, *Plan) {
	if f.Size > maxFinanceSourceBytes {
		d := deny("file_too_large", fmt.Sprintf("%s is larger than %d MB", f.Path, maxFinanceSourceBytes>>20))
		return nil, &d
	}
	rc, _, err := a.Svc.Open(ctx, f, 0)
	if err != nil {
		d := planErr(err)
		return nil, &d
	}
	b, rerr := io.ReadAll(io.LimitReader(rc, maxFinanceSourceBytes+1))
	rc.Close()
	if rerr != nil || len(b) > maxFinanceSourceBytes {
		d := deny("file_too_large", fmt.Sprintf("%s could not be read within the %d MB limit", f.Path, maxFinanceSourceBytes>>20))
		return nil, &d
	}
	return b, nil
}
