package docretention

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"fmt"
	"log/slog"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/legalhold"
)

// Store is the persistence of types, policies, rules, classifications, settings and the log. Everything is scoped to one
// organization.
type Store interface {
	ListTypes(ctx context.Context, org string) ([]DocType, error)
	PutType(ctx context.Context, org string, t DocType) error
	ListPolicies(ctx context.Context, org string) ([]Policy, error)
	PutPolicy(ctx context.Context, org string, p Policy) error
	DeletePolicy(ctx context.Context, org, office, typeID string) error
	ListFolderRules(ctx context.Context, org string) ([]FolderRule, error)
	PutFolderRule(ctx context.Context, org string, r FolderRule) error
	DeleteFolderRule(ctx context.Context, org, folderID string) error
	PutClass(ctx context.Context, org string, c Class) error
	DeleteClass(ctx context.Context, org, fileID string) error
	GetSettings(ctx context.Context, org string) (Settings, error)
	PutSettings(ctx context.Context, org string, s Settings) error
	// ClaimRun atomically claims a scheduled run of an enabled organization (several replicas never run it twice).
	ClaimRun(ctx context.Context, org string, now time.Time, every time.Duration) (bool, error)
	SaveResult(ctx context.Context, org string, at time.Time, r RunResult) error
	AppendLog(ctx context.Context, org string, entries []LogEntry) error
	ListLog(ctx context.Context, org string, limit int) ([]LogEntry, error)
}

// TrashItem is a file the janitor wants to move to the trash, with the moment it saw it (a file edited since is left alone).
type TrashItem struct {
	FileID    string
	UpdatedAt time.Time
}

// Files is the window on the drive.
type Files interface {
	// Files returns up to limit live files with id > afterID, ordered by id. keep lists the person, agent and department ids
	// under a legal hold: File.Held says whether the file is covered.
	Files(ctx context.Context, org, afterID string, limit int, keep []string) ([]File, error)
	FolderExists(ctx context.Context, org, folderID string) (bool, error)
	FileExists(ctx context.Context, org, fileID string) (bool, error)
	// Trash moves files to the trash and returns the ids it did. It judges again, at the moment of deleting: a file under a
	// hold (keep), already gone or changed since the plan (UpdatedAt) is skipped.
	Trash(ctx context.Context, org string, items []TrashItem, keep []string) ([]string, error)
}

// Tree knows the departments.
type Tree interface {
	// Chain returns the whole company ("") first and then the departments from the top of the branch down to office.
	Chain(ctx context.Context, org, office string) ([]string, error)
	// Exists says whether the department exists.
	Exists(ctx context.Context, org, office string) bool
}

// Service holds the rules.
type Service struct {
	Store Store
	Files Files
	Tree  Tree
	// Holds is the legal hold: an absolute veto. nil holds nothing.
	Holds *legalhold.Service
	// Audit writes an entry of the audit trail.
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now   func() time.Time
	NewID func() string
	Batch int
	// Every is the pause between scheduled runs of one organization (default 24h).
	Every time.Duration
	// OrgIDs lists the organizations for the scheduled run.
	OrgIDs    func(ctx context.Context) ([]string, error)
	Protected map[string]bool
	Logger    *slog.Logger
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) newID() string {
	if s.NewID != nil {
		return s.NewID()
	}
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) batch() int {
	if s.Batch > 0 {
		return s.Batch
	}
	return DefaultBatch
}

func (s *Service) log() *slog.Logger {
	if s.Logger != nil {
		return s.Logger
	}
	return slog.Default()
}

func (s *Service) chain(ctx context.Context, org, office string) ([]string, error) {
	office = Normalize(office)
	if s.Tree == nil {
		if office == "" {
			return []string{""}, nil
		}
		return []string{"", office}, nil
	}
	c, err := s.Tree.Chain(ctx, org, office)
	if err != nil {
		return nil, err
	}
	out := make([]string, 0, len(c)+1)
	out = append(out, "")
	for _, x := range c {
		if x = Normalize(x); x != "" {
			out = append(out, x)
		}
	}
	return out, nil
}

// ---- types ----

// Types lists the types (archived ones too, marked).
func (s *Service) Types(ctx context.Context, org string) ([]DocType, error) {
	ts, err := s.Store.ListTypes(ctx, org)
	if err != nil {
		return nil, err
	}
	sort.Slice(ts, func(i, j int) bool { return strings.ToLower(ts[i].Name) < strings.ToLower(ts[j].Name) })
	return ts, nil
}

// TypeInput is what compliance types.
type TypeInput struct {
	Name        string
	Description string
	StartEvent  string
	Keywords    []string
}

func cleanName(s string) string { return strings.Join(strings.Fields(s), " ") }

// CreateType defines a type.
func (s *Service) CreateType(ctx context.Context, org, actor string, in TypeInput) (DocType, error) {
	name := cleanName(in.Name)
	if name == "" || len([]rune(name)) > NameMax {
		return DocType{}, invalid("the type needs a name of up to %d letters", NameMax)
	}
	if in.StartEvent == "" {
		in.StartEvent = StartCreated
	}
	if !contains(StartEvents, in.StartEvent) {
		return DocType{}, invalid("choose when the period starts: creation, last change or an event date")
	}
	kw, err := cleanKeywords(in.Keywords)
	if err != nil {
		return DocType{}, err
	}
	ts, err := s.Store.ListTypes(ctx, org)
	if err != nil {
		return DocType{}, err
	}
	if len(ts) >= MaxTypes {
		return DocType{}, invalid("there are too many types")
	}
	for _, t := range ts {
		if strings.EqualFold(t.Name, name) {
			return DocType{}, invalid("there is already a type with that name")
		}
	}
	t := DocType{ID: "dt_" + s.newID(), Name: name, Description: Summary(in.Description, NoteMax), StartEvent: in.StartEvent, Keywords: kw, CreatedBy: actor, CreatedAt: s.now()}
	if err := s.Store.PutType(ctx, org, t); err != nil {
		return DocType{}, err
	}
	s.audit(ctx, org, actor, "doc_retention.type_created", t.ID, map[string]any{"name": t.Name, "start_event": t.StartEvent})
	return t, nil
}

// UpdateType renames, changes keywords or archives a type. The start event of a type that has policies cannot change under them.
func (s *Service) UpdateType(ctx context.Context, org, actor, id string, name, desc *string, keywords *[]string, archived *bool) (DocType, error) {
	ts, err := s.Store.ListTypes(ctx, org)
	if err != nil {
		return DocType{}, err
	}
	var t *DocType
	for i := range ts {
		if ts[i].ID == id {
			t = &ts[i]
		}
	}
	if t == nil {
		return DocType{}, ErrNotFound
	}
	if name != nil {
		n := cleanName(*name)
		if n == "" || len([]rune(n)) > NameMax {
			return DocType{}, invalid("the type needs a name of up to %d letters", NameMax)
		}
		for _, o := range ts {
			if o.ID != id && strings.EqualFold(o.Name, n) {
				return DocType{}, invalid("there is already a type with that name")
			}
		}
		t.Name = n
	}
	if desc != nil {
		t.Description = Summary(*desc, NoteMax)
	}
	if keywords != nil {
		kw, err := cleanKeywords(*keywords)
		if err != nil {
			return DocType{}, err
		}
		t.Keywords = kw
	}
	if archived != nil {
		t.Archived = *archived
	}
	if err := s.Store.PutType(ctx, org, *t); err != nil {
		return DocType{}, err
	}
	s.audit(ctx, org, actor, "doc_retention.type_updated", id, map[string]any{"name": t.Name, "archived": t.Archived})
	return *t, nil
}

func (s *Service) typeByID(ctx context.Context, org, id string) (DocType, error) {
	ts, err := s.Store.ListTypes(ctx, org)
	if err != nil {
		return DocType{}, err
	}
	for _, t := range ts {
		if t.ID == id {
			return t, nil
		}
	}
	return DocType{}, ErrNotFound
}

// ---- policies ----

// Policies lists every policy.
func (s *Service) Policies(ctx context.Context, org string) ([]Policy, error) {
	ps, err := s.Store.ListPolicies(ctx, org)
	if err != nil {
		return nil, err
	}
	sort.Slice(ps, func(i, j int) bool {
		if ps[i].TypeID != ps[j].TypeID {
			return ps[i].TypeID < ps[j].TypeID
		}
		return ps[i].OfficeID < ps[j].OfficeID
	})
	return ps, nil
}

// SetPolicy sets what a department (or the whole company) requires for a type. Only the compliance function calls it (the
// API checks); a department below can only lengthen what the one above set, which Effective guarantees by taking the longest.
func (s *Service) SetPolicy(ctx context.Context, org, actor string, p Policy) (Policy, error) {
	p.OfficeID = Normalize(p.OfficeID)
	if err := ValidatePolicy(p); err != nil {
		return Policy{}, err
	}
	if p.RetainDays == 0 && p.MaxDays == 0 {
		return Policy{}, invalid("set a period to keep, a limit, or remove the policy")
	}
	t, err := s.typeByID(ctx, org, p.TypeID)
	if err != nil {
		return Policy{}, invalid("choose a document type that exists")
	}
	if t.Archived {
		return Policy{}, invalid("that type is archived")
	}
	if p.OfficeID != "" && s.Tree != nil && !s.Tree.Exists(ctx, org, p.OfficeID) {
		return Policy{}, invalid("choose a department that exists")
	}
	p.Note = Summary(p.Note, NoteMax)
	p.SetBy, p.SetAt = actor, s.now()
	if err := s.Store.PutPolicy(ctx, org, p); err != nil {
		return Policy{}, err
	}
	s.audit(ctx, org, actor, "doc_retention.policy_set", p.TypeID, map[string]any{"office": p.OfficeID, "retain_days": p.RetainDays, "max_days": p.MaxDays})
	return p, nil
}

// RemovePolicy removes the policy of a department for a type.
func (s *Service) RemovePolicy(ctx context.Context, org, actor, office, typeID string) error {
	office = Normalize(office)
	if err := s.Store.DeletePolicy(ctx, org, office, typeID); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "doc_retention.policy_removed", typeID, map[string]any{"office": office})
	return nil
}

// RuleFor is the effective rule of a type in a department, with the policies that make it.
func (s *Service) RuleFor(ctx context.Context, org, office, typeID string) (Rule, error) {
	ps, err := s.Store.ListPolicies(ctx, org)
	if err != nil {
		return Rule{}, err
	}
	ch, err := s.chain(ctx, org, office)
	if err != nil {
		return Rule{}, err
	}
	return Effective(ch, policiesOf(ps, typeID)), nil
}

func policiesOf(ps []Policy, typeID string) map[string]Policy {
	m := map[string]Policy{}
	for _, p := range ps {
		if p.TypeID == typeID {
			m[p.OfficeID] = p
		}
	}
	return m
}

// ---- classification ----

// FolderRules lists the rules of folders.
func (s *Service) FolderRules(ctx context.Context, org string) ([]FolderRule, error) {
	return s.Store.ListFolderRules(ctx, org)
}

// SetFolderRule makes every file of a folder (and of the folders below it) of the given type, unless the file says otherwise.
func (s *Service) SetFolderRule(ctx context.Context, org, actor, folderID, typeID string) error {
	t, err := s.typeByID(ctx, org, typeID)
	if err != nil || t.Archived {
		return invalid("choose a document type that exists")
	}
	if ok, err := s.Files.FolderExists(ctx, org, folderID); err != nil {
		return err
	} else if !ok {
		return ErrNotFound
	}
	if err := s.Store.PutFolderRule(ctx, org, FolderRule{FolderID: folderID, TypeID: typeID, SetBy: actor, SetAt: s.now()}); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "doc_retention.folder_rule_set", folderID, map[string]any{"type": typeID})
	return nil
}

// RemoveFolderRule removes the rule of a folder.
func (s *Service) RemoveFolderRule(ctx context.Context, org, actor, folderID string) error {
	if err := s.Store.DeleteFolderRule(ctx, org, folderID); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "doc_retention.folder_rule_removed", folderID, nil)
	return nil
}

// Classify gives a file its type explicitly. For a type that starts on an event, eventDate is the date (required).
func (s *Service) Classify(ctx context.Context, org, actor, fileID, typeID string, eventDate *time.Time) (Class, error) {
	t, err := s.typeByID(ctx, org, typeID)
	if err != nil || t.Archived {
		return Class{}, invalid("choose a document type that exists")
	}
	if ok, err := s.Files.FileExists(ctx, org, fileID); err != nil {
		return Class{}, err
	} else if !ok {
		return Class{}, ErrNotFound
	}
	if t.StartEvent == StartEvent && eventDate == nil {
		return Class{}, invalid("this type counts from an event: enter its date")
	}
	if eventDate != nil {
		d := eventDate.UTC().Truncate(24 * time.Hour)
		if d.After(s.now().AddDate(100, 0, 0)) || d.Before(time.Date(1950, 1, 1, 0, 0, 0, 0, time.UTC)) {
			return Class{}, invalid("the date of the event is not valid")
		}
		eventDate = &d
	}
	c := Class{FileID: fileID, TypeID: typeID, EventDate: eventDate, SetBy: actor, SetAt: s.now()}
	if err := s.Store.PutClass(ctx, org, c); err != nil {
		return Class{}, err
	}
	s.audit(ctx, org, actor, "doc_retention.classified", fileID, map[string]any{"type": typeID, "has_event_date": eventDate != nil})
	return c, nil
}

// Unclassify removes the explicit type of a file (a tag or a folder rule may still classify it).
func (s *Service) Unclassify(ctx context.Context, org, actor, fileID string) error {
	if err := s.Store.DeleteClass(ctx, org, fileID); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "doc_retention.unclassified", fileID, nil)
	return nil
}

// Suggestion proposes a type for a file nobody classified, from the words in its name. It is only a suggestion.
type Suggestion struct {
	FileID     string `json:"file_id"`
	Name       string `json:"name"`
	FolderPath string `json:"folder_path"`
	TypeID     string `json:"type_id"`
	TypeName   string `json:"type_name"`
	Keyword    string `json:"keyword"`
}

// Suggestions looks at the files without a type and proposes one by the keywords of the types.
func (s *Service) Suggestions(ctx context.Context, org string, limit int) ([]Suggestion, error) {
	if limit <= 0 || limit > 200 {
		limit = 100
	}
	pl, err := s.load(ctx, org)
	if err != nil {
		return nil, err
	}
	out := []Suggestion{}
	after := ""
	for scanned := 0; scanned < 100000 && len(out) < limit; {
		files, err := s.Files.Files(ctx, org, after, 1000, nil)
		if err != nil {
			return nil, err
		}
		for _, f := range files {
			after = f.ID
			if _, _, ok := pl.classify(f); ok {
				continue
			}
			name := strings.ToLower(f.Name)
			for _, t := range pl.types {
				if t.Archived {
					continue
				}
				for _, k := range t.Keywords {
					if strings.Contains(name, k) {
						out = append(out, Suggestion{FileID: f.ID, Name: f.Name, FolderPath: f.FolderPath, TypeID: t.ID, TypeName: t.Name, Keyword: k})
						break
					}
				}
				if len(out) > 0 && out[len(out)-1].FileID == f.ID {
					break
				}
			}
			if len(out) >= limit {
				break
			}
		}
		scanned += len(files)
		if len(files) < 1000 {
			break
		}
	}
	return out, nil
}

// ---- plan, preview and run ----

type loaded struct {
	types    map[string]DocType
	policies []Policy
}

func (s *Service) load(ctx context.Context, org string) (*loaded, error) {
	ts, err := s.Store.ListTypes(ctx, org)
	if err != nil {
		return nil, err
	}
	ps, err := s.Store.ListPolicies(ctx, org)
	if err != nil {
		return nil, err
	}
	l := &loaded{types: map[string]DocType{}, policies: ps}
	for _, t := range ts {
		l.types[t.ID] = t
	}
	return l, nil
}

// classify resolves the type of a file: an explicit choice, then the tag, then the rule of its folder.
func (l *loaded) classify(f File) (DocType, string, bool) {
	if f.Class != nil {
		if t, ok := l.types[f.Class.TypeID]; ok && !t.Archived {
			return t, SourceExplicit, true
		}
	}
	for _, tag := range f.Tags {
		if id, ok := strings.CutPrefix(strings.TrimSpace(tag), TagPrefix); ok {
			if t, ok := l.types[id]; ok && !t.Archived {
				return t, SourceTag, true
			}
		}
	}
	if f.FolderType != "" {
		if t, ok := l.types[f.FolderType]; ok && !t.Archived {
			return t, SourceFolder, true
		}
	}
	return DocType{}, "", false
}

func daysBetween(a, b time.Time) int { return int(b.Sub(a).Hours() / 24) }

// plan decides, for every classified live file, what the janitor would do now. keep is the legal hold; heldAll a hold on the
// whole company (nothing is ever due then).
func (s *Service) plan(ctx context.Context, org string) (*Plan, []string, error) {
	now := s.now()
	held, err := s.Holds.Scope(ctx, org) // an error is an error: nothing is planned, nothing is deleted
	if err != nil {
		return nil, nil, fmt.Errorf("docretention: legal holds unreadable, nothing planned: %w", err)
	}
	l, err := s.load(ctx, org)
	if err != nil {
		return nil, nil, err
	}
	p := &Plan{At: now, Counts: map[string]int{}, ByType: map[string]map[string]int{}, Samples: []Entry{}}
	rules := map[string]Rule{}
	pols := map[string]map[string]Policy{}
	after := ""
	for scanned := 0; ; {
		files, err := s.Files.Files(ctx, org, after, 2000, held.IDs)
		if err != nil {
			return nil, nil, err
		}
		for _, f := range files {
			after = f.ID
			t, src, ok := l.classify(f)
			if !ok {
				p.Unclassified++
				continue
			}
			office := Normalize(f.OfficeID)
			key := office + "|" + t.ID
			rule, seen := rules[key]
			if !seen {
				if pols[t.ID] == nil {
					pols[t.ID] = policiesOf(l.policies, t.ID)
				}
				ch, err := s.chain(ctx, org, office)
				if err != nil {
					return nil, nil, err
				}
				rule = Effective(ch, pols[t.ID])
				rules[key] = rule
			}
			if rule.RetainDays == 0 && rule.MaxDays == 0 {
				continue // no policy for this type here: kept
			}
			e := Entry{FileID: f.ID, Name: f.Name, FolderPath: f.FolderPath, TypeID: t.ID, TypeName: t.Name, Source: src, OfficeID: office, Rule: rule, updatedAt: f.UpdatedAt}
			switch t.StartEvent {
			case StartCreated:
				e.Start = f.CreatedAt
			case StartModified:
				e.Start = f.UpdatedAt
			case StartEvent:
				if f.Class != nil && f.Class.EventDate != nil {
					e.Start = *f.Class.EventDate
				}
			}
			switch {
			case rule.Conflict:
				e.State = StateConflict
			case e.Start.IsZero():
				e.State = StateWaiting
			default:
				e.DueAt = e.Start.AddDate(0, 0, rule.DeleteAfterDays)
				e.AgeDays = daysBetween(e.Start, now)
				if now.Before(e.DueAt) {
					e.State = StateNotDue
				} else if held.All || f.Held {
					e.State = StateHeld
				} else {
					e.State = StateDue
				}
			}
			p.Counts[e.State]++
			if p.ByType[t.ID] == nil {
				p.ByType[t.ID] = map[string]int{}
			}
			p.ByType[t.ID][e.State]++
			if e.State == StateDue {
				p.due = append(p.due, e)
			}
			if (e.State == StateDue || e.State == StateHeld || e.State == StateConflict) && len(p.Samples) < SampleMax {
				p.Samples = append(p.Samples, e)
			}
		}
		scanned += len(files)
		if len(files) < 2000 {
			break
		}
		if scanned >= 500000 {
			p.Truncated = true
			break
		}
	}
	return p, held.IDs, nil
}

// Preview says what a run would do now, without touching anything. It works with the janitor turned off.
func (s *Service) Preview(ctx context.Context, org string) (*Plan, error) {
	p, _, err := s.plan(ctx, org)
	return p, err
}

// Run applies the policies now (a person asked for it, or the janitor's turn came). It moves to the trash only what is due
// and not held, judges the hold again at the moment of deleting, and writes the log and the audit of every file.
func (s *Service) Run(ctx context.Context, org, actor string) (RunResult, error) {
	if s.Protected[org] {
		return RunResult{}, invalid("this organization is protected")
	}
	p, keep, err := s.plan(ctx, org)
	if err != nil {
		return RunResult{}, err
	}
	res := RunResult{At: p.At, Held: p.Counts[StateHeld], Conflicts: p.Counts[StateConflict]}
	held, err := s.Holds.Scope(ctx, org)
	if err != nil {
		return res, fmt.Errorf("docretention: legal holds unreadable, nothing deleted: %w", err)
	}
	res.OnHold = held.Any
	if held.All {
		return res, s.Store.SaveResult(ctx, org, res.At, res)
	}
	keep = held.IDs // the freshest reading
	due := p.due
	if len(due) > s.batch() {
		due, res.Capped = due[:s.batch()], true
	}
	runID := "run_" + s.newID()
	byID := map[string]Entry{}
	for _, e := range due {
		byID[e.FileID] = e
	}
	for i := 0; i < len(due); i += 200 {
		end := min(i+200, len(due))
		items := make([]TrashItem, 0, end-i)
		for _, e := range due[i:end] {
			items = append(items, TrashItem{FileID: e.FileID, UpdatedAt: e.updatedAt})
		}
		done, err := s.Files.Trash(ctx, org, items, keep)
		if err != nil {
			return res, err
		}
		logs := make([]LogEntry, 0, len(done))
		for _, id := range done {
			e := byID[id]
			logs = append(logs, LogEntry{ID: "dl_" + s.newID(), RunID: runID, FileID: id, FileName: e.Name, FolderPath: e.FolderPath, TypeID: e.TypeID, TypeName: e.TypeName,
				OfficeID: e.OfficeID, Source: e.Source, Rule: e.Rule, Start: e.Start, AgeDays: e.AgeDays, At: s.now(), By: actor})
			s.audit(ctx, org, actor, "doc_retention.deleted", id, map[string]any{"name": e.Name, "type": e.TypeName, "office": e.OfficeID, "source": e.Source,
				"retain_days": e.Rule.RetainDays, "max_days": e.Rule.MaxDays, "age_days": e.AgeDays, "run": runID})
		}
		res.Trashed += len(done)
		if len(logs) > 0 {
			if err := s.Store.AppendLog(ctx, org, logs); err != nil {
				s.log().Error("docretention: the deletion log could not be written", "org", org, "run", runID, "err", err)
				return res, err
			}
		}
	}
	return res, s.Store.SaveResult(ctx, org, res.At, res)
}

// Log lists the deletions, newest first.
func (s *Service) Log(ctx context.Context, org string, limit int) ([]LogEntry, error) {
	if limit <= 0 || limit > 500 {
		limit = 100
	}
	return s.Store.ListLog(ctx, org, limit)
}

// Settings reads the janitor's settings.
func (s *Service) Settings(ctx context.Context, org string) (Settings, error) {
	return s.Store.GetSettings(ctx, org)
}

// SetEnabled turns the janitor on or off for an organization.
func (s *Service) SetEnabled(ctx context.Context, org, actor string, on bool) (Settings, error) {
	st, err := s.Store.GetSettings(ctx, org)
	if err != nil {
		return Settings{}, err
	}
	st.Enabled, st.UpdatedBy, st.UpdatedAt = on, actor, s.now()
	if err := s.Store.PutSettings(ctx, org, st); err != nil {
		return Settings{}, err
	}
	s.audit(ctx, org, actor, "doc_retention.janitor", "janitor", map[string]any{"enabled": on})
	return st, nil
}

// Tick runs the janitor once over every enabled organization.
func (s *Service) Tick(ctx context.Context) {
	if s.OrgIDs == nil || s.Store == nil || s.Files == nil {
		return
	}
	ids, err := s.OrgIDs(ctx)
	if err != nil {
		s.log().Warn("docretention: list organizations", "err", err)
		return
	}
	every := s.Every
	if every <= 0 {
		every = 24 * time.Hour
	}
	for _, org := range ids {
		if ctx.Err() != nil {
			return
		}
		if s.Protected[org] {
			continue
		}
		st, err := s.Store.GetSettings(ctx, org)
		if err != nil || !st.Enabled {
			continue
		}
		if ok, err := s.Store.ClaimRun(ctx, org, s.now(), every); err != nil || !ok {
			continue
		}
		res, err := s.Run(ctx, org, "janitor")
		if err != nil {
			s.log().Warn("docretention: run", "org", org, "err", err)
			continue
		}
		if res.Trashed > 0 {
			s.log().Info("docretention: documents moved to the trash", "org", org, "files", res.Trashed)
		}
	}
}

// Start runs Tick every interval (default 1h) until ctx ends, after a short startup delay.
func (s *Service) Start(ctx context.Context, interval time.Duration) {
	if interval <= 0 {
		interval = time.Hour
	}
	go func() {
		select {
		case <-ctx.Done():
			return
		case <-time.After(3 * time.Minute):
		}
		t := time.NewTicker(interval)
		defer t.Stop()
		for {
			s.Tick(ctx)
			select {
			case <-ctx.Done():
				return
			case <-t.C:
			}
		}
	}()
}

// Summary shortens a text.
func Summary(s string, n int) string {
	s = strings.Join(strings.Fields(s), " ")
	if r := []rune(s); len(r) > n {
		return string(r[:n])
	}
	return s
}

func contains(l []string, x string) bool {
	for _, y := range l {
		if y == x {
			return true
		}
	}
	return false
}
