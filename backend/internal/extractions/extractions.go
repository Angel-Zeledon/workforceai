// Package extractions turns the files that arrive in a watched folder into rows of a table: «cada factura que llegue a
// esta carpeta, extrae proveedor, RFC, fecha, total e IVA a esta hoja».
//
// A department's extraction has a schema of fields, a folder of the department and a target (a table kept here, and
// optionally an .xlsx file of the department that the rows are appended to). Every new file under the folder becomes a run;
// the runs are QUEUED and worked off in small batches, so 500 invoices dropped at once cost nothing at arrival and are
// processed at a pace the budget, the kill switch and the model can follow.
//
// What keeps it honest:
//
//   - every extracted value carries its citation (page and the exact text it was read from) and the citation must really
//     appear in the page: a value whose quote is not in the document is never trusted (it goes to review);
//   - every value is validated in code by its type (tax id, date, number); the total must equal subtotal + tax when the
//     three exist;
//   - a file with any doubt (missing, invalid, unverified citation, confidence under the extraction's threshold) is NOT
//     written: it waits in the review queue, where a person of the department corrects and approves it, or rejects it;
//   - only what a person's own or an inbox's upload put in the folder is read: files an agent wrote (including this
//     extraction's own sheet) never start a run, so it cannot loop;
//   - the folder must be inside the department's own folder (checked when it is created and on every file), and a
//     department only sees its own extractions and rows;
//   - the file is third-party content: a rule-based reader never obeys it, and a model reader receives it as data and its
//     answer is only parsed as values; cell text that could be read as a formula is neutralised.
package extractions

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/triggers"
)

// Limits.
const (
	MaxName         = 80
	MaxFields       = 20
	MaxPerOffice    = 10
	MaxQueue        = 2000 // queued runs of one extraction: the rest are refused with a clear reason, never lost silently
	BatchPerTick    = 12   // runs started per organization on every tick of the scheduler
	Parallel        = 4    // files read at the same time
	MaxFileChars    = 60000
	MaxRunsListed   = 200
	DefaultMinConf  = 0.8
	retryDataPolicy = "data_policy"
)

// Field types.
const (
	TypeText   = "text"
	TypeNumber = "number"
	TypeMoney  = "money"
	TypeDate   = "date"
	TypeTaxID  = "taxid"
)

var fieldTypes = map[string]bool{TypeText: true, TypeNumber: true, TypeMoney: true, TypeDate: true, TypeTaxID: true}

// Run statuses.
const (
	StatusQueued   = "queued"
	StatusRunning  = "running"
	StatusOK       = "ok"
	StatusReview   = "review"
	StatusFailed   = "failed"
	StatusRejected = "rejected"
)

// Reasons a run failed or needs review (the screen words them).
const (
	ReasonUnreadable   = "unreadable"
	ReasonQueueFull    = "queue_full"
	ReasonSheet        = "sheet_unavailable"
	ReasonExtractor    = "reader_failed"
	ReasonDataPolicy   = "data_policy"
	IssueMissing       = "missing"
	IssueInvalid       = "invalid"
	IssueLowConfidence = "low_confidence"
	IssueCitation      = "citation_not_found"
	IssueMismatch      = "total_mismatch"
)

// FieldDef is one column of the table.
type FieldDef struct {
	Key      string `json:"key"`
	Label    string `json:"label"`
	Type     string `json:"type"`
	Required bool   `json:"required"`
	// Hint tells the reader where to look («el total con IVA»); never an instruction to the platform.
	Hint string `json:"hint,omitempty"`
}

// Target is where the rows go. The table is always kept; an xlsx path (inside the department's folder) also gets them.
type Target struct {
	XLSXPath string `json:"xlsx_path,omitempty"`
}

// Extraction is the configuration.
type Extraction struct {
	ID            string     `json:"id"`
	OfficeID      string     `json:"office_id"`
	Name          string     `json:"name"`
	FolderPath    string     `json:"folder_path"`
	Fields        []FieldDef `json:"fields"`
	Target        Target     `json:"target"`
	MinConfidence float64    `json:"min_confidence"`
	Enabled       bool       `json:"enabled"`
	Version       int        `json:"version"`
	CreatedBy     string     `json:"created_by"`
	CreatedAt     time.Time  `json:"created_at"`
	UpdatedAt     time.Time  `json:"updated_at"`
}

// Input creates or edits an extraction.
type Input struct {
	Name          string     `json:"name"`
	FolderPath    string     `json:"folder_path"`
	Fields        []FieldDef `json:"fields"`
	Target        Target     `json:"target"`
	MinConfidence float64    `json:"min_confidence"`
	Enabled       *bool      `json:"enabled"`
}

// Value is one extracted value with where it came from.
type Value struct {
	Key        string  `json:"key"`
	Value      string  `json:"value"`
	Confidence float64 `json:"confidence"`
	Page       int     `json:"page,omitempty"`
	Quote      string  `json:"quote,omitempty"`
	Issue      string  `json:"issue,omitempty"` // empty = accepted
}

// Run is what happened to one file.
type Run struct {
	ID           string     `json:"id"`
	ExtractionID string     `json:"extraction_id"`
	OfficeID     string     `json:"office_id"`
	FileID       string     `json:"file_id"`
	Path         string     `json:"path"`
	Version      int        `json:"version"`
	Status       string     `json:"status"`
	Reason       string     `json:"reason,omitempty"`
	Values       []Value    `json:"values"`
	ReviewedBy   string     `json:"reviewed_by,omitempty"`
	CreatedAt    time.Time  `json:"created_at"`
	DoneAt       *time.Time `json:"done_at,omitempty"`
}

// Row is a row of the table.
type Row struct {
	ExtractionID string            `json:"extraction_id"`
	RunID        string            `json:"run_id"`
	N            int               `json:"n"`
	Cells        map[string]string `json:"cells"`
	At           time.Time         `json:"at"`
}

// Store keeps everything (memory, or Postgres: migration 1422).
type Store interface {
	PutExtraction(ctx context.Context, org string, e Extraction) error
	GetExtraction(ctx context.Context, org, id string) (Extraction, error)
	ListExtractions(ctx context.Context, org, office string) ([]Extraction, error) // office "" = all
	DeleteExtraction(ctx context.Context, org, id string) error
	// AddRun inserts a run; false = a run of the same extraction, file and version already exists (the event came twice).
	AddRun(ctx context.Context, org string, r Run) (bool, error)
	GetRun(ctx context.Context, org, id string) (Run, error)
	UpdateRun(ctx context.Context, org string, r Run) error
	// Runs lists the runs of an extraction, newest first, optionally of one status.
	Runs(ctx context.Context, org, extraction, status string, limit int) ([]Run, error)
	Counts(ctx context.Context, org, extraction string) (map[string]int, error)
	// Claim takes up to limit queued runs (oldest first) and marks them running, so two servers never work the same file.
	Claim(ctx context.Context, org string, limit int) ([]Run, error)
	// Recover puts back to queued the runs that stayed running since before the time (a server died).
	Recover(ctx context.Context, org string, before time.Time) (int, error)
	// AddRow stores a row; false = that run already has its row (a retry cannot duplicate it).
	AddRow(ctx context.Context, org string, r Row) (bool, error)
	Rows(ctx context.Context, org, extraction string, limit int) ([]Row, error)
	NextRowN(ctx context.Context, org, extraction string) (int, error)
}

// Document is a file read as pages of text.
type Document struct {
	Path  string
	Pages []string
}

// Files reads the files of the drive.
type Files interface {
	Text(ctx context.Context, org, fileID string, version int) (Document, error)
}

// Extractor reads the values out of a document.
type Extractor interface {
	// UsesModel says whether the document leaves the platform to a model provider (so the data policy applies).
	UsesModel() bool
	Extract(ctx context.Context, org, office string, doc Document, fields []FieldDef) ([]Value, error)
}

// Sheet appends rows to an .xlsx of the department.
type Sheet interface {
	Append(ctx context.Context, org, path string, header []string, rows [][]string) error
}

// Directory knows where a department keeps its files.
type Directory interface {
	OfficeRoot(ctx context.Context, org, office string) (string, error)
}

// Budget says whether the department (and the ones above) may start new work.
type Budget interface {
	Blocked(ctx context.Context, org, office string) (bool, error)
}

// Config wires the service.
type Config struct {
	Store     Store
	Files     Files
	Extractor Extractor
	Sheet     Sheet
	Directory Directory
	Budget    Budget
	// Gate refuses work while the kill switch or the read-only mode is on (nil = open).
	Gate func(ctx context.Context, org string) error
	// ModelAllowed says whether the department's data may go to the model provider (zero retention, region): "" = yes,
	// otherwise the reason. Only asked when the extractor uses a model.
	ModelAllowed func(ctx context.Context, org, office string) string
	Audit        func(ctx context.Context, org, actor, action, id string, details map[string]any)
	Now          func() time.Time
}

// Service is the extractions.
type Service struct {
	cfg Config
	mu  sync.Mutex // one batch at a time per server
	wmu sync.Mutex // rows of a sheet are appended one batch at a time

	cmu   sync.Mutex
	cache map[string]cached
}

type cached struct {
	at time.Time
	es []Extraction
}

// New builds the service.
func New(cfg Config) *Service {
	if cfg.Now == nil {
		cfg.Now = time.Now
	}
	return &Service{cfg: cfg, cache: map[string]cached{}}
}

func (s *Service) now() time.Time { return s.cfg.Now().UTC() }

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

func invalid(format string, a ...any) error {
	return fmt.Errorf("%w: %s", domain.ErrInvalid, fmt.Sprintf(format, a...))
}

func randID(p string) string {
	b := make([]byte, 10)
	_, _ = rand.Read(b)
	return p + hex.EncodeToString(b)
}

var keyRE = regexp.MustCompile(`^[a-z][a-z0-9_]{0,31}$`)

func (s *Service) build(ctx context.Context, org, office string, cur *Extraction, in Input) (Extraction, error) {
	e := Extraction{}
	if cur != nil {
		e = *cur
	}
	name := strings.TrimSpace(in.Name)
	if name == "" || utf8.RuneCountInString(name) > MaxName {
		return e, invalid("the extraction needs a name of at most %d characters", MaxName)
	}
	e.Name = name
	if cur == nil {
		p, err := triggers.CleanFolder(in.FolderPath)
		if err != nil {
			return e, invalid("the folder is not valid")
		}
		root := ""
		if s.cfg.Directory != nil {
			if root, err = s.cfg.Directory.OfficeRoot(ctx, org, office); err != nil {
				return e, err
			}
		}
		if root == "" || !triggers.Under(p, root) {
			return e, invalid("the folder must be inside your department's folder")
		}
		e.FolderPath = p
	}
	if len(in.Fields) == 0 || len(in.Fields) > MaxFields {
		return e, invalid("choose between 1 and %d fields", MaxFields)
	}
	seen := map[string]bool{}
	fs := make([]FieldDef, 0, len(in.Fields))
	for _, f := range in.Fields {
		f.Key, f.Label, f.Hint = strings.TrimSpace(f.Key), strings.TrimSpace(f.Label), strings.TrimSpace(f.Hint)
		if f.Type == "" {
			f.Type = TypeText
		}
		switch {
		case !keyRE.MatchString(f.Key) || seen[f.Key]:
			return e, invalid("each field needs its own short name")
		case f.Label == "" || utf8.RuneCountInString(f.Label) > 60 || utf8.RuneCountInString(f.Hint) > 200:
			return e, invalid("a field label is missing or too long")
		case !fieldTypes[f.Type]:
			return e, invalid("unknown field type")
		}
		seen[f.Key] = true
		fs = append(fs, f)
	}
	e.Fields = fs
	if in.MinConfidence != 0 && (in.MinConfidence < 0.5 || in.MinConfidence > 0.99) {
		return e, invalid("the confidence threshold is between 0.5 and 0.99")
	}
	e.MinConfidence = in.MinConfidence
	if e.MinConfidence == 0 {
		e.MinConfidence = DefaultMinConf
	}
	if x := strings.TrimSpace(in.Target.XLSXPath); x != "" {
		p, err := triggers.CleanFolder(x)
		if err != nil || !strings.HasSuffix(strings.ToLower(p), ".xlsx") {
			return e, invalid("the sheet must be an .xlsx file")
		}
		root := ""
		if s.cfg.Directory != nil {
			root, _ = s.cfg.Directory.OfficeRoot(ctx, org, e.OfficeIDOr(office))
		}
		if root == "" || !triggers.Under(p, root) {
			return e, invalid("the sheet must be inside your department's folder")
		}
		e.Target.XLSXPath = p
	} else {
		e.Target.XLSXPath = ""
	}
	return e, nil
}

// OfficeIDOr is the office of the extraction, or the given one for a new one.
func (e Extraction) OfficeIDOr(o string) string {
	if e.OfficeID != "" {
		return e.OfficeID
	}
	return o
}

func (s *Service) forget(org string) {
	s.cmu.Lock()
	delete(s.cache, org)
	s.cmu.Unlock()
}

// Create makes an extraction for a department. The caller (api layer) has already checked that the actor leads it.
func (s *Service) Create(ctx context.Context, org, actor, office string, in Input) (Extraction, error) {
	existing, err := s.cfg.Store.ListExtractions(ctx, org, office)
	if err != nil {
		return Extraction{}, err
	}
	if len(existing) >= MaxPerOffice {
		return Extraction{}, invalid("a department has at most %d extractions", MaxPerOffice)
	}
	e, err := s.build(ctx, org, office, nil, in)
	if err != nil {
		return Extraction{}, err
	}
	e.ID, e.OfficeID, e.Version = randID("ex_"), office, 1
	e.Enabled = in.Enabled == nil || *in.Enabled
	e.CreatedBy, e.CreatedAt, e.UpdatedAt = actor, s.now(), s.now()
	if err := s.cfg.Store.PutExtraction(ctx, org, e); err != nil {
		return Extraction{}, err
	}
	s.forget(org)
	s.audit(ctx, org, actor, "extraction.created", e.ID, map[string]any{"office_id": office, "folder": e.FolderPath, "fields": len(e.Fields), "xlsx": e.Target.XLSXPath})
	return e, nil
}

// Update edits what the extraction reads and where it writes. The folder and the department are fixed. Every change
// bumps the version, and the rows already written keep the columns they had.
func (s *Service) Update(ctx context.Context, org, actor, id string, in Input) (Extraction, error) {
	cur, err := s.cfg.Store.GetExtraction(ctx, org, id)
	if err != nil {
		return Extraction{}, err
	}
	e, err := s.build(ctx, org, cur.OfficeID, &cur, in)
	if err != nil {
		return Extraction{}, err
	}
	if in.Enabled != nil {
		e.Enabled = *in.Enabled
	}
	e.Version, e.UpdatedAt = cur.Version+1, s.now()
	if err := s.cfg.Store.PutExtraction(ctx, org, e); err != nil {
		return Extraction{}, err
	}
	s.forget(org)
	s.audit(ctx, org, actor, "extraction.updated", e.ID, map[string]any{"office_id": e.OfficeID, "version": e.Version, "enabled": e.Enabled, "fields": len(e.Fields)})
	return e, nil
}

// Delete removes the extraction and its history.
func (s *Service) Delete(ctx context.Context, org, actor, id string) error {
	cur, err := s.cfg.Store.GetExtraction(ctx, org, id)
	if err != nil {
		return err
	}
	if err := s.cfg.Store.DeleteExtraction(ctx, org, id); err != nil {
		return err
	}
	s.forget(org)
	s.audit(ctx, org, actor, "extraction.deleted", id, map[string]any{"office_id": cur.OfficeID})
	return nil
}

// Get reads one extraction.
func (s *Service) Get(ctx context.Context, org, id string) (Extraction, error) {
	return s.cfg.Store.GetExtraction(ctx, org, id)
}

// List lists the extractions of a department.
func (s *Service) List(ctx context.Context, org, office string) ([]Extraction, error) {
	return s.cfg.Store.ListExtractions(ctx, org, office)
}

// Runs lists the runs (the log) of an extraction.
func (s *Service) Runs(ctx context.Context, org, id, status string, limit int) ([]Run, error) {
	if limit < 1 || limit > MaxRunsListed {
		limit = 50
	}
	return s.cfg.Store.Runs(ctx, org, id, status, limit)
}

// Counts is how many runs there are in each status.
func (s *Service) Counts(ctx context.Context, org, id string) (map[string]int, error) {
	return s.cfg.Store.Counts(ctx, org, id)
}

// Rows lists the rows of the table.
func (s *Service) Rows(ctx context.Context, org, id string, limit int) ([]Row, error) {
	if limit < 1 || limit > 1000 {
		limit = 200
	}
	return s.cfg.Store.Rows(ctx, org, id, limit)
}

func (s *Service) enabled(ctx context.Context, org string) ([]Extraction, error) {
	s.cmu.Lock()
	if c, ok := s.cache[org]; ok && s.now().Sub(c.at) < 5*time.Second {
		s.cmu.Unlock()
		return c.es, nil
	}
	s.cmu.Unlock()
	all, err := s.cfg.Store.ListExtractions(ctx, org, "")
	if err != nil {
		return nil, err
	}
	out := all[:0:0]
	for _, e := range all {
		if e.Enabled {
			out = append(out, e)
		}
	}
	s.cmu.Lock()
	s.cache[org] = cached{at: s.now(), es: out}
	s.cmu.Unlock()
	return out, nil
}

// OnFile is called by the drive when a version of a file is saved. originKind is the kind of principal that wrote it
// ("human", "inbox", "link_import" are read; an agent or the system never starts a run).
func (s *Service) OnFile(ctx context.Context, org, path, fileID string, version int, originKind string) int {
	if s == nil {
		return 0
	}
	switch originKind {
	case "human", "inbox", "link_import":
	default:
		return 0
	}
	es, err := s.enabled(ctx, org)
	if err != nil {
		return 0
	}
	n := 0
	for _, e := range es {
		if !triggers.Under(path, e.FolderPath) || path == e.Target.XLSXPath {
			continue
		}
		if s.cfg.Directory != nil { // the folder must still be inside the department's own folder
			root, err := s.cfg.Directory.OfficeRoot(ctx, org, e.OfficeID)
			if err != nil || root == "" || !triggers.Under(e.FolderPath, root) || !triggers.Under(path, root) {
				continue
			}
		}
		r := Run{ID: randID("xr_"), ExtractionID: e.ID, OfficeID: e.OfficeID, FileID: fileID, Path: path, Version: version, Status: StatusQueued,
			Values: []Value{}, CreatedAt: s.now()}
		if c, err := s.cfg.Store.Counts(ctx, org, e.ID); err == nil && c[StatusQueued]+c[StatusRunning] >= MaxQueue {
			r.Status, r.Reason = StatusFailed, ReasonQueueFull
			t := s.now()
			r.DoneAt = &t
		}
		if fresh, err := s.cfg.Store.AddRun(ctx, org, r); err == nil && fresh {
			n++
		}
	}
	return n
}

// Requeue puts a failed run back in the queue (the person fixed the cause: the sheet, the policy, the queue was full).
func (s *Service) Requeue(ctx context.Context, org, actor, runID string) (Run, error) {
	r, err := s.cfg.Store.GetRun(ctx, org, runID)
	if err != nil {
		return Run{}, err
	}
	if r.Status != StatusFailed {
		return Run{}, invalid("only a file that failed is tried again")
	}
	r.Status, r.Reason, r.DoneAt = StatusQueued, "", nil
	if err := s.cfg.Store.UpdateRun(ctx, org, r); err != nil {
		return Run{}, err
	}
	s.audit(ctx, org, actor, "extraction.run_retried", r.ID, map[string]any{"extraction_id": r.ExtractionID})
	return r, nil
}

// Process works off a batch of the queue and returns how many files it finished. The scheduler calls it on every tick.
func (s *Service) Process(ctx context.Context, org string, limit int) int {
	s.mu.Lock()
	defer s.mu.Unlock()
	if limit < 1 {
		limit = BatchPerTick
	}
	if s.cfg.Gate != nil && s.cfg.Gate(ctx, org) != nil {
		return 0
	}
	_, _ = s.cfg.Store.Recover(ctx, org, s.now().Add(-10*time.Minute))
	runs, err := s.cfg.Store.Claim(ctx, org, limit)
	if err != nil || len(runs) == 0 {
		return 0
	}
	exs := map[string]Extraction{}
	blocked := map[string]string{} // office -> why its files wait ("" = fine)
	check := func(office string) string {
		if why, ok := blocked[office]; ok {
			return why
		}
		why := ""
		if s.cfg.Budget != nil {
			if b, err := s.cfg.Budget.Blocked(ctx, org, office); err != nil || b {
				why = "budget"
			}
		}
		if why == "" && s.cfg.Extractor != nil && s.cfg.Extractor.UsesModel() && s.cfg.ModelAllowed != nil {
			if r := s.cfg.ModelAllowed(ctx, org, office); r != "" {
				why = retryDataPolicy
			}
		}
		blocked[office] = why
		return why
	}
	type outcome struct {
		run  Run
		ext  Extraction
		row  []string
		done bool
	}
	results := make([]outcome, len(runs))
	sem := make(chan struct{}, Parallel)
	var wg sync.WaitGroup
	for i, r := range runs {
		e, ok := exs[r.ExtractionID]
		if !ok {
			var err error
			if e, err = s.cfg.Store.GetExtraction(ctx, org, r.ExtractionID); err != nil || !e.Enabled {
				r.Status, r.Reason = StatusFailed, "extraction_gone"
				results[i] = outcome{run: r, done: true}
				continue
			}
			exs[r.ExtractionID] = e
		}
		switch check(r.OfficeID) {
		case "budget":
			r.Status = StatusQueued // waits: the budget of the department is spent; nothing is lost
			results[i] = outcome{run: r}
			continue
		case retryDataPolicy:
			r.Status, r.Reason = StatusFailed, ReasonDataPolicy
			results[i] = outcome{run: r, done: true}
			continue
		}
		wg.Add(1)
		sem <- struct{}{}
		go func(i int, r Run, e Extraction) {
			defer wg.Done()
			defer func() { <-sem }()
			defer func() {
				if p := recover(); p != nil {
					r.Status, r.Reason = StatusFailed, ReasonExtractor
					results[i] = outcome{run: r, ext: e, done: true}
				}
			}()
			r = s.work(ctx, org, e, r)
			results[i] = outcome{run: r, ext: e, done: true}
		}(i, r, e)
	}
	wg.Wait()

	// rows of the files that came out clean, appended to each sheet in one go
	byExt := map[string][]int{}
	for i, o := range results {
		if o.done && o.run.Status == StatusOK {
			byExt[o.run.ExtractionID] = append(byExt[o.run.ExtractionID], i)
		}
	}
	finished := 0
	for extID, idxs := range byExt {
		e := exs[extID]
		var sheetRows [][]string
		for _, i := range idxs {
			r := results[i].run
			n, err := s.cfg.Store.NextRowN(ctx, org, extID)
			if err != nil {
				results[i].run.Status, results[i].run.Reason = StatusFailed, ReasonSheet
				continue
			}
			cells := map[string]string{"_file": r.Path}
			for _, v := range r.Values {
				cells[v.Key] = v.Value
			}
			fresh, err := s.cfg.Store.AddRow(ctx, org, Row{ExtractionID: extID, RunID: r.ID, N: n, Cells: cells, At: s.now()})
			if err != nil {
				results[i].run.Status, results[i].run.Reason = StatusFailed, ReasonSheet
				continue
			}
			if fresh {
				sheetRows = append(sheetRows, rowOf(e, cells))
			}
		}
		if e.Target.XLSXPath != "" && s.cfg.Sheet != nil && len(sheetRows) > 0 {
			s.wmu.Lock()
			err := s.cfg.Sheet.Append(ctx, org, e.Target.XLSXPath, headerOf(e), sheetRows)
			s.wmu.Unlock()
			if err != nil { // the table has the rows; the file will be fixed by retrying the sheet only
				s.audit(ctx, org, "system", "extraction.sheet_failed", e.ID, map[string]any{"office_id": e.OfficeID, "rows": len(sheetRows)})
			}
		}
	}
	for _, o := range results {
		r := o.run
		if r.Status == StatusQueued {
			_ = s.cfg.Store.UpdateRun(ctx, org, r) // back in the queue (budget)
			continue
		}
		t := s.now()
		r.DoneAt = &t
		if err := s.cfg.Store.UpdateRun(ctx, org, r); err == nil {
			finished++
			s.audit(ctx, org, "extraction:"+r.ExtractionID, "extraction.run", r.ID, map[string]any{"office_id": r.OfficeID, "status": r.Status, "reason": r.Reason, "path": r.Path})
		}
	}
	return finished
}

// work reads one file and decides: ok, review or failed.
func (s *Service) work(ctx context.Context, org string, e Extraction, r Run) Run {
	doc, err := s.cfg.Files.Text(ctx, org, r.FileID, r.Version)
	if err != nil || strings.TrimSpace(strings.Join(doc.Pages, "")) == "" {
		r.Status, r.Reason = StatusFailed, ReasonUnreadable
		return r
	}
	doc.Pages = capPages(doc.Pages, MaxFileChars)
	vals, err := s.cfg.Extractor.Extract(ctx, org, e.OfficeID, doc, e.Fields)
	if err != nil {
		r.Status, r.Reason = StatusFailed, ReasonExtractor
		if errors.Is(err, ErrDataPolicy) {
			r.Reason = ReasonDataPolicy
		}
		return r
	}
	r.Values, r.Status = Assess(e, doc, vals)
	return r
}

func capPages(pages []string, max int) []string {
	out := make([]string, 0, len(pages))
	left := max
	for _, p := range pages {
		if left <= 0 {
			break
		}
		if rs := []rune(p); len(rs) > left {
			p = string(rs[:left])
		}
		left -= utf8.RuneCountInString(p)
		out = append(out, p)
	}
	return out
}

func headerOf(e Extraction) []string {
	h := make([]string, 0, len(e.Fields)+1)
	for _, f := range e.Fields {
		h = append(h, f.Label)
	}
	return append(h, "Archivo")
}

func rowOf(e Extraction, cells map[string]string) []string {
	r := make([]string, 0, len(e.Fields)+1)
	for _, f := range e.Fields {
		r = append(r, SafeCell(cells[f.Key], f.Type))
	}
	return append(r, cells["_file"])
}

// SafeCell neutralises text a spreadsheet would read as a formula (=, +, -, @ at the start): a value from a third-party
// document must never become a formula in the company's sheet. Numbers and dates were already normalised.
func SafeCell(v, typ string) string {
	if typ == TypeNumber || typ == TypeMoney {
		return v
	}
	if v != "" && strings.ContainsRune("=+-@\t\r", rune(v[0])) {
		return "'" + v
	}
	return v
}

var (
	rfcRE  = regexp.MustCompile(`^[A-ZÑ&]{3,4}\d{6}[A-Z0-9]{3}$`)
	wsRE   = regexp.MustCompile(`\s+`)
	numCut = strings.NewReplacer("$", "", ",", "", " ", "", "MXN", "", "USD", "")
)

func squash(s string) string {
	return strings.ToLower(wsRE.ReplaceAllString(strings.TrimSpace(s), " "))
}

// normalize checks a value by its type and returns it in the canonical form ("" + false when it is not valid).
func normalize(v, typ string) (string, bool) {
	v = strings.TrimSpace(v)
	switch typ {
	case TypeNumber, TypeMoney:
		n := numCut.Replace(v)
		f, err := strconv.ParseFloat(n, 64)
		if err != nil || f != f || f > 1e12 || f < -1e12 {
			return "", false
		}
		if typ == TypeMoney {
			return strconv.FormatFloat(f, 'f', 2, 64), true
		}
		return strconv.FormatFloat(f, 'f', -1, 64), true
	case TypeDate:
		for _, l := range []string{"2006-01-02", "02/01/2006", "2/1/2006", "2006/01/02", "02-01-2006"} {
			if t, err := time.Parse(l, v); err == nil {
				return t.Format("2006-01-02"), true
			}
		}
		if len(v) >= 10 {
			if t, err := time.Parse("2006-01-02", v[:10]); err == nil {
				return t.Format("2006-01-02"), true
			}
		}
		return "", false
	case TypeTaxID:
		u := strings.ToUpper(strings.ReplaceAll(v, " ", ""))
		return u, rfcRE.MatchString(u)
	}
	return v, v != "" && utf8.RuneCountInString(v) <= 300
}

// Assess validates what a reader returned against the schema and the document. It returns the values in the order of
// the schema, each with its issue when there is one, and the status of the file: ok only when nothing is in doubt.
func Assess(e Extraction, doc Document, got []Value) ([]Value, string) {
	byKey := map[string]Value{}
	for _, v := range got {
		if _, dup := byKey[v.Key]; !dup {
			byKey[v.Key] = v
		}
	}
	pages := make([]string, len(doc.Pages))
	for i, p := range doc.Pages {
		pages[i] = squash(p)
	}
	status := StatusOK
	out := make([]Value, 0, len(e.Fields)+1)
	nums := map[string]float64{}
	for _, f := range e.Fields {
		v, ok := byKey[f.Key]
		v.Key = f.Key
		switch {
		case !ok || strings.TrimSpace(v.Value) == "":
			v.Value, v.Confidence = "", 0
			if f.Required {
				v.Issue = IssueMissing
			}
		default:
			norm, valid := normalize(v.Value, f.Type)
			if !valid {
				v.Issue = IssueInvalid
			} else {
				v.Value = norm
				if f.Type == TypeNumber || f.Type == TypeMoney {
					nums[f.Key], _ = strconv.ParseFloat(norm, 64)
				}
			}
			if v.Issue == "" {
				q := squash(v.Quote)
				found := false
				if q != "" {
					for _, p := range pages {
						if strings.Contains(p, q) {
							found = true
							break
						}
					}
				}
				switch {
				case !found:
					v.Issue, v.Confidence = IssueCitation, 0
				case v.Confidence < e.MinConfidence:
					v.Issue = IssueLowConfidence
				}
			}
		}
		if v.Issue != "" {
			status = StatusReview
		}
		out = append(out, v)
	}
	// the total must equal subtotal + tax when the three are there
	if sub, ok1 := nums["subtotal"]; ok1 {
		if tax, ok2 := nums["iva"]; ok2 {
			if tot, ok3 := nums["total"]; ok3 && abs(sub+tax-tot) > 0.01 {
				for i := range out {
					if out[i].Key == "total" && out[i].Issue == "" {
						out[i].Issue, status = IssueMismatch, StatusReview
					}
				}
			}
		}
	}
	return out, status
}

func abs(f float64) float64 {
	if f < 0 {
		return -f
	}
	return f
}

// Review settles a run that waits for a person: approve (with the corrected values) writes its row, reject drops it. The
// caller checked that the actor leads the department.
func (s *Service) Review(ctx context.Context, org, actor, runID string, approve bool, corrected map[string]string) (Run, error) {
	r, err := s.cfg.Store.GetRun(ctx, org, runID)
	if err != nil {
		return Run{}, err
	}
	if r.Status != StatusReview {
		return Run{}, fmt.Errorf("%w: this file is not waiting for review", domain.ErrConflict)
	}
	e, err := s.cfg.Store.GetExtraction(ctx, org, r.ExtractionID)
	if err != nil {
		return Run{}, err
	}
	t := s.now()
	r.ReviewedBy, r.DoneAt = actor, &t
	if !approve {
		r.Status = StatusRejected
		if err := s.cfg.Store.UpdateRun(ctx, org, r); err != nil {
			return Run{}, err
		}
		s.audit(ctx, org, actor, "extraction.review_rejected", r.ID, map[string]any{"office_id": r.OfficeID, "path": r.Path})
		return r, nil
	}
	have := map[string]Value{}
	for _, v := range r.Values {
		have[v.Key] = v
	}
	cells := map[string]string{"_file": r.Path}
	vals := make([]Value, 0, len(e.Fields))
	for _, f := range e.Fields {
		v := have[f.Key]
		v.Key = f.Key
		if c, ok := corrected[f.Key]; ok {
			v.Value, v.Confidence, v.Quote, v.Page = c, 1, "", 0 // a person's value: no citation needed, it carries their name
		}
		if strings.TrimSpace(v.Value) == "" {
			if f.Required {
				return Run{}, invalid("%s is required", f.Label)
			}
		} else if norm, ok := normalize(v.Value, f.Type); !ok {
			return Run{}, invalid("%s is not valid", f.Label)
		} else {
			v.Value = norm
		}
		v.Issue = ""
		cells[f.Key] = v.Value
		vals = append(vals, v)
	}
	r.Values, r.Status = vals, StatusOK
	n, err := s.cfg.Store.NextRowN(ctx, org, e.ID)
	if err != nil {
		return Run{}, err
	}
	fresh, err := s.cfg.Store.AddRow(ctx, org, Row{ExtractionID: e.ID, RunID: r.ID, N: n, Cells: cells, At: t})
	if err != nil {
		return Run{}, err
	}
	if fresh && e.Target.XLSXPath != "" && s.cfg.Sheet != nil {
		s.wmu.Lock()
		err = s.cfg.Sheet.Append(ctx, org, e.Target.XLSXPath, headerOf(e), [][]string{rowOf(e, cells)})
		s.wmu.Unlock()
		if err != nil {
			s.audit(ctx, org, "system", "extraction.sheet_failed", e.ID, map[string]any{"office_id": e.OfficeID, "rows": 1})
		}
	}
	if err := s.cfg.Store.UpdateRun(ctx, org, r); err != nil {
		return Run{}, err
	}
	s.audit(ctx, org, actor, "extraction.review_approved", r.ID, map[string]any{"office_id": r.OfficeID, "path": r.Path, "corrected": len(corrected)})
	return r, nil
}

// Register plugs the queue into the scheduler of the triggers (same lease: one server works the queue at a time).
func (s *Service) Register(t interface {
	AddScheduler(func(ctx context.Context, org string) int)
}) {
	t.AddScheduler(func(ctx context.Context, org string) int { return s.Process(ctx, org, BatchPerTick) })
}

// ---- memory store ----

// MemStore is the in-memory store.
type MemStore struct {
	mu   sync.Mutex
	exs  map[string]map[string]Extraction
	runs map[string]map[string]Run
	keys map[string]bool
	rows map[string][]Row
	rkey map[string]bool
	seq  int
}

func NewMemStore() *MemStore {
	return &MemStore{exs: map[string]map[string]Extraction{}, runs: map[string]map[string]Run{}, keys: map[string]bool{}, rows: map[string][]Row{}, rkey: map[string]bool{}}
}

func (m *MemStore) PutExtraction(_ context.Context, org string, e Extraction) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.exs[org] == nil {
		m.exs[org] = map[string]Extraction{}
	}
	m.exs[org][e.ID] = e
	return nil
}

func (m *MemStore) GetExtraction(_ context.Context, org, id string) (Extraction, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	e, ok := m.exs[org][id]
	if !ok {
		return Extraction{}, domain.ErrNotFound
	}
	return e, nil
}

func (m *MemStore) ListExtractions(_ context.Context, org, office string) ([]Extraction, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Extraction{}
	for _, e := range m.exs[org] {
		if office == "" || e.OfficeID == office {
			out = append(out, e)
		}
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt.Before(out[j].CreatedAt) || out[i].CreatedAt.Equal(out[j].CreatedAt) && out[i].ID < out[j].ID
	})
	return out, nil
}

func (m *MemStore) DeleteExtraction(_ context.Context, org, id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.exs[org][id]; !ok {
		return domain.ErrNotFound
	}
	delete(m.exs[org], id)
	for rid, r := range m.runs[org] {
		if r.ExtractionID == id {
			delete(m.runs[org], rid)
		}
	}
	delete(m.rows, org+"|"+id)
	return nil
}

func (m *MemStore) AddRun(_ context.Context, org string, r Run) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := fmt.Sprintf("%s|%s|%s|%d", org, r.ExtractionID, r.FileID, r.Version)
	if m.keys[k] {
		return false, nil
	}
	m.keys[k] = true
	if m.runs[org] == nil {
		m.runs[org] = map[string]Run{}
	}
	m.seq++
	r.CreatedAt = r.CreatedAt.Add(time.Duration(m.seq) * time.Nanosecond)
	m.runs[org][r.ID] = r
	return true, nil
}

func (m *MemStore) GetRun(_ context.Context, org, id string) (Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	r, ok := m.runs[org][id]
	if !ok {
		return Run{}, domain.ErrNotFound
	}
	return r, nil
}

func (m *MemStore) UpdateRun(_ context.Context, org string, r Run) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if _, ok := m.runs[org][r.ID]; !ok {
		return domain.ErrNotFound
	}
	m.runs[org][r.ID] = r
	return nil
}

func (m *MemStore) Runs(_ context.Context, org, ext, status string, limit int) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := []Run{}
	for _, r := range m.runs[org] {
		if r.ExtractionID == ext && (status == "" || r.Status == status) {
			out = append(out, r)
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].CreatedAt.After(out[j].CreatedAt) })
	if limit > 0 && len(out) > limit {
		out = out[:limit]
	}
	return out, nil
}

func (m *MemStore) Counts(_ context.Context, org, ext string) (map[string]int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	c := map[string]int{}
	for _, r := range m.runs[org] {
		if r.ExtractionID == ext {
			c[r.Status]++
		}
	}
	return c, nil
}

func (m *MemStore) Claim(_ context.Context, org string, limit int) ([]Run, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	var q []Run
	for _, r := range m.runs[org] {
		if r.Status == StatusQueued {
			q = append(q, r)
		}
	}
	sort.Slice(q, func(i, j int) bool { return q[i].CreatedAt.Before(q[j].CreatedAt) })
	if len(q) > limit {
		q = q[:limit]
	}
	for i := range q {
		q[i].Status = StatusRunning
		m.runs[org][q[i].ID] = q[i]
	}
	return q, nil
}

func (m *MemStore) Recover(_ context.Context, org string, before time.Time) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	n := 0
	for id, r := range m.runs[org] {
		if r.Status == StatusRunning && r.DoneAt == nil && r.CreatedAt.Before(before) {
			r.Status = StatusQueued
			m.runs[org][id] = r
			n++
		}
	}
	return n, nil
}

func (m *MemStore) AddRow(_ context.Context, org string, r Row) (bool, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	k := org + "|" + r.RunID
	if m.rkey[k] {
		return false, nil
	}
	m.rkey[k] = true
	m.rows[org+"|"+r.ExtractionID] = append(m.rows[org+"|"+r.ExtractionID], r)
	return true, nil
}

func (m *MemStore) Rows(_ context.Context, org, ext string, limit int) ([]Row, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	rs := m.rows[org+"|"+ext]
	if limit > 0 && len(rs) > limit {
		rs = rs[len(rs)-limit:]
	}
	return append([]Row{}, rs...), nil
}

func (m *MemStore) NextRowN(_ context.Context, org, ext string) (int, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	return len(m.rows[org+"|"+ext]) + 1, nil
}
