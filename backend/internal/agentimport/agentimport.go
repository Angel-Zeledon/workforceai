// Package agentimport is the migration hook: it reads what another platform lets a company take out (a custom GPT, a Copilot
// Studio agent or a declarative agent manifest of Microsoft 365, a Gemini Gem or any library of prompts in JSON, CSV or
// Markdown) and maps it to the DRAFT of a department's agent (package agentbuilder). It never creates an agent.
//
// The mapping:
//
//	instructions            -> the role prompt of the draft (cleaned and scanned: it is untrusted text)
//	conversation starters   -> guided requests
//	knowledge files         -> a checklist of files somebody uploads to a folder by hand (nothing is fetched)
//	actions / connectors    -> PROPOSED connections for the administrator; they never become a tool of the draft
//	everything else         -> the report of what could not be mapped (built-in browsing, code, topics, models, sharing,
//	                           autonomy, anything that tried to switch a tool or a level on)
//
// Whatever the file says, an import has no tools and no autonomy level: the person picks them afterwards in the builder,
// among what their department allows. The parser is bounded (size, depth, number of agents, length of each text).
package agentimport

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"errors"
	"net/url"
	"path"
	"regexp"
	"sort"
	"strings"
	"unicode/utf8"

	"aiworkforce/backend/internal/agentbuilder"
	"aiworkforce/backend/internal/domain"
)

// Limits of an import.
const (
	MaxBytes    = 2 << 20 // 2 MiB
	MaxItems    = 100
	MaxDepth    = 40
	MaxOps      = 100 // operations of actions kept per agent
	MaxFileName = 120
)

// Formats.
const (
	FormatAuto       = "auto"
	FormatCustomGPT  = "custom_gpt"
	FormatCopilot    = "copilot_studio"
	FormatM365       = "m365_manifest"
	FormatPrompts    = "prompts" // Gemini Gems, any library of prompts: JSON, CSV or Markdown
	FormatPromptsAny = FormatPrompts
)

// Codes of the refusals.
const (
	CodeTooLarge  = "file_too_large"
	CodeEmpty     = "file_empty"
	CodeMalformed = "file_malformed"
	CodeFormat    = "format_unknown"
	CodeTooMany   = "too_many_agents"
)

// Error is a refusal with a code the screen phrases.
type Error struct{ Code, Msg string }

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return domain.ErrInvalid }

func refuse(code, msg string) *Error { return &Error{code, msg} }

// CodeOf is the code of a refusal of this package ("" otherwise).
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

// Result is everything one file gave: one draft per agent, and what concerned the file as a whole.
type Result struct {
	Format string
	Items  []agentbuilder.Import
	// Unmapped at file level (e.g. an app manifest that points to the agent in another file).
	Unmapped []agentbuilder.Unmapped
}

// Parse reads one file. format is one of the Format* constants ("" = auto).
func Parse(format string, data []byte) (Result, error) {
	if len(data) > MaxBytes {
		return Result{}, refuse(CodeTooLarge, "the file is too large")
	}
	data = bytes.TrimPrefix(data, []byte("\xef\xbb\xbf"))
	if len(bytes.TrimSpace(data)) == 0 {
		return Result{}, refuse(CodeEmpty, "the file is empty")
	}
	if !utf8.Valid(data) {
		return Result{}, refuse(CodeMalformed, "the file is not text")
	}
	if format == "" {
		format = FormatAuto
	}
	trim := bytes.TrimSpace(data)
	isJSON := trim[0] == '{' || trim[0] == '['
	if isJSON {
		if err := checkDepth(trim); err != nil {
			return Result{}, err
		}
	}
	if format == FormatAuto {
		format = detect(trim, isJSON)
	}
	switch format {
	case FormatCustomGPT, FormatCopilot, FormatM365:
		var root any
		if isJSON {
			if err := json.Unmarshal(trim, &root); err != nil {
				return Result{}, refuse(CodeMalformed, "the file is not valid JSON")
			}
		} else if format == FormatCopilot {
			root = flatYAML(string(trim))
		} else {
			return Result{}, refuse(CodeMalformed, "the file is not valid JSON")
		}
		return fromAgents(format, root)
	case FormatPrompts:
		return fromPrompts(trim, isJSON)
	}
	return Result{}, refuse(CodeFormat, "unknown format")
}

// checkDepth refuses absurdly nested JSON before it is decoded.
func checkDepth(b []byte) error {
	depth, inStr, esc := 0, false, false
	for _, c := range b {
		switch {
		case esc:
			esc = false
		case inStr:
			if c == '\\' {
				esc = true
			} else if c == '"' {
				inStr = false
			}
		case c == '"':
			inStr = true
		case c == '{' || c == '[':
			if depth++; depth > MaxDepth {
				return refuse(CodeMalformed, "the file is nested too deep")
			}
		case c == '}' || c == ']':
			depth--
		}
	}
	return nil
}

func detect(b []byte, isJSON bool) string {
	if isJSON {
		var root any
		if json.Unmarshal(b, &root) != nil {
			return FormatPrompts
		}
		m := firstMap(root)
		switch {
		case m == nil:
			return FormatPrompts
		case has(m, "manifestVersion", "copilotAgents", "$schema") && (has(m, "copilotAgents", "manifestVersion") || strings.Contains(str(m, "$schema"), "declarative")):
			return FormatM365
		case has(m, "conversation_starters", "gizmo", "actions") && !has(m, "topics", "knowledgeSources"):
			return FormatCustomGPT
		case has(m, "topics", "knowledgeSources", "gptComponent", "schemaName", "botId"):
			return FormatCopilot
		}
		return FormatPrompts
	}
	head := strings.ToLower(string(b[:min(len(b), 600)]))
	if strings.Contains(head, "kind: gptcomponent") || strings.Contains(head, "schemaname:") || strings.Contains(head, "knowledgesources:") {
		return FormatCopilot
	}
	return FormatPrompts
}

// ---- generic access to untrusted JSON ----

func firstMap(v any) map[string]any {
	switch x := v.(type) {
	case map[string]any:
		return x
	case []any:
		for _, e := range x {
			if m, ok := e.(map[string]any); ok {
				return m
			}
		}
	}
	return nil
}

func has(m map[string]any, keys ...string) bool {
	for _, k := range keys {
		if _, ok := m[k]; ok {
			return true
		}
	}
	return false
}

func str(m map[string]any, keys ...string) string {
	for _, k := range keys {
		switch v := m[k].(type) {
		case string:
			if strings.TrimSpace(v) != "" {
				return v
			}
		case map[string]any: // {"short": ..., "full": ...} of the M365 manifest
			if s := str(v, "full", "short", "text", "value"); s != "" {
				return s
			}
		}
	}
	return ""
}

func list(m map[string]any, keys ...string) []any {
	for _, k := range keys {
		if l, ok := m[k].([]any); ok {
			return l
		}
	}
	return nil
}

func obj(m map[string]any, key string) map[string]any {
	o, _ := m[key].(map[string]any)
	return o
}

func clip(s string, n int) (string, bool) {
	s = strings.TrimSpace(s)
	if utf8.RuneCountInString(s) <= n {
		return s, false
	}
	return string([]rune(s)[:n]), true
}

// ---- agents (custom GPT, Copilot Studio, declarative agent) ----

func fromAgents(format string, root any) (Result, error) {
	res := Result{Format: format}
	var maps []map[string]any
	switch x := root.(type) {
	case []any:
		for _, e := range x {
			if m, ok := e.(map[string]any); ok {
				maps = append(maps, m)
			}
		}
	case map[string]any:
		if l := list(x, "gpts", "agents", "items", "bots"); l != nil && !has(x, "instructions", "name") {
			for _, e := range l {
				if m, ok := e.(map[string]any); ok {
					maps = append(maps, m)
				}
			}
		} else {
			maps = []map[string]any{x}
		}
	}
	if len(maps) == 0 {
		return Result{}, refuse(CodeMalformed, "no agent found in the file")
	}
	if len(maps) > MaxItems {
		return Result{}, refuse(CodeTooMany, "too many agents in one file")
	}
	for _, m := range maps {
		it, fileLevel := agentItem(format, m)
		res.Items = append(res.Items, it)
		res.Unmapped = append(res.Unmapped, fileLevel...)
	}
	return res, nil
}

var builtinCaps = map[string]bool{"web_browsing": true, "browser": true, "websearch": true, "web_search": true, "code_interpreter": true, "python": true,
	"dalle": true, "image_generation": true, "codeinterpreter": true, "graphicart": true, "imagegeneration": true}

func agentItem(format string, m map[string]any) (agentbuilder.Import, []agentbuilder.Unmapped) {
	it := agentbuilder.Import{Format: format}
	var fileLevel []agentbuilder.Unmapped
	un := func(code, field, detail string) {
		if len(it.Unmapped) < 200 {
			d, _ := clip(detail, 80)
			it.Unmapped = append(it.Unmapped, agentbuilder.Unmapped{Code: code, Field: field, Detail: d})
		}
	}

	// the "gizmo" wrapper of a GPT export and the manifest wrappers
	disp := obj(m, "display")
	if g := obj(m, "gizmo"); g != nil {
		m = g
		disp = obj(m, "display")
	}
	if cfg := obj(m, "gptComponent"); cfg != nil && str(m, "instructions") == "" {
		m = merge(m, cfg)
	}
	name := str(m, "name", "displayName", "title")
	if name == "" && disp != nil {
		name = str(disp, "name")
	}
	desc := str(m, "description", "summary")
	if desc == "" && disp != nil {
		desc = str(disp, "description")
	}
	instr := str(m, "instructions", "system_prompt", "systemPrompt", "prompt")
	if format == FormatM365 && has(m, "copilotAgents") {
		// an app manifest: the agent itself is in the file it points to
		un("agent_file_separate", "copilotAgents", "")
		fileLevel = append(fileLevel, agentbuilder.Unmapped{Code: "agent_file_separate", Field: "copilotAgents"})
	}
	if v, c := clip(name, agentbuilder.MaxName); true {
		it.Spec.Name = v
		if c {
			un("truncated", "name", "")
		}
	}
	if v, c := clip(desc, agentbuilder.MaxPurpose); true {
		it.Spec.Purpose = v
		if c {
			un("truncated", "purpose", "")
		}
	}
	if v, c := clip(instr, agentbuilder.MaxInstructions); true {
		it.Spec.Instructions = v
		if c {
			un("instructions_truncated", "instructions", "")
		}
	}
	if it.Spec.Purpose == "" && it.Spec.Instructions != "" {
		it.Spec.Purpose, _ = clip(firstLine(it.Spec.Instructions), 200)
	}

	// starters
	starters := list(m, "conversation_starters", "conversationStarters", "prompt_starters", "starters")
	if starters == nil && disp != nil {
		starters = list(disp, "prompt_starters")
	}
	for _, s := range starters {
		var t string
		switch v := s.(type) {
		case string:
			t = v
		case map[string]any:
			t = str(v, "text", "prompt", "title")
		}
		if t = strings.TrimSpace(t); t == "" {
			continue
		}
		if len(it.Spec.Starters) >= agentbuilder.MaxStarters {
			un("starters_dropped", "starters", "")
			break
		}
		v, c := clip(t, agentbuilder.MaxStarterLen)
		if c {
			un("truncated", "starters", "")
		}
		it.Spec.Starters = append(it.Spec.Starters, v)
	}

	// knowledge: names only
	for _, k := range append(append(list(m, "files", "knowledge", "knowledge_files"), list(m, "knowledgeSources", "knowledge_sources")...), capItems(m)...) {
		if n := knowledgeName(k); n != "" {
			if len(it.Knowledge) >= agentbuilder.MaxKnowledge {
				un("knowledge_dropped", "knowledge", "")
				break
			}
			it.Knowledge = append(it.Knowledge, agentbuilder.KnowledgeItem{Name: n})
		}
	}

	// actions -> proposals
	for _, a := range append(list(m, "actions", "plugins"), list(m, "connectors", "tools")...) {
		am, ok := a.(map[string]any)
		if !ok {
			if s, ok := a.(string); ok {
				if builtinCaps[strings.ToLower(s)] {
					un("builtin_not_available", "tools", s)
				} else {
					addProposal(&it, s, "connector", "", "", "")
				}
			}
			continue
		}
		typ := strings.ToLower(str(am, "type", "name"))
		if builtinCaps[typ] || builtinCaps[strings.ReplaceAll(typ, " ", "_")] {
			un("builtin_not_available", "tools", typ)
			continue
		}
		spec := openAPIOf(am)
		if spec != nil {
			addOpenAPI(&it, str(am, "name", "title", "id"), spec)
			continue
		}
		nm := str(am, "name", "displayName", "id", "title")
		if nm == "" {
			nm = "acción sin nombre"
		}
		addProposal(&it, nm, map[bool]string{true: "plugin", false: "connector"}[format == FormatM365], hostOf(str(am, "url", "endpoint", "domain")), strings.ToUpper(str(am, "method")), "")
	}
	for _, c := range list(m, "capabilities") {
		switch v := c.(type) {
		case string:
			un("builtin_not_available", "capabilities", v)
		case map[string]any:
			n := str(v, "name", "type")
			low := strings.ToLower(n)
			if low == "onedriveandsharepoint" || low == "graphconnectors" || low == "dataverse" || low == "email" || low == "teamsmessages" || low == "people" {
				un("source_by_permission", "capabilities", n) // these read by the person's own permissions here
			} else {
				un("builtin_not_available", "capabilities", n)
			}
		}
	}

	// things a person could be tempted to carry: said out loud, never applied
	for _, k := range []string{"autonomy", "autonomous", "auto_approve", "autoApprove", "permissions", "approval", "always_allow", "enabled_tools", "allowed_tools"} {
		if _, ok := m[k]; ok {
			un("autonomy_ignored", k, "")
		}
	}
	for _, k := range []string{"model", "model_slug", "temperature", "default_model"} {
		if _, ok := m[k]; ok {
			un("model_ignored", k, "")
		}
	}
	for _, k := range []string{"sharing", "visibility", "share_recipient", "shared_with"} {
		if _, ok := m[k]; ok {
			un("sharing_ignored", k, "")
		}
	}
	if t := list(m, "topics"); len(t) > 0 {
		un("topics_not_supported", "topics", itoa(len(t)))
	}
	it.Findings = agentbuilder.ScanSpec(&it.Spec)
	return it, fileLevel
}

func merge(a, b map[string]any) map[string]any {
	out := map[string]any{}
	for k, v := range b {
		out[k] = v
	}
	for k, v := range a {
		out[k] = v
	}
	return out
}

func itoa(n int) string {
	b := []byte{}
	if n == 0 {
		return "0"
	}
	for ; n > 0; n /= 10 {
		b = append([]byte{byte('0' + n%10)}, b...)
	}
	return string(b)
}

func firstLine(s string) string {
	if i := strings.IndexByte(s, '\n'); i >= 0 {
		return s[:i]
	}
	return s
}

// capItems reads the sources of a declarative agent's capabilities (SharePoint urls) as knowledge to upload.
func capItems(m map[string]any) []any {
	var out []any
	for _, c := range list(m, "capabilities") {
		if cm, ok := c.(map[string]any); ok {
			out = append(out, list(cm, "items_by_url")...)
		}
	}
	return out
}

func knowledgeName(k any) string {
	var n string
	switch v := k.(type) {
	case string:
		n = v
	case map[string]any:
		n = str(v, "name", "file_name", "filename", "title", "displayName")
		if n == "" {
			if u := str(v, "url", "path"); u != "" {
				n = u
			}
		}
	}
	n = strings.TrimSpace(n)
	if n == "" {
		return ""
	}
	if u, err := url.Parse(n); err == nil && u.Host != "" { // a link: keep the last segment and the host, never the query
		n = path.Base(u.Path) + " (" + u.Host + ")"
		if u.Path == "" || u.Path == "/" {
			n = u.Host
		}
	}
	n, _ = agentbuilder.Clean(n)
	n = strings.NewReplacer("/", "_", "\\", "_").Replace(n)
	n, _ = clip(n, MaxFileName)
	return n
}

// ---- actions: OpenAPI ----

func openAPIOf(am map[string]any) map[string]any {
	for _, k := range []string{"spec", "openapi", "schema", "api", "definition"} {
		switch v := am[k].(type) {
		case map[string]any:
			if _, ok := v["paths"]; ok {
				return v
			}
		case string:
			var o map[string]any
			if len(v) <= MaxBytes && json.Unmarshal([]byte(v), &o) == nil {
				if _, ok := o["paths"]; ok {
					return o
				}
			}
		}
	}
	return nil
}

var destructiveWord = regexp.MustCompile(`(?i)(delete|remove|destroy|drop|purge|cancel|pay|payment|transfer|refund|send|publish|wire|sign|charge|erase|borra|elimina|paga|transfiere|env[ií]a)`)

func hostOf(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return ""
	}
	if !strings.Contains(raw, "://") {
		raw = "https://" + raw
	}
	if u, err := url.Parse(raw); err == nil {
		h, _ := clip(u.Hostname(), 120)
		return h
	}
	return ""
}

func addOpenAPI(it *agentbuilder.Import, actionName string, spec map[string]any) {
	host := ""
	if sv, ok := spec["servers"].([]any); ok && len(sv) > 0 {
		if sm, ok := sv[0].(map[string]any); ok {
			host = hostOf(str(sm, "url"))
		}
	}
	paths, _ := spec["paths"].(map[string]any)
	keys := make([]string, 0, len(paths))
	for k := range paths {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	n := 0
	for _, p := range keys {
		ops, _ := paths[p].(map[string]any)
		verbs := make([]string, 0, len(ops))
		for v := range ops {
			verbs = append(verbs, v)
		}
		sort.Strings(verbs)
		for _, verb := range verbs {
			switch strings.ToLower(verb) {
			case "get", "head", "post", "put", "patch", "delete":
			default:
				continue
			}
			if n >= MaxOps || len(it.Proposed) >= agentbuilder.MaxProposed {
				it.Unmapped = append(it.Unmapped, agentbuilder.Unmapped{Code: "operations_dropped", Field: "actions"})
				return
			}
			op, _ := ops[verb].(map[string]any)
			label := str(op, "operationId", "summary")
			if label == "" {
				label = strings.ToUpper(verb) + " " + p
			}
			if actionName != "" && !strings.Contains(label, actionName) {
				label = actionName + ": " + label
			}
			l, _ := clip(label, 120)
			l, _ = agentbuilder.Clean(l)
			it.Proposed = append(it.Proposed, agentbuilder.ProposedConnection{Name: l, Source: "openapi", Host: host, Method: strings.ToUpper(verb),
				Risk: riskOf(strings.ToUpper(verb), label+" "+p), Status: "needs_admin_approval"})
			n++
		}
	}
	if n == 0 {
		addProposal(it, actionName, "openapi", host, "", "")
	}
}

// riskOf guesses the class from the verb and the words of the name; it only ever rounds UP.
func riskOf(method, label string) string {
	r := ""
	switch method {
	case "GET", "HEAD":
		r = agentbuilder.ClassRead
	case "DELETE":
		r = agentbuilder.ClassDestructive
	case "POST", "PUT", "PATCH":
		r = agentbuilder.ClassWrite
	}
	if destructiveWord.MatchString(label) && r != agentbuilder.ClassDestructive {
		if r == agentbuilder.ClassRead || r == "" {
			r = agentbuilder.ClassWrite
		}
		if method != "GET" && method != "HEAD" {
			r = agentbuilder.ClassDestructive
		}
	}
	return r
}

func addProposal(it *agentbuilder.Import, name, source, host, method, risk string) {
	if len(it.Proposed) >= agentbuilder.MaxProposed {
		return
	}
	name, _ = agentbuilder.Clean(name)
	name, _ = clip(name, 120)
	if risk == "" && method != "" {
		risk = riskOf(method, name)
	}
	it.Proposed = append(it.Proposed, agentbuilder.ProposedConnection{Name: name, Source: source, Host: host, Method: method, Risk: risk, Status: "needs_admin_approval"})
}

// ---- libraries of prompts: Gemini Gems, JSON / CSV / Markdown ----

func fromPrompts(b []byte, isJSON bool) (Result, error) {
	res := Result{Format: FormatPrompts}
	var rows []map[string]any
	switch {
	case isJSON:
		var root any
		if err := json.Unmarshal(b, &root); err != nil {
			return Result{}, refuse(CodeMalformed, "the file is not valid JSON")
		}
		var l []any
		switch x := root.(type) {
		case []any:
			l = x
		case map[string]any:
			if l = list(x, "gems", "prompts", "agents", "items", "library"); l == nil {
				l = []any{x}
			}
		}
		for _, e := range l {
			if m, ok := e.(map[string]any); ok {
				rows = append(rows, m)
			}
		}
	case looksCSV(b):
		r := csv.NewReader(bytes.NewReader(b))
		r.LazyQuotes, r.FieldsPerRecord = true, -1
		recs, err := r.ReadAll()
		if err != nil || len(recs) < 2 {
			return Result{}, refuse(CodeMalformed, "the file is not a valid table")
		}
		head := make([]string, len(recs[0]))
		for i, h := range recs[0] {
			head[i] = strings.ToLower(strings.TrimSpace(h))
		}
		for _, rec := range recs[1:] {
			m := map[string]any{}
			for i, v := range rec {
				if i < len(head) && head[i] != "" {
					m[head[i]] = v
				}
			}
			rows = append(rows, m)
			if len(rows) > MaxItems {
				break
			}
		}
	default:
		rows = markdownRows(string(b))
	}
	if len(rows) == 0 {
		return Result{}, refuse(CodeMalformed, "no prompt found in the file")
	}
	if len(rows) > MaxItems {
		return Result{}, refuse(CodeTooMany, "too many prompts in one file")
	}
	for _, m := range rows {
		it := agentbuilder.Import{Format: FormatPrompts}
		un := func(code, field string) {
			if len(it.Unmapped) < 200 {
				it.Unmapped = append(it.Unmapped, agentbuilder.Unmapped{Code: code, Field: field})
			}
		}
		var c bool
		it.Spec.Name, c = clip(str(m, "name", "title", "gem", "nombre"), agentbuilder.MaxName)
		if c {
			un("truncated", "name")
		}
		it.Spec.Instructions, c = clip(str(m, "instructions", "prompt", "system_prompt", "content", "text", "body", "instrucciones"), agentbuilder.MaxInstructions)
		if c {
			un("instructions_truncated", "instructions")
		}
		it.Spec.Purpose, _ = clip(str(m, "description", "summary", "descripcion", "descripción"), agentbuilder.MaxPurpose)
		if it.Spec.Purpose == "" {
			it.Spec.Purpose, _ = clip(firstLine(it.Spec.Instructions), 200)
		}
		switch s := m["starters"].(type) {
		case []any:
			for _, x := range s {
				if t, ok := x.(string); ok && strings.TrimSpace(t) != "" && len(it.Spec.Starters) < agentbuilder.MaxStarters {
					t, _ = clip(t, agentbuilder.MaxStarterLen)
					it.Spec.Starters = append(it.Spec.Starters, t)
				}
			}
		case string:
			for _, t := range strings.Split(s, "|") {
				if t = strings.TrimSpace(t); t != "" && len(it.Spec.Starters) < agentbuilder.MaxStarters {
					t, _ = clip(t, agentbuilder.MaxStarterLen)
					it.Spec.Starters = append(it.Spec.Starters, t)
				}
			}
		}
		for _, k := range []string{"files", "knowledge", "documents"} {
			for _, f := range list(m, k) {
				if n := knowledgeName(f); n != "" && len(it.Knowledge) < agentbuilder.MaxKnowledge {
					it.Knowledge = append(it.Knowledge, agentbuilder.KnowledgeItem{Name: n})
				}
			}
		}
		for _, k := range []string{"tools", "actions", "extensions", "autonomy", "permissions", "auto_approve"} {
			if _, ok := m[k]; ok {
				un("tools_not_enabled", k)
			}
		}
		for k := range m {
			switch k {
			case "name", "title", "gem", "nombre", "instructions", "prompt", "system_prompt", "content", "text", "body", "instrucciones",
				"description", "summary", "descripcion", "descripción", "starters", "files", "knowledge", "documents", "tools", "actions",
				"extensions", "autonomy", "permissions", "auto_approve":
			default:
				un("field_ignored", k)
			}
		}
		it.Findings = agentbuilder.ScanSpec(&it.Spec)
		res.Items = append(res.Items, it)
	}
	return res, nil
}

func looksCSV(b []byte) bool {
	line := string(b)
	if i := strings.IndexByte(line, '\n'); i >= 0 {
		line = line[:i]
	}
	line = strings.ToLower(line)
	return strings.Contains(line, ",") && (strings.Contains(line, "name") || strings.Contains(line, "prompt") || strings.Contains(line, "instruc") || strings.Contains(line, "title"))
}

var heading = regexp.MustCompile(`^#{1,3}\s+(.+?)\s*#*\s*$`)

func markdownRows(s string) []map[string]any {
	var rows []map[string]any
	var cur map[string]any
	var body []string
	flush := func() {
		if cur != nil {
			cur["instructions"] = strings.TrimSpace(strings.Join(body, "\n"))
			rows = append(rows, cur)
		}
		body = nil
	}
	for _, ln := range strings.Split(strings.ReplaceAll(s, "\r", ""), "\n") {
		if m := heading.FindStringSubmatch(ln); m != nil {
			flush()
			cur = map[string]any{"name": m[1]}
			continue
		}
		if cur == nil {
			if strings.TrimSpace(ln) == "" {
				continue
			}
			cur = map[string]any{"name": "Agente importado"}
		}
		body = append(body, ln)
	}
	flush()
	return rows
}

// ---- a small reader for the flat YAML of a Copilot Studio export (top level keys, block scalars, lists) ----

func flatYAML(s string) map[string]any {
	out := map[string]any{}
	lines := strings.Split(strings.ReplaceAll(s, "\r", ""), "\n")
	for i := 0; i < len(lines); i++ {
		ln := lines[i]
		if strings.TrimSpace(ln) == "" || strings.HasPrefix(strings.TrimSpace(ln), "#") || ln[0] == ' ' || ln[0] == '\t' || ln[0] == '-' {
			continue
		}
		k, v, ok := strings.Cut(ln, ":")
		if !ok {
			continue
		}
		k, v = strings.TrimSpace(k), strings.TrimSpace(v)
		switch {
		case v == "|" || v == ">" || v == "|-" || v == ">-":
			var b []string
			for i+1 < len(lines) && (lines[i+1] == "" || lines[i+1][0] == ' ' || lines[i+1][0] == '\t') {
				i++
				b = append(b, strings.TrimSpace(lines[i]))
			}
			out[k] = strings.Join(b, "\n")
		case v == "":
			var items []any
			var curm map[string]any
			for i+1 < len(lines) && (lines[i+1] == "" || lines[i+1][0] == ' ' || lines[i+1][0] == '\t' || lines[i+1][0] == '-') {
				i++
				t := strings.TrimSpace(lines[i])
				if strings.HasPrefix(t, "- ") || t == "-" {
					t = strings.TrimSpace(strings.TrimPrefix(t, "-"))
					curm = nil
					if kk, vv, ok := strings.Cut(t, ":"); ok && !strings.Contains(kk, " ") {
						curm = map[string]any{strings.TrimSpace(kk): unquote(vv)}
						items = append(items, curm)
					} else if t != "" {
						items = append(items, unquote(t))
					}
				} else if curm != nil {
					if kk, vv, ok := strings.Cut(t, ":"); ok {
						curm[strings.TrimSpace(kk)] = unquote(vv)
					}
				}
			}
			if len(items) > 0 {
				out[k] = items
			}
		default:
			out[k] = unquote(v)
		}
	}
	return out
}

func unquote(s string) string {
	s = strings.TrimSpace(s)
	if len(s) >= 2 && (s[0] == '"' && s[len(s)-1] == '"' || s[0] == '\'' && s[len(s)-1] == '\'') {
		return s[1 : len(s)-1]
	}
	return s
}
