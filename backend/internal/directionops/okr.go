package directionops

import (
	"context"
	"errors"
	"math"
	"sort"
	"strings"
	"time"

	"aiworkforce/backend/internal/bizrec"
)

// Source kinds of a key result (C6). The value is read from where the data is, as the person who asks: a person who
// cannot read the file or the connection cannot make it the source of a key result, nor see the value it gives.
const (
	SrcManual    = "manual"
	SrcDriveCell = "drive_cell" // a cell of a spreadsheet of the drive: Ref = path, Sheet, Cell
	SrcOutcome   = "outcome"    // a measure of the agents' work (outcomes): Ref = metric
	SrcUsage     = "usage"      // adoption and usage: Ref = metric
	SrcConnector = "connector"  // a read-only query on a company connection: Ref = connection id, Query
)

// StaleDays is how long a key result may go without a check-in before it is reported «sin actualizar».
const StaleDays = 14

// ErrNoAccess means the person cannot read the data source.
var ErrNoAccess = errors.New("no access to the data source")

// Source is where the current value of a key result comes from.
type Source struct {
	Kind  string `json:"kind"`
	Ref   string `json:"ref,omitempty"`
	Sheet string `json:"sheet,omitempty"`
	Cell  string `json:"cell,omitempty"`
	Query string `json:"query,omitempty"`
}

// SourceReader reads the data behind a key result under the permissions of the person. The implementation lives in
// the server wiring (drive with the person's access, outcomes, connections).
type SourceReader interface {
	// Can says whether the person may read the source (checked when it is attached and when a value is shown).
	Can(ctx context.Context, org string, a bizrec.Actor, s Source) bool
	// Read returns the current value; ErrNoAccess when the person may not read it.
	Read(ctx context.Context, org string, a bizrec.Actor, s Source) (float64, error)
}

// Objective is something the department wants to achieve this period; it may hang from an objective of the office
// above (company → department → subdepartment) and its progress rolls up.
type Objective struct {
	ID        string    `json:"id"`
	OfficeID  string    `json:"office_id,omitempty"`
	ParentID  string    `json:"parent_id,omitempty"`
	Title     string    `json:"title"`
	Period    string    `json:"period"`
	Owner     string    `json:"owner,omitempty"`
	Status    string    `json:"status"` // active | closed
	CreatedBy string    `json:"created_by"`
	CreatedAt time.Time `json:"created_at"`
}

// KeyResult is a measurable result of an objective.
type KeyResult struct {
	ID          string     `json:"id"`
	ObjectiveID string     `json:"objective_id"`
	OfficeID    string     `json:"office_id,omitempty"`
	Title       string     `json:"title"`
	Metric      string     `json:"metric"`
	Unit        string     `json:"unit,omitempty"`
	Start       float64    `json:"start"`
	Target      float64    `json:"target"`
	Current     float64    `json:"current"`
	Source      Source     `json:"source"`
	Owner       string     `json:"owner,omitempty"`
	Confidence  string     `json:"confidence,omitempty"` // green | yellow | red
	Score       *float64   `json:"score,omitempty"`      // 0-1 when the objective closed
	LastCheckin *time.Time `json:"last_checkin,omitempty"`
	CreatedBy   string     `json:"created_by"`
	CreatedAt   time.Time  `json:"created_at"`
	// filled when listing
	Progress float64 `json:"progress"`
	Stale    bool    `json:"stale"`
	Hidden   bool    `json:"value_hidden,omitempty"` // the viewer cannot read the data source: the value is not shown
}

// Checkin is one update of a key result.
type Checkin struct {
	ID         string    `json:"id"`
	KRID       string    `json:"kr_id"`
	Value      float64   `json:"value"`
	Confidence string    `json:"confidence"`
	Comment    string    `json:"comment,omitempty"`
	Auto       bool      `json:"from_source"` // the value was read from the data source and the person confirmed it
	By         string    `json:"by"`
	At         time.Time `json:"at"`
}

// Progress is how far the key result went from its start to its target (0-1); it works for metrics that must go down.
func Progress(start, target, current float64) float64 {
	if target == start {
		if current == target {
			return 1
		}
		return 0
	}
	p := (current - start) / (target - start)
	return math.Max(0, math.Min(1, p))
}

func objOf(r bizrec.Record) Objective {
	var o Objective
	_ = r.Decode(&o)
	o.ID, o.OfficeID, o.ParentID, o.Status, o.CreatedBy, o.CreatedAt = r.ID, r.OfficeID, r.ParentID, r.Status, r.CreatedBy, r.CreatedAt
	return o
}

func krOf(r bizrec.Record) KeyResult {
	var k KeyResult
	_ = r.Decode(&k)
	k.ID, k.OfficeID, k.ObjectiveID, k.CreatedBy, k.CreatedAt = r.ID, r.OfficeID, r.ParentID, r.CreatedBy, r.CreatedAt
	return k
}

func ckOf(r bizrec.Record) Checkin {
	var c Checkin
	_ = r.Decode(&c)
	c.ID, c.KRID, c.At, c.By = r.ID, r.ParentID, r.CreatedAt, r.CreatedBy
	return c
}

// ObjectiveInput creates an objective.
type ObjectiveInput struct {
	OfficeID string `json:"office_id"`
	ParentID string `json:"parent_id"`
	Title    string `json:"title"`
	Period   string `json:"period"`
	Owner    string `json:"owner"`
}

func (s *Service) putObj(ctx context.Context, org string, o Objective) error {
	r := bizrec.Record{ID: o.ID, Kind: bizrec.KindObjective, OfficeID: o.OfficeID, ParentID: o.ParentID, Status: o.Status, CreatedBy: o.CreatedBy, CreatedAt: o.CreatedAt, UpdatedAt: s.Clock()}
	if err := r.Encode(o); err != nil {
		return err
	}
	return s.Store.Put(ctx, org, r)
}

// CreateObjective adds an objective (the leader of the office; the administrators for the company's).
func (s *Service) CreateObjective(ctx context.Context, org string, a bizrec.Actor, in ObjectiveInput) (Objective, error) {
	v := s.View(ctx, org)
	if !v.Lead(a, in.OfficeID) {
		return Objective{}, bizrec.Forbidden("objectives are set by the leader of the office")
	}
	title, err := s.Clean("title", in.Title, 200, true)
	if err != nil {
		return Objective{}, err
	}
	period, err := s.Clean("period", in.Period, 40, true)
	if err != nil {
		return Objective{}, err
	}
	owner, err := s.Clean("owner", in.Owner, 80, false)
	if err != nil {
		return Objective{}, err
	}
	if in.ParentID != "" {
		pr, _, err := s.Load(ctx, org, a, bizrec.KindObjective, in.ParentID)
		if err != nil {
			return Objective{}, bizrec.Invalid("the objective above does not exist")
		}
		if m := v.Model(); m != nil && pr.OfficeID != in.OfficeID && !v.Applies(pr.OfficeID, in.OfficeID) {
			return Objective{}, bizrec.Invalid("an objective hangs from one of the office above it")
		}
	}
	o := Objective{ID: bizrec.NewID(), OfficeID: in.OfficeID, ParentID: in.ParentID, Title: title, Period: period, Owner: owner, Status: "active", CreatedBy: a.ID, CreatedAt: s.Clock()}
	if err := s.putObj(ctx, org, o); err != nil {
		return Objective{}, err
	}
	s.Log(ctx, org, a, "okr.objective", o.ID, map[string]any{"office_id": o.OfficeID})
	return o, nil
}

// KRInput adds a key result to an objective.
type KRInput struct {
	ObjectiveID string  `json:"objective_id"`
	Title       string  `json:"title"`
	Metric      string  `json:"metric"`
	Unit        string  `json:"unit"`
	Start       float64 `json:"start"`
	Target      float64 `json:"target"`
	Source      Source  `json:"source"`
	Owner       string  `json:"owner"`
}

func (s *Service) validSource(src Source) error {
	switch src.Kind {
	case "", SrcManual:
		return nil
	case SrcDriveCell:
		if strings.TrimSpace(src.Ref) == "" || strings.TrimSpace(src.Cell) == "" {
			return bizrec.Invalid("a spreadsheet source needs the file and the cell")
		}
	case SrcOutcome, SrcUsage:
		if strings.TrimSpace(src.Ref) == "" {
			return bizrec.Invalid("this source needs the metric")
		}
	case SrcConnector:
		if strings.TrimSpace(src.Ref) == "" || strings.TrimSpace(src.Query) == "" {
			return bizrec.Invalid("a connection source needs the connection and the query")
		}
	default:
		return bizrec.Invalid("the data source is not valid")
	}
	return nil
}

// CreateKeyResult adds a key result. A source other than manual must be readable by the person who attaches it.
func (s *Service) CreateKeyResult(ctx context.Context, org string, a bizrec.Actor, in KRInput) (KeyResult, error) {
	pr, v, err := s.Load(ctx, org, a, bizrec.KindObjective, in.ObjectiveID)
	if err != nil {
		return KeyResult{}, err
	}
	if !v.Lead(a, pr.OfficeID) {
		return KeyResult{}, bizrec.Forbidden("key results are set by the leader of the office")
	}
	title, err := s.Clean("title", in.Title, 200, true)
	if err != nil {
		return KeyResult{}, err
	}
	metric, err := s.Clean("metric", in.Metric, 120, true)
	if err != nil {
		return KeyResult{}, err
	}
	if in.Start == in.Target {
		return KeyResult{}, bizrec.Invalid("the target must differ from the start")
	}
	if err := s.validSource(in.Source); err != nil {
		return KeyResult{}, err
	}
	if in.Source.Kind == "" {
		in.Source.Kind = SrcManual
	}
	if in.Source.Kind != SrcManual {
		if s.Sources == nil || !s.Sources.Can(ctx, org, a, in.Source) {
			return KeyResult{}, bizrec.Forbidden("you cannot read that data source, so it cannot feed this key result")
		}
	}
	owner, err := s.Clean("owner", in.Owner, 80, false)
	if err != nil {
		return KeyResult{}, err
	}
	unit, _ := s.Clean("unit", in.Unit, 20, false)
	k := KeyResult{ID: bizrec.NewID(), ObjectiveID: pr.ID, OfficeID: pr.OfficeID, Title: title, Metric: metric, Unit: unit, Start: in.Start, Target: in.Target, Current: in.Start,
		Source: in.Source, Owner: owner, CreatedBy: a.ID, CreatedAt: s.Clock()}
	if err := s.putKR(ctx, org, k); err != nil {
		return KeyResult{}, err
	}
	s.Log(ctx, org, a, "okr.key_result", k.ID, map[string]any{"source": k.Source.Kind})
	return k, nil
}

func (s *Service) putKR(ctx context.Context, org string, k KeyResult) error {
	r := bizrec.Record{ID: k.ID, Kind: bizrec.KindKeyResult, OfficeID: k.OfficeID, ParentID: k.ObjectiveID, CreatedBy: k.CreatedBy, CreatedAt: k.CreatedAt, UpdatedAt: s.Clock()}
	if err := r.Encode(k); err != nil {
		return err
	}
	return s.Store.Put(ctx, org, r)
}

// CheckinInput updates a key result. Value nil: read it from the data source (as the person) and confirm it.
type CheckinInput struct {
	Value      *float64 `json:"value"`
	Confidence string   `json:"confidence"`
	Comment    string   `json:"comment"`
}

func validConf(c string) bool { return c == "green" || c == "yellow" || c == "red" }

// Checkin records the value, the confidence and a comment of a key result. With no value the current one is read
// from the data source under the permissions of the person: if they cannot read it, nothing is recorded.
func (s *Service) Checkin(ctx context.Context, org string, a bizrec.Actor, krID string, in CheckinInput) (Checkin, KeyResult, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindKeyResult, krID)
	if err != nil {
		return Checkin{}, KeyResult{}, err
	}
	k := krOf(r)
	if !v.Member(a, k.OfficeID) {
		return Checkin{}, KeyResult{}, bizrec.Forbidden("you update the key results of your own office")
	}
	if !validConf(in.Confidence) {
		return Checkin{}, KeyResult{}, bizrec.Invalid("confidence is green, yellow or red")
	}
	comment, err := s.Clean("comment", in.Comment, 600, false)
	if err != nil {
		return Checkin{}, KeyResult{}, err
	}
	auto := false
	val := 0.0
	switch {
	case in.Value != nil:
		val = *in.Value
		if k.Source.Kind != SrcManual && k.Source.Kind != "" && (s.Sources == nil || !s.Sources.Can(ctx, org, a, k.Source)) {
			// a value typed by hand over a source the person cannot read would let them bypass the source: refuse
			return Checkin{}, KeyResult{}, bizrec.Forbidden("this key result is fed by a data source you cannot read")
		}
	case k.Source.Kind == SrcManual || k.Source.Kind == "":
		return Checkin{}, KeyResult{}, bizrec.Invalid("write the value: this key result has no data source")
	default:
		if s.Sources == nil {
			return Checkin{}, KeyResult{}, bizrec.Invalid("data sources are not available")
		}
		val, err = s.Sources.Read(ctx, org, a, k.Source)
		if errors.Is(err, ErrNoAccess) {
			return Checkin{}, KeyResult{}, bizrec.Forbidden("you cannot read the data source of this key result")
		}
		if err != nil {
			return Checkin{}, KeyResult{}, err
		}
		auto = true
	}
	if math.IsNaN(val) || math.IsInf(val, 0) {
		return Checkin{}, KeyResult{}, bizrec.Invalid("the value is not a number")
	}
	now := s.Clock()
	c := Checkin{ID: bizrec.NewID(), KRID: k.ID, Value: val, Confidence: in.Confidence, Comment: comment, Auto: auto, By: a.ID, At: now}
	cr := bizrec.Record{ID: c.ID, Kind: bizrec.KindCheckin, OfficeID: k.OfficeID, ParentID: k.ID, CreatedBy: a.ID, CreatedAt: now, UpdatedAt: now}
	if err := cr.Encode(c); err != nil {
		return Checkin{}, KeyResult{}, err
	}
	if err := s.Store.Put(ctx, org, cr); err != nil {
		return Checkin{}, KeyResult{}, err
	}
	k.Current, k.Confidence, k.LastCheckin = val, in.Confidence, &now
	if err := s.putKR(ctx, org, k); err != nil {
		return Checkin{}, KeyResult{}, err
	}
	s.Log(ctx, org, a, "okr.checkin", k.ID, map[string]any{"from_source": auto, "confidence": in.Confidence})
	k.Progress = Progress(k.Start, k.Target, k.Current)
	return c, k, nil
}

// History returns the check-ins of a key result, newest first. A viewer who cannot read the data source does not get
// the values (only that there were check-ins).
func (s *Service) History(ctx context.Context, org string, a bizrec.Actor, krID string) ([]Checkin, error) {
	r, _, err := s.Load(ctx, org, a, bizrec.KindKeyResult, krID)
	if err != nil {
		return nil, err
	}
	k := krOf(r)
	hide := s.hidden(ctx, org, a, k)
	rs, _, err := s.ListVisible(ctx, org, a, bizrec.KindCheckin)
	if err != nil {
		return nil, err
	}
	out := []Checkin{}
	for _, cr := range rs {
		if cr.ParentID != krID {
			continue
		}
		c := ckOf(cr)
		if hide {
			c.Value, c.Comment = 0, ""
		}
		out = append(out, c)
	}
	return out, nil
}

func (s *Service) hidden(ctx context.Context, org string, a bizrec.Actor, k KeyResult) bool {
	if k.Source.Kind == "" || k.Source.Kind == SrcManual || a.Open {
		return false
	}
	return s.Sources == nil || !s.Sources.Can(ctx, org, a, k.Source)
}

// ObjectiveView is an objective with its key results and the progress rolled up.
type ObjectiveView struct {
	Objective
	OfficeName string      `json:"office_name,omitempty"`
	KeyResults []KeyResult `json:"key_results"`
	Progress   float64     `json:"progress"`
	Children   []string    `json:"children,omitempty"`
	Stale      int         `json:"stale"`
	AtRisk     int         `json:"at_risk"` // key results with red confidence
	Score      *float64    `json:"score,omitempty"`
}

// Overview is the direction view: every objective the person may read with its key results, progress rolled up the
// tree (a parent's progress is the mean of its own key results and its children's objectives), and the key results
// without a check-in in StaleDays.
type Overview struct {
	Objectives []ObjectiveView `json:"objectives"`
	Stale      int             `json:"stale"`
	Fresh      int             `json:"fresh"`     // key results with a check-in inside the window
	FreshPct   float64         `json:"fresh_pct"` // the metric «% de KR con dato fresco» (C14)
}

// Overview builds the view.
func (s *Service) Overview(ctx context.Context, org string, a bizrec.Actor, office string) (Overview, error) {
	objs, v, err := s.ListVisible(ctx, org, a, bizrec.KindObjective)
	if err != nil {
		return Overview{}, err
	}
	krs, _, err := s.ListVisible(ctx, org, a, bizrec.KindKeyResult)
	if err != nil {
		return Overview{}, err
	}
	now := s.Clock()
	byObj := map[string][]KeyResult{}
	total, fresh := 0, 0
	for _, r := range krs {
		k := krOf(r)
		k.Hidden = s.hidden(ctx, org, a, k)
		if k.Hidden {
			k.Current, k.Confidence = 0, "" // the value comes from a source this person cannot read
		}
		k.Progress = Progress(k.Start, k.Target, k.Current)
		k.Stale = k.LastCheckin == nil || now.Sub(*k.LastCheckin) > StaleDays*24*time.Hour
		if k.Hidden {
			k.Progress = -1 // «unknown»: it must not count as 0 % nor leak the value
		}
		total++
		if !k.Stale {
			fresh++
		}
		byObj[k.ObjectiveID] = append(byObj[k.ObjectiveID], k)
	}
	views := map[string]*ObjectiveView{}
	var order []string
	for _, r := range objs {
		if office != "" && r.OfficeID != office {
			continue
		}
		o := objOf(r)
		ov := &ObjectiveView{Objective: o, KeyResults: byObj[o.ID]}
		if ov.KeyResults == nil {
			ov.KeyResults = []KeyResult{}
		}
		if m := v.Model(); m != nil && o.OfficeID != "" {
			if of, ok := m.Office(o.OfficeID); ok {
				ov.OfficeName = of.Name
			}
		}
		views[o.ID] = ov
		order = append(order, o.ID)
	}
	for _, id := range order {
		ov := views[id]
		if p := views[ov.ParentID]; p != nil {
			p.Children = append(p.Children, id)
		}
	}
	var roll func(id string, depth int) (float64, bool)
	roll = func(id string, depth int) (float64, bool) {
		ov := views[id]
		sum, n := 0.0, 0
		for _, k := range ov.KeyResults {
			if k.Progress >= 0 {
				sum += k.Progress
				n++
			}
			if k.Stale {
				ov.Stale++
			}
			if k.Confidence == "red" {
				ov.AtRisk++
			}
		}
		if depth < 8 {
			for _, c := range ov.Children {
				if p, ok := roll(c, depth+1); ok {
					sum += p
					n++
				}
			}
		}
		if n == 0 {
			return 0, false
		}
		ov.Progress = math.Round(sum/float64(n)*1000) / 1000
		return ov.Progress, true
	}
	for _, id := range order {
		roll(id, 0)
	}
	out := Overview{Objectives: []ObjectiveView{}, Stale: total - fresh, Fresh: fresh}
	if total > 0 {
		out.FreshPct = math.Round(float64(fresh)/float64(total)*1000) / 10
	}
	for _, id := range order {
		out.Objectives = append(out.Objectives, *views[id])
	}
	sort.SliceStable(out.Objectives, func(i, j int) bool { return out.Objectives[i].OfficeID < out.Objectives[j].OfficeID })
	return out, nil
}

// CloseObjective grades the key results (score 0-1 = their progress) and closes the objective.
func (s *Service) CloseObjective(ctx context.Context, org string, a bizrec.Actor, id string) (ObjectiveView, error) {
	r, v, err := s.Load(ctx, org, a, bizrec.KindObjective, id)
	if err != nil {
		return ObjectiveView{}, err
	}
	if !v.Lead(a, r.OfficeID) {
		return ObjectiveView{}, bizrec.Forbidden("objectives are closed by the leader of the office")
	}
	o := objOf(r)
	o.Status = "closed"
	if err := s.putObj(ctx, org, o); err != nil {
		return ObjectiveView{}, err
	}
	krs, _, err := s.ListVisible(ctx, org, a, bizrec.KindKeyResult)
	if err != nil {
		return ObjectiveView{}, err
	}
	ov := ObjectiveView{Objective: o, KeyResults: []KeyResult{}}
	sum, n := 0.0, 0
	for _, kr := range krs {
		if kr.ParentID != id {
			continue
		}
		k := krOf(kr)
		sc := Progress(k.Start, k.Target, k.Current)
		k.Score, k.Progress = &sc, sc
		if err := s.putKR(ctx, org, k); err != nil {
			return ObjectiveView{}, err
		}
		ov.KeyResults = append(ov.KeyResults, k)
		sum += sc
		n++
	}
	if n > 0 {
		sc := math.Round(sum/float64(n)*100) / 100
		ov.Score, ov.Progress = &sc, sc
	}
	s.Log(ctx, org, a, "okr.closed", id, nil)
	return ov, nil
}
