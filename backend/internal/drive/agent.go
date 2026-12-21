package drive

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/officedoc"
	"aiworkforce/backend/internal/pdftext"
)

// ProjectRef names a project an agent works on.
type ProjectRef struct {
	ID   string
	Name string
}

// ProjectDirectory tells which projects an agent is assigned to (a launched
// project with at least one node for the agent). Implemented in cmd/server on
// top of the projects store.
type ProjectDirectory interface {
	AgentProjects(ctx context.Context, org, agentID string) ([]ProjectRef, error)
}

// Zone classes of a path, from the point of view of one agent.
const (
	ZoneDesk        = "desk"          // /Agents/<me>/...
	ZoneProject     = "project"       // /Projects/<assigned project>/...
	ZoneShared      = "shared"        // /Shared/...
	ZoneGranted     = "granted"       // a folder a person gave the agent Read on (access.go)
	ZoneOtherDesk   = "other_desk"    // /Agents/<someone else>/...
	ZoneOtherProj   = "other_project" // /Projects/<not assigned>/...
	ZoneClients     = "clients"       // /Clients/...
	ZoneOffice      = "office"        // /Offices/<its office>/... (agent_offices.go): read and write without approval
	ZoneOtherOffice = "other_office"  // /Offices/<another office>/... and /Offices itself
	ZoneSharedIn    = "shared_in"     // a file or folder another office shares with the agent's office (shares.go): read only, never written
	ZoneOutside     = "outside"       // anything else
)

// AgentFS is the policy layer between agents and the drive. It decides, per
// action and path, whether an agent may act freely, needs a human or is
// refused, and it runs the action as the agent (every write is attributed to
// the agent and is versioned, hence reversible).
//
//	read      own desk, own office, assigned projects, /Shared, folders with Read/Edit; anything else (and Ninguno) is refused
//	write     own desk, own office, assigned projects and folders with Edit: no approval. Everything else: approval.
//	move      both ends inside the writable areas: no approval. Otherwise approval.
//	delete    always approval (high risk); it is a soft delete, restorable
//
// Folder access levels (Ninguno / Leer / Editar, inherited downwards) are described in access.go. Inside /Offices the
// agent never goes beyond the person it works for (agent_offices.go).
type AgentFS struct {
	Svc      *Service
	Projects ProjectDirectory
	// Render (optional) is the sandbox render capability (PDF pages and images
	// as pixels, vision.go); nil: images use the Go fallback, PDF pages cannot be seen.
	Render Renderer
	// Vision bounds what a visual read attaches (zero: defaults).
	Vision VisionLimits
	// Chunks (optional) answers fs.search with cited passages (internal/docindex).
	// nil keeps the file-level search over names and extracted text.
	Chunks ChunkSearcher
	// Customers (optional) tells which customer owns which folder (customer_scope.go, B12). A call
	// scoped to a customer without it is refused (fail closed).
	Customers CustomerDirectory
	// Offices (optional) tells the agent's office; nil uses the one plugged into the service (SetAgentOffices).
	// An agent of General, or without either, has no office folder (agent_offices.go).
	Offices AgentOffices
	// LinkBase (optional) is the app's address (UI_BASE_URL): fs.income_statement links each invoice to its folder.
	LinkBase string
	// FinMappings (optional) remembers the column mapping of each bank account (fs.finance_report, finance.go).
	FinMappings FinMappings
	// DeckTemplate (optional) returns the PowerPoint master (.potx or .pptx bytes) the agent's department uploaded;
	// nil means the default master. AgentName (optional) is the name that signs tracked changes and comments.
	DeckTemplate func(ctx context.Context, org, agentID string) []byte
	AgentName    func(ctx context.Context, org, agentID string) string
	// Templates (optional) serves fs.templates and fs.fill_template: the model files of the agent's department (templates.go).
	Templates TemplateSource
	// Terms (optional) is the department's glossary: a forbidden word in what the agent writes is flagged in the result.
	Terms TermChecker
	// AILabel (optional) returns the legend «generated with AI» the company configured for what its agents produce
	// (AI Act art. 50); a presentation an agent builds ends with a slide that carries it. Empty or nil: none.
	AILabel func(ctx context.Context, org string) string
}

// Plan is the verdict about an agent action BEFORE running it (pure: no writes).
type Plan struct {
	// Deny is a stable code when the action is refused outright.
	Deny string
	// DenyMsg is a short English explanation (never user content).
	DenyMsg string
	// Approval is true when a human must approve first.
	Approval bool
	// Flags explain why approval is needed (outside_scope, delete, moves_out_of_scope).
	Flags []string
	// Risk is medium (other writes) or high (delete).
	Risk string
	// Path is the normalized target path.
	Path string
	// Bytes is the size of the content of a write.
	Bytes int
	// Reversibility of the action: versioned | trash.
	Reversibility string
	// data is the built file of a write_document; docErr is why the document
	// could not be built (reported to the agent by Run, which writes nothing).
	data   []byte
	docErr string
	// edit is the decoded fs.edit call (see edit.go).
	edit *editPlan
	// outside is set when the library of the agent's position kept the target out (library.go): the agent is told
	// not_found and Run audits the real reason.
	outside bool
	// note and noteData describe a computed document (fs.income_statement, pnl.go) for the run summary.
	note     string
	noteData map[string]any
	// fin is the computed fs.finance_report (finance.go): the files to write.
	fin *finPlan
	// glossText is the text of a filled template looked at for forbidden words (templates.go).
	glossText string
}

type scope struct {
	agent    string
	projects map[string]bool
	// rules are the folder access rules people set for this agent (drive_grants: none | read | edit).
	rules []Grant
	// customer is the customer the task works for ("" = not scoped); owned maps the folders owned
	// by customers, deepest first (customer_scope.go). Both are empty for an unscoped task.
	customer string
	owned    []ownedPath
	// office is the folder of the agent's office ("" = General or none); person is the person the call works for
	// ("" = nobody: a scheduled or system run); foreign is a requester that is neither (a token, a link...: no office
	// at all). All in agent_offices.go.
	office  string
	person  string
	foreign bool
	// officeID is the id of the agent's office ("" = General or none); sharedIn are the paths other offices share
	// with it (active shares, shares.go).
	officeID string
	sharedIn []string
	// libOn: the agent's position has a library (library.go); lib are its entries inside the agent's base;
	// position/positionName name the position (audit, "Lo que puede consultar").
	libOn        bool
	lib          []LibraryRule
	position     string
	positionName string
}

func (a *AgentFS) scopeOf(ctx context.Context, agentID string) (scope, error) {
	org := a.Svc.org(ctx)
	sc := scope{agent: agentID, projects: map[string]bool{}}
	if a.Projects != nil {
		ps, err := a.Projects.AgentProjects(ctx, org, agentID)
		if err != nil {
			return sc, err
		}
		for _, p := range ps {
			sc.projects[p.ID] = true
		}
	}
	gs, err := a.Svc.cfg.Store.Grants(ctx, org, agentID)
	if err != nil {
		return sc, err
	}
	sc.rules = gs
	if sc.office, sc.officeID, err = a.officeFolderOf(ctx, org, agentID); err != nil {
		return sc, err
	}
	if sc.sharedIn, err = a.Svc.sharedInPaths(ctx, org, sc.officeID); err != nil {
		return sc, err // fail closed
	}
	if err := a.loadLibrary(ctx, org, &sc); err != nil {
		return sc, err // fail closed: an unknown library means nothing readable
	}
	sc.person, sc.foreign = requesterOf(ctx)
	if sc.customer = customerFromCtx(ctx); sc.customer != "" {
		if err := a.loadCustomerScope(ctx, org, &sc); err != nil {
			return sc, err
		}
	}
	return sc, nil
}

// baseZone classifies a normalized path for the agent before any access rule, with the depth of the root of its
// default (0 = no default).
func (a *AgentFS) baseZone(ctx context.Context, org string, sc scope, p string) (string, int) {
	segs, _ := Segments(p)
	if len(segs) == 0 {
		return ZoneOutside, 0
	}
	if a.Svc.isOfficesRoot(ctx, org, segs[0]) { // the store resolves paths without regard to case (people.go)
		if len(segs) >= 2 && sc.office != "" && strings.EqualFold(JoinPath(RootOffices, segs[1]), sc.office) {
			return ZoneOffice, 2
		}
		if len(segs) >= 3 && sc.sharedUnder(p) {
			return ZoneSharedIn, 0
		}
		return ZoneOtherOffice, 0
	}
	switch segs[0] {
	case RootAgents:
		if len(segs) >= 2 && segs[1] == sc.agent {
			return ZoneDesk, 2
		}
		return ZoneOtherDesk, 0
	case RootProjects:
		if len(segs) >= 2 {
			if f, err := a.Svc.cfg.Store.FolderByPath(ctx, org, JoinPath(segs[:2]...)); err == nil && f.RefID != "" && sc.projects[f.RefID] {
				return ZoneProject, 2
			}
		}
		return ZoneOtherProj, 0
	case RootShared:
		return ZoneShared, 1
	case RootClients:
		return ZoneClients, 0
	}
	return ZoneOutside, 0
}

// zone classifies a normalized path for the agent: its default, unless an access rule at least as deep as the
// default's root says otherwise (the agent's own desk is never overridden).
func (a *AgentFS) zone(ctx context.Context, org string, sc scope, p string) string {
	z, depth := a.baseZone(ctx, org, sc, p)
	z, depth = sc.applyPosition(z, depth, p)
	return sc.applyRule(z, depth, p)
}

func (sc scope) applyRule(z string, depth int, p string) string {
	if z == ZoneDesk {
		return z
	}
	g := sc.deepestGrant(p)
	if g == nil || depthOf(g.Path) < depth {
		return z
	}
	switch grantMode(g.Mode) {
	case AccessNone:
		return ZoneDenied
	case AccessEdit:
		return ZoneGrantedEdit
	}
	if z == ZoneSharedIn {
		return z // a Leer rule on something shared for reading changes nothing
	}
	return ZoneGranted
}

// canRead: a zone the agent reads (ZonePositionOut, outside its position's library, is not one).
func canRead(z string) bool {
	return z == ZoneDesk || z == ZoneProject || z == ZoneShared || z == ZoneGranted || z == ZoneGrantedEdit || z == ZoneCustomer || z == ZoneOffice || z == ZoneSharedIn
}

func autoWrite(z string) bool {
	return z == ZoneDesk || z == ZoneProject || z == ZoneGrantedEdit || z == ZoneOffice
}

// zoneAll is the zone every action checks: zone() plus, in a customer-scoped task, the customer isolation of
// customer_scope.go (access rules never open another customer's data there; a Ninguno still closes a folder), and
// inside /Offices the limit of the person the call works for (agent_offices.go).
func (a *AgentFS) zoneAll(ctx context.Context, org string, sc scope, p string) string {
	base, depth := a.baseZone(ctx, org, sc, p)
	z, depth := sc.applyPosition(base, depth, p)
	z = sc.applyRule(z, depth, p)
	switch {
	case sc.customer == "" || z == ZoneDenied || z == ZonePositionOut:
	case base == ZoneOtherOffice && !canRead(z):
		// the customer only narrows: another office the agent cannot read stays closed (writes refused: writeRefused)
	default: // B12: a customer-scoped task never reaches another customer's data
		z = sc.customerZone(base, p)
	}
	return a.personLimit(ctx, org, sc, p, z)
}

// ---- argument helpers ----

func argStr(args map[string]any, k string) string {
	s, _ := args[k].(string)
	return s
}

func argInt(args map[string]any, k string) (int, bool) {
	switch v := args[k].(type) {
	case float64:
		return int(v), v == float64(int(v))
	case int:
		return v, true
	case int64:
		return int(v), true
	case string:
		n, err := strconv.Atoi(strings.TrimSpace(v))
		return n, err == nil
	}
	if n, ok := args[k].(interface{ Int64() (int64, error) }); ok {
		x, err := n.Int64()
		return int(x), err == nil
	}
	return 0, false
}

func argTags(args map[string]any) []string {
	var out []string
	switch v := args["tags"].(type) {
	case []any:
		for _, x := range v {
			if s, ok := x.(string); ok {
				out = append(out, s)
			}
		}
	case []string:
		out = v
	case string:
		for _, t := range strings.Split(v, ",") {
			out = append(out, t)
		}
	default:
		return nil
	}
	if out == nil {
		out = []string{}
	}
	return out
}

func deny(code, msg string) Plan { return Plan{Deny: code, DenyMsg: msg} }

// Actions of the fs tool.
const (
	ActList   = "list"
	ActRead   = "read"
	ActSearch = "search"
	ActWrite  = "write"
	// ActWriteDocument writes a real office document (xlsx, docx, pdf) or a
	// rendered md/csv from a structured document (see internal/officedoc).
	ActWriteDocument = "write_document"
	ActMove          = "move"
	ActDelete        = "delete"
)

// (ActRedline, the contract redline, is in redline.go.)

// IsWriteAction reports whether the action changes the drive.
func IsWriteAction(action string) bool {
	return action == ActWrite || action == ActWriteDocument || action == ActEdit || action == ActMove || action == ActDelete || action == ActIncomeStatement || action == ActRedline || action == ActFillTemplate || action == ActFinanceReport
}

// Plan decides what an action needs. It is pure and is evaluated again at
// execution time (an approved call is re-checked for everything but approval).
func (a *AgentFS) Plan(ctx context.Context, agentID, action string, args map[string]any) Plan {
	action = canonicalAction(action, args)
	org := a.Svc.org(ctx)
	sc, err := a.scopeOf(ctx, agentID)
	if err != nil {
		return deny("drive_unavailable", "folder access could not be determined") // fail closed
	}
	switch action {
	case ActList:
		p := argStr(args, "path")
		if p == "" {
			p = "/"
		}
		c, err := CleanPath(p)
		if err != nil {
			return deny("path_invalid", err.(*Error).Msg)
		}
		if len(strings.Split(strings.Trim(c, "/"), "/")) <= 1 { // "/" and the roots are filtered, not refused
			return Plan{Path: c}
		}
		if z := a.zoneAll(ctx, org, sc, c); z == ZonePersonDenied {
			return personDeny()
		} else if z == ZonePositionOut {
			return Plan{Path: c} // runList shows only the library folders under it
		} else if !canRead(z) {
			return deny("not_granted", "this folder is outside the areas you can read; tell the person and offer to give you access to it (or to ask for it)")
		}
		return Plan{Path: c}
	case ActRead:
		return a.planRead(ctx, org, sc, args)
	case ActSearch:
		if strings.TrimSpace(argStr(args, "query")) == "" {
			return deny("invalid_args", "query is required")
		}
		switch strings.ToLower(argStr(args, "mode")) {
		case "", SearchKeyword, SearchSemantic, SearchHybrid:
		default:
			return deny("invalid_args", "mode must be keyword, semantic or hybrid")
		}
		if p := argStr(args, "path"); p != "" {
			c, err := CleanPath(p)
			if err != nil {
				return deny("path_invalid", err.(*Error).Msg)
			}
			if z := a.zoneAll(ctx, org, sc, c); z == ZonePersonDenied {
				return personDeny()
			} else if z == ZonePositionOut {
				return outsideDeny("no such folder")
			} else if !canRead(z) {
				return deny("not_granted", "this folder is outside the areas you can read; tell the person and offer to give you access to it (or to ask for it)")
			}
		}
		return Plan{}
	case ActRecent:
		if _, ok := recentExts(argStr(args, "kind")); !ok {
			return deny("invalid_args", "kind must be pdf, sheet, doc, image, text, slides, any or a file extension")
		}
		if p := argStr(args, "path"); p != "" {
			c, err := CleanPath(p)
			if err != nil {
				return deny("path_invalid", err.(*Error).Msg)
			}
			if z := a.zoneAll(ctx, org, sc, c); z == ZonePersonDenied {
				return personDeny()
			} else if z == ZonePositionOut {
				return outsideDeny("no such folder")
			} else if !canRead(z) {
				return deny("not_granted", "this folder is outside the areas you can read; tell the person and offer to give you access to it (or to ask for it)")
			}
		}
		return Plan{}
	case ActIncomeStatement:
		return a.planIncomeStatement(ctx, org, sc, args)
	case ActFinanceReport:
		return a.planFinanceReport(ctx, org, sc, args)
	case ActTemplates:
		return Plan{}
	case ActFillTemplate:
		return a.planFillTemplate(ctx, org, sc, args)
	case ActWrite:
		return a.planWrite(ctx, org, sc, args)
	case ActWriteDocument:
		return a.planWriteDocument(ctx, org, sc, args)
	case ActEdit:
		return a.planEdit(ctx, org, sc, args)
	case ActRedline:
		return a.planRedline(ctx, org, sc, args)
	case ActMove:
		return a.planMove(ctx, org, sc, args)
	case ActDelete:
		return a.planDelete(ctx, org, sc, args)
	}
	return deny("unknown_action", "unknown fs action")
}

// targetFile resolves path or file_id to a file.
func (a *AgentFS) targetFile(ctx context.Context, args map[string]any, key string) (File, error) {
	if id := argStr(args, "file_id"); id != "" {
		return a.Svc.GetFile(ctx, id)
	}
	p := argStr(args, key)
	if p == "" {
		return File{}, invalid("invalid_args", "path or file_id is required")
	}
	return a.Svc.FileByPath(ctx, p)
}

func (a *AgentFS) planRead(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	f, err := a.targetFile(ctx, args, "path")
	if err != nil {
		return planErr(err)
	}
	z := a.zoneAll(ctx, org, sc, f.Path)
	if f.DeletedAt == nil && z == ZonePersonDenied {
		return personDeny()
	}
	if f.DeletedAt == nil && z == ZonePositionOut {
		return outsideDeny("no such file")
	}
	if f.DeletedAt != nil || !canRead(z) {
		return deny("not_granted", "this file is outside the areas you can read; tell the person and offer to give you access to its folder (or to ask for it)")
	}
	return Plan{Path: f.Path}
}

func planErr(err error) Plan {
	var e *Error
	if errors.As(err, &e) {
		if errors.Is(err, domain.ErrNotFound) {
			return deny("not_found", "no such file")
		}
		return deny(e.Code, e.Msg)
	}
	if errors.Is(err, domain.ErrNotFound) {
		return deny("not_found", "no such file")
	}
	return deny("drive_unavailable", "the drive could not be read")
}

func (a *AgentFS) planWrite(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	p := argStr(args, "path")
	folder, name, err := SplitFile(p)
	if err != nil {
		return deny("path_invalid", err.(*Error).Msg)
	}
	c := folder + "/" + name
	if _, err := CleanName(name); err != nil {
		return deny("name_invalid", err.(*Error).Msg)
	}
	if !IsTextName(name) {
		return deny("unsupported_type", "write takes text files only (md, txt, csv, json, code); for xlsx, docx or pdf use write_document with a structured document")
	}
	content, ok := args["content"].(string)
	if !ok || content == "" {
		return deny("invalid_args", "content is required")
	}
	lim := a.Svc.cfg.Limits
	if int64(len(content)) > lim.MaxFileBytes {
		return deny("file_too_large", fmt.Sprintf("the file exceeds the limit of %d MB", lim.MaxFileBytes>>20))
	}
	if !utf8.ValidString(content) || strings.ContainsRune(content, 0) {
		return deny("content_mismatch", "content must be valid text")
	}
	if tags := argTags(args); tags != nil {
		if _, err := CleanTags(tags); err != nil {
			return deny("tags_invalid", err.(*Error).Msg)
		}
	}
	pl := Plan{Path: c, Bytes: len(content), Reversibility: "versioned", Risk: "medium"}
	if z := a.zoneAll(ctx, org, sc, c); z == ZonePersonDenied {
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

// canonicalAction routes a write that carries a structured "document" to
// write_document, so a model that puts the document on fs.write still works.
func canonicalAction(action string, args map[string]any) string {
	if action == ActWrite {
		if d, ok := args["document"]; ok && d != nil {
			return ActWriteDocument
		}
	}
	return action
}

// planWriteDocument is planWrite for a structured document: the same zones and
// approvals (desk and assigned projects free, anything else asks a human), but
// the bytes are built by the backend from the model, never taken from the agent.
func (a *AgentFS) planWriteDocument(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	p := argStr(args, "path")
	folder, name, err := SplitFile(p)
	if err != nil {
		return deny("path_invalid", err.(*Error).Msg)
	}
	c := folder + "/" + name
	if _, err := CleanName(name); err != nil {
		return deny("name_invalid", err.(*Error).Msg)
	}
	format := officedoc.FormatOfName(name)
	if strings.HasSuffix(strings.ToLower(name), ".pptx") {
		format = officedoc.FormatPPTX
	}
	if format == "" {
		return deny("unsupported_type", "write_document makes xlsx, docx, pptx, pdf, md or csv files: the path must end in one of them")
	}
	if tags := argTags(args); tags != nil {
		if _, err := CleanTags(tags); err != nil {
			return deny("tags_invalid", err.(*Error).Msg)
		}
	}
	if z := a.zoneAll(ctx, org, sc, c); z == ZonePersonDenied {
		return personDeny()
	} else if z == ZoneSharedIn {
		return sharedInDeny()
	} else if sc.otherOfficeRefused(z) {
		return otherOfficeDeny()
	}
	pl := Plan{Path: c, Reversibility: "versioned", Risk: "medium"}
	var data []byte
	var perr error
	if format == officedoc.FormatPPTX {
		data, perr = a.buildDeck(ctx, org, sc, args["document"])
	} else {
		var doc officedoc.Doc
		if doc, perr = officedoc.Parse(args["document"]); perr == nil {
			data, perr = officedoc.Build(format, doc)
		}
	}
	if perr != nil {
		pl.docErr = perr.Error()
		var oe *officedoc.Error
		if errors.As(perr, &oe) {
			pl.docErr = oe.Msg
		}
		return pl
	}
	if int64(len(data)) > a.Svc.cfg.Limits.MaxFileBytes {
		return deny("file_too_large", fmt.Sprintf("the file exceeds the limit of %d MB", a.Svc.cfg.Limits.MaxFileBytes>>20))
	}
	pl.data, pl.Bytes = data, len(data)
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

func (a *AgentFS) planMove(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	f, err := a.targetFile(ctx, args, "path")
	if err != nil {
		return planErr(err)
	}
	zs := a.zoneAll(ctx, org, sc, f.Path)
	if f.DeletedAt == nil && zs == ZonePersonDenied {
		return personDeny()
	}
	if f.DeletedAt != nil || !(canRead(zs) || autoWrite(zs)) {
		return deny("not_granted", "this file is outside the areas you can read; tell the person and offer to give you access to its folder (or to ask for it)")
	}
	to := argStr(args, "to")
	folder, name, err := SplitFile(to)
	if err != nil {
		return deny("path_invalid", err.(*Error).Msg)
	}
	if !sameExt(f.Name, name) {
		return deny("extension_change", "the file extension cannot change")
	}
	dest := folder + "/" + name
	pl := Plan{Path: f.Path, Reversibility: "versioned", Risk: "medium"}
	zd := a.zoneAll(ctx, org, sc, dest)
	if zd == ZonePersonDenied {
		return personDeny()
	}
	if zs == ZoneSharedIn || zd == ZoneSharedIn {
		return sharedInDeny()
	}
	if sc.otherOfficeRefused(zd) {
		return otherOfficeDeny()
	}
	if sc.writeRefused(zs) || sc.writeRefused(zd) {
		return deny(denyCustomerIsolation, "this task works for one customer: move only inside that customer's folders")
	}
	if !autoWrite(zs) || !autoWrite(zd) {
		pl.Approval = true
		pl.Flags = []string{"outside_scope"}
		if autoWrite(zs) {
			pl.Flags = []string{"moves_out_of_scope"}
		}
	}
	return pl
}

func (a *AgentFS) planDelete(ctx context.Context, org string, sc scope, args map[string]any) Plan {
	f, err := a.targetFile(ctx, args, "path")
	if err != nil {
		return planErr(err)
	}
	zs := a.zoneAll(ctx, org, sc, f.Path)
	if f.DeletedAt == nil && zs == ZonePersonDenied {
		return personDeny()
	}
	if f.DeletedAt != nil || !(canRead(zs) || autoWrite(zs)) {
		return deny("not_granted", "this file is outside the areas you can read; tell the person and offer to give you access to its folder (or to ask for it)")
	}
	if zs == ZoneSharedIn {
		return sharedInDeny()
	}
	if sc.writeRefused(zs) {
		return deny(denyCustomerIsolation, "this task works for one customer: delete only in that customer's folders")
	}
	pl := Plan{Path: f.Path, Approval: true, Risk: "high", Reversibility: "trash", Flags: []string{"delete"}}
	if !autoWrite(zs) {
		pl.Flags = append(pl.Flags, "outside_scope")
	}
	return pl
}

// ---- run ----

// RunResult is the outcome of an action run as an agent.
type RunResult struct {
	OK      bool
	Code    string // stable failure code when !OK
	Summary string // one short trusted line (no user text)
	// Text is untrusted data (names, snippets, file content) the caller must
	// sanitize and delimit before it reaches a model. Empty for writes.
	Text string
	// SourceNote names the data for the delimiter ("fs.read /path v3").
	SourceNote string
	// AuthoredByOthers is true when the text came from files not written by this agent.
	AuthoredByOthers bool
	Data             map[string]any
	// Images the agent asked to see (fs.read on an image, or view:"image" on a
	// PDF); described in Text, forwarded to the runtime as image parts.
	Images []application.ImagePart
}

func failure(err error) RunResult {
	var e *Error
	switch {
	case IsErr(err, ErrReadOnly):
		return RunResult{Code: "read_only_mode", Summary: "the organization is in read-only mode"}
	case errors.As(err, &e):
		r := RunResult{Code: e.Code, Summary: e.Code + ": " + e.Msg}
		if e.Code == "version_conflict" && e.Current > 0 {
			r.Data = map[string]any{"current_version": e.Current}
		}
		return r
	case errors.Is(err, domain.ErrNotFound):
		return RunResult{Code: "not_found", Summary: "not_found: no such file or folder"}
	}
	return RunResult{Code: "drive_error", Summary: "drive_error: the operation could not be completed"}
}

// IsErr is errors.Is for the exported sentinels.
func IsErr(err, target error) bool { return errors.Is(err, target) }

// Run executes an action as the agent. It re-checks the plan: an approval
// satisfies only "needs approval", never a refusal.
func (a *AgentFS) Run(ctx context.Context, agentID, action string, args map[string]any, approved bool) RunResult {
	action = canonicalAction(action, args)
	pl := a.Plan(ctx, agentID, action, args)
	if pl.outside {
		target := argStr(args, "path")
		if id := argStr(args, "file_id"); target == "" && id != "" {
			if f, err := a.Svc.GetFile(ctx, id); err == nil {
				target = f.Path
			}
		}
		a.auditOutside(ctx, agentID, action, target)
	}
	if pl.Deny != "" {
		return RunResult{Code: pl.Deny, Summary: pl.Deny + ": " + pl.DenyMsg}
	}
	if pl.Approval && !approved {
		return RunResult{Code: "approval_required", Summary: "approval_required: a human must approve this action first"}
	}
	me := AgentP(agentID)
	switch action {
	case ActList:
		return a.runList(ctx, agentID, pl.Path)
	case ActRead:
		return a.runRead(ctx, agentID, args)
	case ActSearch:
		return a.runSearch(ctx, agentID, args)
	case ActRecent:
		return a.runRecent(ctx, agentID, args)
	case ActIncomeStatement:
		return a.runIncomeStatement(ctx, me, pl, args)
	case ActFinanceReport:
		return a.runFinanceReport(ctx, me, pl, args)
	case ActTemplates:
		sc, err := a.scopeOf(ctx, agentID)
		if err != nil {
			return RunResult{Code: "drive_unavailable", Summary: "drive_unavailable: folder access could not be determined"}
		}
		return a.runTemplates(ctx, a.Svc.org(ctx), sc)
	case ActFillTemplate:
		r := a.runFillTemplate(ctx, me, pl, args)
		if r.OK {
			r.Summary += a.glossaryNoteFor(ctx, agentID, pl.glossText)
		}
		return r
	case ActWrite:
		in := WriteInput{Path: pl.Path, Data: []byte(argStr(args, "content")), Message: argStr(args, "message"), Tags: argTags(args), Source: "agent_tool"}
		if n, ok := args["expected_version"]; ok && n != nil {
			v, ok := argInt(args, "expected_version")
			if !ok || v < 0 {
				return RunResult{Code: "invalid_args", Summary: "invalid_args: expected_version must be a non-negative integer"}
			}
			in.Expected = &v
		}
		res, err := a.Svc.Write(ctx, me, in)
		if err != nil {
			return failure(err)
		}
		sum := fmt.Sprintf("wrote %s (version %d, %d bytes)", res.File.Path, res.File.CurrentVersion, res.File.Size)
		if res.Unchanged {
			sum = fmt.Sprintf("%s already has this content (version %d), nothing written", res.File.Path, res.File.CurrentVersion)
		} else {
			sum += a.glossaryNoteFor(ctx, agentID, argStr(args, "content"))
		}
		return RunResult{OK: true, Summary: sum, Data: map[string]any{"file_id": res.File.ID, "path": res.File.Path, "version": res.File.CurrentVersion, "created": res.Created}}
	case ActWriteDocument:
		if pl.docErr != "" {
			return RunResult{Code: "invalid_args", Summary: "invalid_args: " + pl.docErr}
		}
		in := WriteInput{Path: pl.Path, Data: pl.data, Message: argStr(args, "message"), Tags: argTags(args), Source: "agent_tool"}
		res, err := a.Svc.Write(ctx, me, in)
		if err != nil {
			return failure(err)
		}
		sum := fmt.Sprintf("wrote %s (version %d, %d bytes)", res.File.Path, res.File.CurrentVersion, res.File.Size)
		if b, err := json.Marshal(args["document"]); err == nil {
			sum += a.glossaryNoteFor(ctx, agentID, string(b))
		}
		return RunResult{OK: true, Summary: sum, Data: map[string]any{"file_id": res.File.ID, "path": res.File.Path, "version": res.File.CurrentVersion, "created": res.Created}}
	case ActEdit:
		return a.runEdit(ctx, agentID, pl, args)
	case ActRedline:
		return a.runRedline(ctx, agentID, args)
	case ActMove:
		f, err := a.targetFile(ctx, args, "path")
		if err != nil {
			return failure(err)
		}
		nf, err := a.Svc.MoveFile(ctx, me, f.ID, argStr(args, "to"))
		if err != nil {
			return failure(err)
		}
		return RunResult{OK: true, Summary: fmt.Sprintf("moved %s to %s", f.Path, nf.Path), Data: map[string]any{"file_id": nf.ID, "path": nf.Path}}
	case ActDelete:
		f, err := a.targetFile(ctx, args, "path")
		if err != nil {
			return failure(err)
		}
		if err := a.Svc.DeleteFile(ctx, me, f.ID); err != nil {
			return failure(err)
		}
		return RunResult{OK: true, Summary: fmt.Sprintf("moved %s to the trash (restorable)", f.Path), Data: map[string]any{"file_id": f.ID}}
	}
	return RunResult{Code: "unknown_action", Summary: "unknown_action"}
}

func human(n int64) string {
	switch {
	case n >= 1<<20:
		return fmt.Sprintf("%.1f MB", float64(n)/(1<<20))
	case n >= 1<<10:
		return fmt.Sprintf("%.1f KB", float64(n)/(1<<10))
	}
	return fmt.Sprintf("%d B", n)
}

func fileLine(f File) string {
	return fmt.Sprintf("[file] %s | %s | v%d | %s | updated %s by %s:%s", f.Name, human(f.Size), f.CurrentVersion, f.Mime,
		f.UpdatedAt.UTC().Format(time.DateOnly), f.UpdatedBy.Kind, f.UpdatedBy.ID)
}

// readableRoots lists the folder paths the agent can read as search/list roots; "!<path>" entries exclude a subtree
// the agent has Ninguno on (InScope; every store applies them before ranking).
func (a *AgentFS) readableRoots(ctx context.Context, org string, sc scope) []string {
	if sc.customer != "" {
		return a.personRoots(ctx, org, sc, sc.withRules(a.narrowRoots(ctx, org, sc, a.customerRoots(ctx, org, sc))))
	}
	roots := []string{JoinPath(RootAgents, sc.agent), "/" + RootShared}
	if sc.office != "" {
		roots = append(roots, sc.office)
	}
	roots = append(roots, sc.sharedIn...)
	roots = append(roots, a.projectRoots(ctx, org, sc)...)
	return a.personRoots(ctx, org, sc, sc.withRules(a.narrowRoots(ctx, org, sc, roots)))
}

// ReadableRoots lists the folders an agent may read (its desk, /Shared, its office, the
// folders of its projects and the ones a person gave it Read or Edit on, minus
// "!<path>" exclusions for Ninguno): the exact scope of
// fs.search, exported so the long-term memory retrieves files under the same
// rule. An error means "unknown": callers must treat it as nothing readable.
func (a *AgentFS) ReadableRoots(ctx context.Context, agentID string) ([]string, error) {
	sc, err := a.scopeOf(ctx, agentID)
	if err != nil {
		return nil, err
	}
	return a.readableRoots(ctx, a.Svc.org(ctx), sc), nil
}

func (a *AgentFS) runList(ctx context.Context, agentID, p string) RunResult {
	org := a.Svc.org(ctx)
	sc, err := a.scopeOf(ctx, agentID)
	if err != nil {
		return failure(err)
	}
	var b strings.Builder
	// "/" or a root the agent can only partly read (/Agents, /Projects, /Clients):
	// show only what it can reach. A wholly readable root (/Shared) lists its content.
	if p == "/" || strings.Count(p, "/") == 1 && !canRead(a.zone(ctx, org, sc, p)) || a.zoneAll(ctx, org, sc, p) == ZonePositionOut {
		roots := a.readableRoots(ctx, org, sc)
		slices.Sort(roots)
		fmt.Fprintf(&b, "folders you can use under %s:\n", p)
		n := 0
		for _, r := range roots {
			if strings.HasPrefix(r, "!") {
				continue // an exclusion is never named
			}
			if p == "/" || IsUnder(r, p) || IsUnder(p, r) {
				tag := ""
				if sc.customer != "" && r == CustomerDesk(agentID, sc.customer) {
					tag = " (your desk for this customer: write freely)"
				} else if IsUnder(r, JoinPath(RootAgents, agentID)) {
					tag = " (your desk: write freely)"
				} else if z := a.zoneAll(ctx, org, sc, r); z == ZoneProject {
					tag = " (your project: write freely)"
				} else if z == ZoneOffice {
					tag = " (your office: write freely)"
				} else if z == ZoneGrantedEdit {
					tag = " (edit: write freely)"
				} else if r == "/"+RootShared {
					tag = " (shared: read; writes need approval)"
				} else {
					tag = " (read only)"
				}
				fmt.Fprintf(&b, "[dir] %s/%s\n", r, tag)
				n++
			}
		}
		return RunResult{OK: true, Summary: fmt.Sprintf("%d folder(s) reachable", n), Text: b.String(), SourceNote: "fs.list " + p}
	}
	l, err := a.Svc.list(ctx, p)
	if err != nil {
		return failure(err)
	}
	l.Folders, l.Files = admitFiles(a.Svc, ctx, l.Folders, folderKey), admitFiles(a.Svc, ctx, l.Files, fileKey)
	others := false
	for _, f := range l.Folders {
		if z := a.zoneAll(ctx, org, sc, f.Path); !canRead(z) && (sc.customer != "" || z == ZoneDenied || z == ZonePersonDenied || z == ZonePositionOut) {
			continue // B12: never name another customer's folders; never name a folder the agent has Ninguno on
		}
		fmt.Fprintf(&b, "[dir] %s/\n", f.Name)
	}
	for _, f := range l.Files {
		b.WriteString(fileLine(f) + "\n")
		others = others || f.UpdatedBy != AgentP(agentID)
	}
	if len(l.Folders)+len(l.Files) == 0 {
		b.WriteString("(empty)\n")
	}
	return RunResult{OK: true, Summary: fmt.Sprintf("%d folder(s), %d file(s) in %s", len(l.Folders), len(l.Files), l.Folder.Path), Text: b.String(),
		SourceNote: "fs.list " + l.Folder.Path, AuthoredByOthers: others}
}

func (a *AgentFS) runRead(ctx context.Context, agentID string, args map[string]any) RunResult {
	f, err := a.targetFile(ctx, args, "path")
	if err != nil {
		return failure(err)
	}
	if r, ok := a.readVisual(ctx, agentID, f, args); ok { // images and PDF pages as pixels (vision.go)
		return r
	}
	ver, _ := argInt(args, "version")
	off, mx, winNote, ok := a.readWindow(ctx, f, args)
	if !ok {
		return RunResult{Code: "invalid_args", Summary: "invalid_args: page must be a positive integer and range must be \"start-end\" character offsets"}
	}
	var pages []int
	if spec := strings.TrimSpace(argStr(args, "pages")); spec != "" && isPDFName(f.Name) {
		p, err := pdftext.ParsePages(spec, 0)
		if err != nil {
			return RunResult{Code: "invalid_args", Summary: "invalid_args: " + err.(*pdftext.Error).Msg}
		}
		pages = p
	}
	res, err := a.Svc.ReadTextPages(ctx, f, ver, off, mx, pages)
	if err != nil {
		return failure(err)
	}
	var b strings.Builder
	fmt.Fprintf(&b, "path: %s\nversion: %d (current %d)\nmime: %s\nsize: %s\nupdated_by: %s:%s\n", f.Path, res.Version.Version, f.CurrentVersion, f.Mime, human(f.Size), f.UpdatedBy.Kind, f.UpdatedBy.ID)
	if winNote != "" {
		fmt.Fprintf(&b, "window: %s\n", winNote)
	}
	if isPDFName(f.Name) {
		b.WriteString(a.pdfReadLines(res.Info))
	}
	if !res.Info.Extracted {
		if res.Info.Code != "" {
			fmt.Fprintf(&b, "code: %s\n", res.Info.Code)
		}
		fmt.Fprintf(&b, "text: not available (%s)\n", res.Info.Note)
		return RunResult{OK: true, Summary: fmt.Sprintf("%s: text not available", f.Path), Text: b.String(), SourceNote: "fs.read " + f.Path,
			AuthoredByOthers: f.UpdatedBy != AgentP(agentID), Data: map[string]any{"file_id": f.ID, "path": f.Path, "version": res.Version.Version, "sha256": res.Version.SHA256}}
	}
	fmt.Fprintf(&b, "extraction: %s", res.Info.Kind)
	if res.Info.Note != "" {
		fmt.Fprintf(&b, " (%s)", res.Info.Note)
	}
	b.WriteString("\n---\n")
	b.WriteString(res.Text)
	if res.More {
		fmt.Fprintf(&b, "\n[truncated: characters %d-%d shown; call fs.read again with offset=%d for the next part]", res.Offset, res.Offset+res.Returned, res.NextStart)
	}
	return RunResult{OK: true, Summary: fmt.Sprintf("read %s (version %d, %d chars)", f.Path, res.Version.Version, res.Returned), Text: b.String(), SourceNote: "fs.read " + f.Path,
		AuthoredByOthers: f.UpdatedBy != AgentP(agentID), Data: map[string]any{"file_id": f.ID, "path": f.Path, "version": res.Version.Version, "sha256": res.Version.SHA256}}
}

func (a *AgentFS) runSearch(ctx context.Context, agentID string, args map[string]any) RunResult {
	org := a.Svc.org(ctx)
	sc, err := a.scopeOf(ctx, agentID)
	if err != nil {
		return failure(err)
	}
	under := a.readableRoots(ctx, org, sc)
	if p := argStr(args, "path"); p != "" {
		c, _ := CleanPath(p)
		under = scopeUnder(under, c) // never wider than what the agent can read
	}
	if a.Chunks != nil && strings.TrimSpace(argStr(args, "query")) != "" {
		cl, _ := argInt(args, "limit")
		if cl <= 0 || cl > 20 {
			cl = 8
		}
		if rr, ok := a.runChunkSearch(ctx, agentID, args, under, cl); ok {
			return a.withExternal(ctx, args, sc, rr)
		}
	}
	lim, _ := argInt(args, "limit")
	if lim <= 0 || lim > 10 {
		lim = 10
	}
	hits, err := a.Svc.retrieve(ctx, RetrieveQuery{Query: argStr(args, "query"), Under: under, Limit: lim})
	if err != nil {
		return failure(err)
	}
	{ // B12: a foreign customer's folder nested under a readable root stays out; so does an office the person cannot see
		kept := hits[:0]
		for _, h := range hits {
			if canRead(a.zoneAll(ctx, org, sc, h.Path)) {
				kept = append(kept, h)
			}
		}
		hits = admitFiles(a.Svc, ctx, kept, hitKey)
	}
	var b strings.Builder
	others := false
	for _, h := range hits {
		fmt.Fprintf(&b, "%s | v%d | %s\n  %s\n", h.Path, h.Version, human(h.Size), h.Snippet)
		others = others || h.UpdatedBy != AgentP(agentID)
	}
	if len(hits) == 0 {
		b.WriteString("(no matches)\n")
	}
	return a.withExternal(ctx, args, sc, RunResult{OK: true, Summary: fmt.Sprintf("%d match(es)", len(hits)), Text: b.String(), SourceNote: "fs.search", AuthoredByOthers: others})
}

// ProjectFolder returns the folder path of a project, creating it (and the
// agent desk) when asked. Used by the deliverable bridge and the run request.
func (s *Service) ProjectFolder(ctx context.Context, projectID, name string, create bool) (string, error) {
	if !create {
		top, err := s.cfg.Store.FolderByPath(ctx, s.org(ctx), "/"+RootProjects)
		if err != nil {
			return "", nil
		}
		kids, err := s.cfg.Store.ChildFolders(ctx, s.org(ctx), top.ID)
		if err != nil {
			return "", err
		}
		for _, k := range kids {
			if k.RefID == projectID {
				return k.Path, nil
			}
		}
		return "", nil
	}
	f, err := s.EnsureOwnedFolder(ctx, RootProjects, projectID, name)
	return f.Path, err
}

// buildDeck builds a presentation from the model: the department's template when it has one (its layouts and theme
// are reused), the default master otherwise. A picture given by drive path is read only from where the agent can read.
func (a *AgentFS) buildDeck(ctx context.Context, org string, sc scope, raw any) ([]byte, error) {
	deck, err := officedoc.ParseDeck(raw)
	if err != nil {
		return nil, err
	}
	for i := range deck.Slides {
		im := deck.Slides[i].Image
		if im == nil || len(im.Data) > 0 || im.Path == "" {
			continue
		}
		f, ferr := a.Svc.FileByPath(ctx, im.Path)
		if ferr != nil || f.DeletedAt != nil || !canRead(a.zoneAll(ctx, org, sc, f.Path)) || f.Size > officedoc.MaxSlideImage {
			return nil, &officedoc.Error{Code: "invalid_args", Msg: fmt.Sprintf("slide %d: the image %s was not found or is outside the areas you can read", i+1, im.Path)}
		}
		rc, _, oerr := a.Svc.Open(ctx, f, f.CurrentVersion)
		if oerr != nil {
			return nil, &officedoc.Error{Code: "invalid_args", Msg: fmt.Sprintf("slide %d: the image could not be read", i+1)}
		}
		b, rerr := objstore.ReadAllBounded(rc, officedoc.MaxSlideImage)
		rc.Close()
		if rerr != nil {
			return nil, &officedoc.Error{Code: "invalid_args", Msg: fmt.Sprintf("slide %d: the image could not be read", i+1)}
		}
		im.Data = b
	}
	if a.AILabel != nil {
		if l := a.AILabel(ctx, org); l != "" {
			if len(deck.Slides) < officedoc.MaxSlides {
				deck.Slides = append(deck.Slides, officedoc.Slide{Title: "AI", Text: l})
			} else {
				last := &deck.Slides[len(deck.Slides)-1]
				last.Notes = strings.TrimSpace(last.Notes + "\n" + l)
			}
		}
	}
	var tpl []byte
	if a.DeckTemplate != nil {
		tpl = a.DeckTemplate(ctx, org, sc.agent)
	}
	return officedoc.BuildPPTX(deck, tpl)
}
