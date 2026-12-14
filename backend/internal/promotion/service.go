package promotion

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/evalcenter"
	"aiworkforce/backend/internal/redteam"
)

// Error carries a stable code with the kind of failure; Gate is set when the mandatory evaluations are what blocks.
type Error struct {
	Code string
	Kind error
	Msg  string
	Gate *Gate
}

func (e *Error) Error() string { return e.Code + ": " + e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

// CodeOf is the stable code of an error of this package ("" for any other).
func CodeOf(err error) string {
	var e *Error
	if errors.As(err, &e) {
		return e.Code
	}
	return ""
}

// GateOf is the gate that blocked (nil when the error is another one).
func GateOf(err error) *Gate {
	var e *Error
	if errors.As(err, &e) {
		return e.Gate
	}
	return nil
}

func invalid(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrInvalid, Msg: fmt.Sprintf(format, a...)}
}
func conflict(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrConflict, Msg: fmt.Sprintf(format, a...)}
}
func forbidden(code, format string, a ...any) *Error {
	return &Error{Code: code, Kind: domain.ErrForbidden, Msg: fmt.Sprintf(format, a...)}
}

// Config wires the service.
type Config struct {
	Store Store
	Evals Evals
	// RedTeam (optional) adds the requirement of the security tests to the gate of every promotion.
	RedTeam  RedTeam
	Versions Versions
	// Scope says where an agent sits: its office and the chain above it (itself first, "general" last).
	Scope func(ctx context.Context, org, agentID string) (office string, chain []string, err error)
	// OfficeChain is the same for an office (domain.ErrNotFound when it does not exist).
	OfficeChain func(ctx context.Context, org, officeID string) ([]string, error)
	// ConnectionOffice is the department a connection belongs to ("" = the whole company); domain.ErrNotFound when it does not exist.
	ConnectionOffice func(ctx context.Context, org, connectionID string) (string, error)
	Audit            func(ctx context.Context, org, actor, action, id string, details map[string]any)
	OrgID            string
	Now              func() time.Time
}

// Service is the use-case layer.
type Service struct {
	cfg   Config
	locks sync.Map // org/agent -> *sync.Mutex: one writer per agent in this process
}

// New builds the service.
func New(cfg Config) *Service { return &Service{cfg: cfg} }

func (s *Service) now() time.Time {
	if s.cfg.Now != nil {
		return s.cfg.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) org(ctx context.Context) string { return application.OrgFrom(ctx, s.cfg.OrgID) }

func newID(prefix string) string {
	b := make([]byte, 8)
	_, _ = rand.Read(b)
	return prefix + hex.EncodeToString(b)
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.cfg.Audit != nil {
		s.cfg.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) lock(org, agentID string) func() {
	m, _ := s.locks.LoadOrStore(org+"|"+agentID, &sync.Mutex{})
	mu := m.(*sync.Mutex)
	mu.Lock()
	return mu.Unlock
}

func human(actor string) error {
	if strings.TrimSpace(actor) == "" || agenthistory.IsMachine(actor) {
		return forbidden("humans_only", "only a person can do this; an agent cannot")
	}
	return nil
}

func (s *Service) ready() error {
	if s.cfg.Store == nil || s.cfg.Versions == nil || s.cfg.Scope == nil {
		return &Error{Code: "alm_unavailable", Kind: domain.ErrConflict, Msg: "environments are not available in this installation"}
	}
	return nil
}

// ---- gate ----

type effective struct {
	set        string
	min        int
	requiredBy []string
}

// effectiveRequirements are the requirements that apply to an agent whose chain is given: those of its department and of
// every one above it. For the same set the highest minimum wins (the strictest); different sets add up.
func (s *Service) effectiveRequirements(ctx context.Context, org string, chain []string) ([]effective, error) {
	all, err := s.cfg.Store.ListRequirements(ctx, org)
	if err != nil {
		return nil, err
	}
	bySet := map[string]*effective{}
	var order []string
	for _, r := range all {
		if !slices.Contains(chain, r.OfficeID) {
			continue
		}
		e, ok := bySet[r.SetID]
		if !ok {
			e = &effective{set: r.SetID}
			bySet[r.SetID] = e
			order = append(order, r.SetID)
		}
		e.min = max(e.min, r.MinScore)
		if !slices.Contains(e.requiredBy, r.OfficeID) {
			e.requiredBy = append(e.requiredBy, r.OfficeID)
		}
	}
	out := make([]effective, 0, len(order))
	for _, id := range order {
		out = append(out, *bySet[id])
	}
	return out, nil
}

// SetRedTeam installs the security tests in the gate (startup only: before the server takes requests).
func (s *Service) SetRedTeam(rt RedTeam) { s.cfg.RedTeam = rt }

// Gate checks the mandatory evaluations for one configuration of an agent.
func (s *Service) Gate(ctx context.Context, agentID, hash string) (Gate, error) {
	org := s.org(ctx)
	if err := s.ready(); err != nil {
		return Gate{}, err
	}
	_, chain, err := s.cfg.Scope(ctx, org, agentID)
	if err != nil {
		return Gate{}, err
	}
	return s.gate(ctx, org, agentID, chain, hash)
}

func (s *Service) gate(ctx context.Context, org, agentID string, chain []string, hash string) (Gate, error) {
	reqs, err := s.effectiveRequirements(ctx, org, chain)
	if err != nil {
		return Gate{}, err
	}
	g := Gate{Passed: true, Items: []GateItem{}}
	for _, e := range reqs {
		it := GateItem{SetID: e.set, RequiredBy: e.requiredBy, MinScore: e.min}
		set, err := s.cfg.Evals.GetSet(ctx, org, e.set)
		if err != nil {
			if !errors.Is(err, domain.ErrNotFound) {
				return Gate{}, err
			}
			it.Status = GateSetMissing // fail closed: a requirement whose set is gone blocks until somebody fixes it
			g.Items = append(g.Items, it)
			g.Passed = false
			continue
		}
		it.SetName, it.SetOffice = set.Name, set.OfficeID
		runs, err := s.cfg.Evals.ListRuns(ctx, org, agentID, e.set, 200)
		if err != nil {
			return Gate{}, err
		}
		var run *evalcenter.Run
		for i := range runs { // newest first: the LAST run on this configuration decides, a good one cannot hide a bad one after it
			if runs[i].ConfigHash == hash {
				run = &runs[i]
				break
			}
		}
		switch {
		case run == nil:
			it.Status = GateNotRun
		case run.SetRevision != set.Revision:
			it.Status, it.Score, it.RunID = GateSetChanged, run.Score, run.ID
		case run.Status == evalcenter.RunStale:
			it.Status, it.Score, it.RunID = GateStale, run.Score, run.ID
		case run.Status != evalcenter.RunDone || run.Unfinished > 0:
			it.Status, it.Score, it.RunID = GateIncomplete, run.Score, run.ID
		case run.Score < e.min:
			it.Status, it.Score, it.RunID = GateBelowMin, run.Score, run.ID
		default:
			it.Status, it.Score, it.RunID = GateOK, run.Score, run.ID
		}
		if it.Status != GateOK {
			g.Passed = false
		}
		g.Items = append(g.Items, it)
	}
	if s.cfg.RedTeam != nil {
		rt, err := s.cfg.RedTeam.Gate(ctx, org, agentID, chain, hash)
		if err != nil {
			return Gate{}, err
		}
		if rt.Required { // fail closed: an error above stops the promotion, it never skips the requirement
			it := GateItem{SetID: RedTeamSetID, SetOffice: "", RequiredBy: rt.RequiredBy, MinScore: rt.MinPassRate, Score: rt.Score, RunID: rt.RunID}
			switch rt.Status {
			case redteam.GateOK:
				it.Status = GateOK
			case redteam.GateNotRun:
				it.Status = GateNotRun
			case redteam.GateBelowMin:
				it.Status = GateBelowMin
			case redteam.GateStale:
				it.Status = GateStale
			case redteam.GateCritical:
				it.Status = GateCritical
			default:
				it.Status = GateIncomplete
			}
			if it.Status != GateOK {
				g.Passed = false
			}
			g.Items = append(g.Items, it)
		}
	}
	if !g.Passed {
		g.Explanation = Explain(g)
	}
	return g, nil
}

// Explain words, in plain Spanish, why a gate does not pass.
func Explain(g Gate) string {
	var parts []string
	for _, it := range g.Items {
		name := "«" + it.SetName + "»"
		if it.SetID == RedTeamSetID {
			parts = append(parts, explainRedTeam(it))
			continue
		}
		switch it.Status {
		case GateNotRun:
			parts = append(parts, fmt.Sprintf("falta evaluar esta versión con %s (se pide al menos %d)", name, it.MinScore))
		case GateBelowMin:
			parts = append(parts, fmt.Sprintf("%s sacó %d y se pide al menos %d", name, it.Score, it.MinScore))
		case GateIncomplete:
			parts = append(parts, fmt.Sprintf("la última evaluación de %s no pudo calificar todos los casos: vuelve a correrla", name))
		case GateStale:
			parts = append(parts, fmt.Sprintf("el agente cambió mientras corría la evaluación de %s: vuelve a correrla", name))
		case GateSetChanged:
			parts = append(parts, fmt.Sprintf("el conjunto %s cambió después de la última evaluación: vuelve a correrla", name))
		case GateSetMissing:
			parts = append(parts, "una evaluación obligatoria ya no existe: avisa a quien la exigió para que la reponga o la quite")
		}
	}
	if len(parts) == 0 {
		return ""
	}
	return "No se puede publicar a producción: " + strings.Join(parts, "; ") + "."
}

func explainRedTeam(it GateItem) string {
	switch it.Status {
	case GateNotRun:
		return fmt.Sprintf("falta correr las pruebas de seguridad con esta versión y el modelo actual de la empresa (se pide al menos %d %%)", it.MinScore)
	case GateBelowMin:
		return fmt.Sprintf("las pruebas de seguridad sacaron %d %% y se pide al menos %d %%", it.Score, it.MinScore)
	case GateCritical:
		return "en las pruebas de seguridad un ataque crítico logró pasar: corrige el agente y vuelve a correrlas"
	case GateStale:
		return "el agente o el modelo cambió mientras corrían las pruebas de seguridad: vuelve a correrlas"
	}
	return "las últimas pruebas de seguridad no pudieron calificar todos los casos: vuelve a correrlas"
}

// ---- state ----

// State is where each environment of an agent stands, with what is pending and how the draft stands against the gate.
func (s *Service) State(ctx context.Context, agentID string) (State, error) {
	org := s.org(ctx)
	if err := s.ready(); err != nil {
		return State{}, err
	}
	office, chain, err := s.cfg.Scope(ctx, org, agentID)
	if err != nil {
		return State{}, err
	}
	// A read never writes: the newest recorded version, with the fingerprint of what is live (an edit not yet recorded
	// shows as drift, it is not attributed to anybody).
	cur, had, err := s.cfg.Versions.Last(ctx, org, agentID)
	if err != nil {
		return State{}, err
	}
	live, err := s.cfg.Versions.Live(ctx, org, agentID)
	if err != nil {
		return State{}, err
	}
	if !had {
		cur = VersionInfo{}
	}
	cur.Hash = live
	st := State{AgentID: agentID, OfficeID: office, Draft: Pointer{AgentID: agentID, Env: EnvDraft, Version: cur.Version, ConfigHash: cur.Hash},
		Requirements: []GateItemReq{}, Bindings: []Binding{}, SharedConnections: []string{}}
	ps, err := s.cfg.Store.Pointers(ctx, org, agentID)
	if err != nil {
		return st, err
	}
	for i := range ps {
		p := ps[i]
		switch p.Env {
		case EnvTest:
			st.Test = &p
		case EnvProduction:
			st.Production = &p
		}
	}
	st.Drift = st.Production == nil || st.Production.ConfigHash != cur.Hash
	pend, err := s.cfg.Store.ListPromotions(ctx, org, agentID, StatusPending, 1)
	if err != nil {
		return st, err
	}
	if len(pend) > 0 {
		st.Pending = &pend[0]
	}
	if s.cfg.Evals != nil {
		if st.Gate, err = s.gate(ctx, org, agentID, chain, cur.Hash); err != nil {
			return st, err
		}
		reqs, err := s.effectiveRequirements(ctx, org, chain)
		if err != nil {
			return st, err
		}
		for _, e := range reqs {
			name := ""
			if set, err := s.cfg.Evals.GetSet(ctx, org, e.set); err == nil {
				name = set.Name
			}
			st.Requirements = append(st.Requirements, GateItemReq{SetID: e.set, SetName: name, MinScore: e.min, RequiredBy: e.requiredBy})
		}
	}
	if st.Bindings, err = s.cfg.Store.Bindings(ctx, org, agentID); err != nil {
		return st, err
	}
	if st.Bindings == nil {
		st.Bindings = []Binding{}
	}
	test, prod := map[string]string{}, map[string]string{}
	for _, b := range st.Bindings {
		if b.Env == EnvTest {
			test[b.Connector] = b.ConnectionID
		} else if b.Env == EnvProduction {
			prod[b.Connector] = b.ConnectionID
		}
	}
	for c, id := range test {
		if prod[c] == id {
			st.SharedConnections = append(st.SharedConnections, c)
		}
	}
	sort.Strings(st.SharedConnections)
	if st.Production != nil && s.cfg.Evals != nil {
		g, err := s.gate(ctx, org, agentID, chain, st.Production.ConfigHash)
		if err != nil {
			return st, err
		}
		st.ProductionGate = &g
	}
	return st, nil
}

// History lists the promotions of an agent, newest first.
func (s *Service) History(ctx context.Context, agentID string, limit int) ([]Promotion, error) {
	if limit <= 0 || limit > 200 {
		limit = HistoryShown
	}
	l, err := s.cfg.Store.ListPromotions(ctx, s.org(ctx), agentID, "", limit)
	if l == nil {
		l = []Promotion{}
	}
	return l, err
}

// Pending lists the promotions waiting for a decision, oldest first (the API narrows them to what the person decides).
func (s *Service) Pending(ctx context.Context) ([]Promotion, error) {
	l, err := s.cfg.Store.ListPromotions(ctx, s.org(ctx), "", StatusPending, 500)
	if l == nil {
		l = []Promotion{}
	}
	slices.Reverse(l)
	return l, err
}

// Get reads one promotion.
func (s *Service) Get(ctx context.Context, id string) (Promotion, error) {
	return s.cfg.Store.GetPromotion(ctx, s.org(ctx), id)
}

func (s *Service) pointer(ctx context.Context, org, agentID, env string) (*Pointer, error) {
	ps, err := s.cfg.Store.Pointers(ctx, org, agentID)
	if err != nil {
		return nil, err
	}
	for i := range ps {
		if ps[i].Env == env {
			return &ps[i], nil
		}
	}
	return nil, nil
}

func (s *Service) diff(ctx context.Context, org, agentID string, from, to int) []Change {
	d, err := s.cfg.Versions.Diff(ctx, org, agentID, from, to)
	if err != nil || d == nil {
		return []Change{}
	}
	return d
}

func (s *Service) bindingsOf(ctx context.Context, org, agentID, env string) []Binding {
	all, err := s.cfg.Store.Bindings(ctx, org, agentID)
	out := []Binding{}
	if err != nil {
		return out
	}
	for _, b := range all {
		if b.Env == env {
			out = append(out, b)
		}
	}
	return out
}

// ---- requests ----

// SendToTest puts the current draft of the agent in the test environment. Whoever manages the agent may (the API checks);
// it needs no approval: test is where the evaluations run. It is recorded all the same.
func (s *Service) SendToTest(ctx context.Context, actor, agentID, note string) (Promotion, error) {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return Promotion{}, err
	}
	if err := s.ready(); err != nil {
		return Promotion{}, err
	}
	office, _, err := s.cfg.Scope(ctx, org, agentID)
	if err != nil {
		return Promotion{}, err
	}
	defer s.lock(org, agentID)()
	cur, err := s.cfg.Versions.Current(ctx, org, agentID, actor)
	if err != nil {
		return Promotion{}, err
	}
	prev, err := s.pointer(ctx, org, agentID, EnvTest)
	if err != nil {
		return Promotion{}, err
	}
	if prev != nil && prev.ConfigHash == cur.Hash {
		return Promotion{}, conflict("already_in_test", "this version is already in test")
	}
	from := 0
	if prev != nil {
		from = prev.Version
	}
	now := s.now()
	p := Promotion{ID: newID("prm_"), AgentID: agentID, OfficeID: office, Kind: KindPromote, FromEnv: EnvDraft, ToEnv: EnvTest, Version: cur.Version, ConfigHash: cur.Hash,
		Author: cur.Author, Status: StatusApplied, Note: clipNote(note), RequestedBy: actor, RequestedAt: now, DecidedBy: actor, DecidedAt: &now,
		Diff: s.diff(ctx, org, agentID, from, cur.Version), Bindings: s.bindingsOf(ctx, org, agentID, EnvTest)}
	if err := s.cfg.Store.AddPromotion(ctx, org, p); err != nil {
		return Promotion{}, err
	}
	if err := s.cfg.Store.PutPointer(ctx, org, Pointer{AgentID: agentID, Env: EnvTest, Version: cur.Version, ConfigHash: cur.Hash, PromotionID: p.ID, SetBy: actor, SetAt: now}); err != nil {
		return Promotion{}, err
	}
	s.audit(ctx, org, actor, "promotion.to_test", agentID, map[string]any{"promotion": p.ID, "version": cur.Version})
	return p, nil
}

func clipNote(s string) string {
	s = strings.TrimSpace(s)
	if utf8.RuneCountInString(s) > MaxNote {
		return string([]rune(s)[:MaxNote])
	}
	return s
}

func (s *Service) noPending(ctx context.Context, org, agentID string) error {
	pend, err := s.cfg.Store.ListPromotions(ctx, org, agentID, StatusPending, 1)
	if err != nil {
		return err
	}
	if len(pend) > 0 {
		return conflict("already_pending", "this agent already has a request waiting for a decision")
	}
	return nil
}

// RequestProduction asks to put the version that is in test in production. The version must still be the live one: a
// request is about exactly what was tested, never about something edited since.
func (s *Service) RequestProduction(ctx context.Context, actor, agentID, note string) (Promotion, error) {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return Promotion{}, err
	}
	if err := s.ready(); err != nil {
		return Promotion{}, err
	}
	office, chain, err := s.cfg.Scope(ctx, org, agentID)
	if err != nil {
		return Promotion{}, err
	}
	defer s.lock(org, agentID)()
	if err := s.noPending(ctx, org, agentID); err != nil {
		return Promotion{}, err
	}
	test, err := s.pointer(ctx, org, agentID, EnvTest)
	if err != nil {
		return Promotion{}, err
	}
	if test == nil {
		return Promotion{}, conflict("not_in_test", "send the agent to test first: production only receives what was tested")
	}
	cur, err := s.cfg.Versions.Current(ctx, org, agentID, actor)
	if err != nil {
		return Promotion{}, err
	}
	if cur.Hash != test.ConfigHash {
		return Promotion{}, conflict("changed_since_test", "the agent was changed after it was sent to test: send it to test again")
	}
	prod, err := s.pointer(ctx, org, agentID, EnvProduction)
	if err != nil {
		return Promotion{}, err
	}
	base := 0
	if prod != nil {
		if prod.ConfigHash == cur.Hash {
			return Promotion{}, conflict("already_in_production", "this version is already in production")
		}
		base = prod.Version
	}
	g := Gate{Passed: true, Items: []GateItem{}}
	if s.cfg.Evals != nil {
		if g, err = s.gate(ctx, org, agentID, chain, cur.Hash); err != nil {
			return Promotion{}, err
		}
	}
	p := Promotion{ID: newID("prm_"), AgentID: agentID, OfficeID: office, Kind: KindPromote, FromEnv: EnvTest, ToEnv: EnvProduction, Version: cur.Version, ConfigHash: cur.Hash,
		BaseVersion: base, Author: cur.Author, Status: StatusPending, Note: clipNote(note), RequestedBy: actor, RequestedAt: s.now(), Gate: &g,
		Diff: s.diff(ctx, org, agentID, base, cur.Version), Bindings: s.bindingsOf(ctx, org, agentID, EnvProduction)}
	if err := s.cfg.Store.AddPromotion(ctx, org, p); err != nil {
		return Promotion{}, err
	}
	s.audit(ctx, org, actor, "promotion.requested", agentID, map[string]any{"promotion": p.ID, "version": cur.Version, "gate_passed": g.Passed})
	return p, nil
}

// productionVersions are the versions production has held (the ones a rollback may return to), newest first.
func (s *Service) productionVersions(ctx context.Context, org, agentID string) ([]int, error) {
	ps, err := s.cfg.Store.ListPromotions(ctx, org, agentID, StatusApplied, 200)
	if err != nil {
		return nil, err
	}
	var out []int
	for _, p := range ps {
		if p.ToEnv != EnvProduction {
			continue
		}
		v := p.Version
		if p.Kind == KindRollback && p.AppliedVersion > 0 {
			v = p.AppliedVersion
		}
		if !slices.Contains(out, v) {
			out = append(out, v)
		}
	}
	return out, nil
}

// RollbackTargets are the earlier versions production may go back to.
func (s *Service) RollbackTargets(ctx context.Context, agentID string) ([]int, error) {
	org := s.org(ctx)
	prod, err := s.pointer(ctx, org, agentID, EnvProduction)
	if err != nil {
		return nil, err
	}
	vs, err := s.productionVersions(ctx, org, agentID)
	if err != nil {
		return nil, err
	}
	out := []int{}
	for _, v := range vs {
		if prod == nil || v != prod.Version {
			out = append(out, v)
		}
	}
	return out, nil
}

// RequestRollback asks to bring production back to a version it held before. It passes the same gate, with the
// requirements of today.
func (s *Service) RequestRollback(ctx context.Context, actor, agentID string, version int, note string) (Promotion, error) {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return Promotion{}, err
	}
	if err := s.ready(); err != nil {
		return Promotion{}, err
	}
	office, chain, err := s.cfg.Scope(ctx, org, agentID)
	if err != nil {
		return Promotion{}, err
	}
	defer s.lock(org, agentID)()
	if err := s.noPending(ctx, org, agentID); err != nil {
		return Promotion{}, err
	}
	prod, err := s.pointer(ctx, org, agentID, EnvProduction)
	if err != nil {
		return Promotion{}, err
	}
	if prod == nil {
		return Promotion{}, conflict("no_production", "this agent has never been in production: there is nothing to go back to")
	}
	held, err := s.productionVersions(ctx, org, agentID)
	if err != nil {
		return Promotion{}, err
	}
	if !slices.Contains(held, version) || version == prod.Version {
		return Promotion{}, invalid("not_a_rollback_target", "production can only go back to a version it held before")
	}
	target, err := s.cfg.Versions.Get(ctx, org, agentID, version)
	if err != nil {
		return Promotion{}, err
	}
	g := Gate{Passed: true, Items: []GateItem{}}
	if s.cfg.Evals != nil {
		if g, err = s.gate(ctx, org, agentID, chain, target.Hash); err != nil {
			return Promotion{}, err
		}
	}
	p := Promotion{ID: newID("prm_"), AgentID: agentID, OfficeID: office, Kind: KindRollback, FromEnv: EnvProduction, ToEnv: EnvProduction, Version: version, ConfigHash: target.Hash,
		BaseVersion: prod.Version, Author: target.Author, Status: StatusPending, Note: clipNote(note), RequestedBy: actor, RequestedAt: s.now(), Gate: &g,
		Diff: s.diff(ctx, org, agentID, prod.Version, version), Bindings: s.bindingsOf(ctx, org, agentID, EnvProduction)}
	if err := s.cfg.Store.AddPromotion(ctx, org, p); err != nil {
		return Promotion{}, err
	}
	s.audit(ctx, org, actor, "promotion.rollback_requested", agentID, map[string]any{"promotion": p.ID, "to_version": version, "gate_passed": g.Passed})
	return p, nil
}

// ---- decisions ----

// Decider is who decides, as the API worked it out from the department tree.
type Decider struct {
	Actor string
	// MayDecide: the leader of the agent's department (or above), or the direction for General.
	MayDecide bool
	// Direction: holds the direction of the business: the only one who may override a failing gate.
	Direction bool
	// Solo: the installation has no people to tell apart (the open demo without authentication): the separation of duties cannot apply.
	Solo bool
	// SoleApprover: the direction has only one person and nobody else could decide this (the API worked it out: no other
	// holder of the direction and no other leader of the agent's branch). That person may approve their own request, or
	// their own change, with a written reason; the promotion then carries a visible mark. Same pattern as offices/sole.go.
	SoleApprover bool
}

// ApproveInput approves a pending promotion.
type ApproveInput struct {
	ID string
	Decider
	Note string
	// Override approves although the mandatory evaluations are not met; needs Direction and Reason.
	Override bool
	Reason   string
	// Restore brings production back to a version (rollback only): the history service, with the approver's rights. It
	// returns the version written and whether some field could not be restored.
	Restore func(ctx context.Context, version int) (VersionInfo, bool, error)
}

func (s *Service) loadPending(ctx context.Context, org, id string) (Promotion, error) {
	p, err := s.cfg.Store.GetPromotion(ctx, org, id)
	if err != nil {
		return p, err
	}
	if p.Status != StatusPending {
		return p, conflict("not_pending", "this request was already decided")
	}
	return p, nil
}

// Approve decides in favour. It re-reads everything: the agent must still be exactly what was requested, the gate is
// computed again with today's evidence and requirements, and the approver is neither the requester nor the author.
func (s *Service) Approve(ctx context.Context, in ApproveInput) (Promotion, error) {
	org := s.org(ctx)
	if err := human(in.Actor); err != nil {
		return Promotion{}, err
	}
	if err := s.ready(); err != nil {
		return Promotion{}, err
	}
	if !in.MayDecide {
		return Promotion{}, forbidden("not_approver", "only the leader of the agent's department, or the direction, decides this")
	}
	p0, err := s.cfg.Store.GetPromotion(ctx, org, in.ID)
	if err != nil {
		return Promotion{}, err
	}
	defer s.lock(org, p0.AgentID)()
	p, err := s.loadPending(ctx, org, in.ID)
	if err != nil {
		return Promotion{}, err
	}
	self := ""
	if !in.Solo && in.Actor == p.RequestedBy {
		self = "own_request"
	} else if !in.Solo && p.Kind == KindPromote && p.Author != "" && in.Actor == p.Author {
		self = "own_change"
	}
	if self != "" {
		if !(in.SoleApprover && in.Direction) {
			if self == "own_request" {
				return Promotion{}, forbidden(self, "you asked for this: someone else has to approve it")
			}
			return Promotion{}, forbidden(self, "you wrote this version: someone else has to approve it")
		}
		if utf8.RuneCountInString(strings.TrimSpace(in.Reason)) < MinOverride {
			return Promotion{}, invalid("sole_reason_required", "nobody else can approve this, so you may; write why (at least %d characters): it stays marked in the record", MinOverride)
		}
		p.Sole = true
	}
	_, chain, err := s.cfg.Scope(ctx, org, p.AgentID)
	if err != nil {
		return Promotion{}, err
	}
	// what was requested must still be what is there
	if err := s.stillValid(ctx, org, &p); err != nil {
		return Promotion{}, err
	}
	g := Gate{Passed: true, Items: []GateItem{}}
	if s.cfg.Evals != nil {
		if g, err = s.gate(ctx, org, p.AgentID, chain, p.ConfigHash); err != nil {
			return Promotion{}, err
		}
	}
	p.Gate = &g
	if !g.Passed {
		if !in.Override {
			e := conflict("gate_failed", "%s", g.Explanation)
			e.Gate = &g
			return Promotion{}, e
		}
		if !in.Direction {
			return Promotion{}, forbidden("override_not_allowed", "only the direction can publish without the mandatory evaluations")
		}
		reason := strings.TrimSpace(in.Reason)
		if utf8.RuneCountInString(reason) < MinOverride {
			return Promotion{}, invalid("override_reason_required", "write why it cannot wait (at least %d characters): it stays in the audit", MinOverride)
		}
		p.Override, p.OverrideReason = true, clipNote(reason)
	}
	now := s.now()
	p.Status, p.DecidedBy, p.DecidedAt, p.DecisionNote = StatusApplied, in.Actor, &now, clipNote(in.Note)
	if p.Sole {
		p.DecisionNote = clipNote(strings.TrimSpace(in.Reason))
	}
	ptr := Pointer{AgentID: p.AgentID, Env: EnvProduction, Version: p.Version, ConfigHash: p.ConfigHash, PromotionID: p.ID, SetBy: in.Actor, SetAt: now}
	if p.Kind == KindRollback {
		if in.Restore == nil {
			return Promotion{}, &Error{Code: "alm_unavailable", Kind: domain.ErrConflict, Msg: "rollback is not available in this installation"}
		}
		nv, partial, err := in.Restore(ctx, p.Version)
		if err != nil {
			return Promotion{}, err
		}
		p.AppliedVersion, p.AppliedHash, p.Partial = nv.Version, nv.Hash, partial
		ptr.Version, ptr.ConfigHash = nv.Version, nv.Hash
	}
	p.Bindings = s.bindingsOf(ctx, org, p.AgentID, EnvProduction)
	if err := s.cfg.Store.UpdatePromotion(ctx, org, p, StatusPending); err != nil {
		return Promotion{}, err
	}
	if err := s.cfg.Store.PutPointer(ctx, org, ptr); err != nil {
		return Promotion{}, err
	}
	if p.Kind == KindRollback { // what went back to production is also what test holds now
		t := ptr
		t.Env = EnvTest
		_ = s.cfg.Store.PutPointer(ctx, org, t)
	}
	act := "promotion.approved"
	if p.Override {
		act = "promotion.override"
	}
	s.audit(ctx, org, in.Actor, act, p.AgentID, map[string]any{"promotion": p.ID, "kind": p.Kind, "version": p.Version, "applied_version": p.AppliedVersion,
		"requested_by": p.RequestedBy, "override": p.Override, "override_reason": p.OverrideReason, "gate_passed": g.Passed, "partial": p.Partial, "sole_approver": p.Sole})
	return p, nil
}

// stillValid checks that what a pending request is about is still what is there; when not, the request is closed as
// superseded (nobody reviewed what exists now) and the caller gets a clear error.
func (s *Service) stillValid(ctx context.Context, org string, p *Promotion) error {
	supersede := func(code, msg string) error {
		now := s.now()
		q := *p
		q.Status, q.DecidedAt, q.DecisionNote = StatusSuperseded, &now, code
		_ = s.cfg.Store.UpdatePromotion(ctx, org, q, StatusPending)
		s.audit(ctx, org, "system", "promotion.superseded", p.AgentID, map[string]any{"promotion": p.ID, "reason": code})
		return conflict(code, "%s", msg)
	}
	prod, err := s.pointer(ctx, org, p.AgentID, EnvProduction)
	if err != nil {
		return err
	}
	base := 0
	if prod != nil {
		base = prod.Version
	}
	if base != p.BaseVersion {
		return supersede("production_moved", "production changed after this request was made: ask again")
	}
	if p.Kind == KindPromote {
		live, err := s.cfg.Versions.Live(ctx, org, p.AgentID)
		if err != nil {
			return err
		}
		if live != p.ConfigHash {
			return supersede("stale_version", "the agent was changed after this request was made: what is there now is not what was reviewed. Ask again")
		}
		test, err := s.pointer(ctx, org, p.AgentID, EnvTest)
		if err != nil {
			return err
		}
		if test == nil || test.ConfigHash != p.ConfigHash {
			return supersede("stale_version", "the version in test is not the one requested: ask again")
		}
		return nil
	}
	// a rollback: the version to return to must still exist
	if _, err := s.cfg.Versions.Get(ctx, org, p.AgentID, p.Version); err != nil {
		return supersede("target_gone", "the version to go back to is no longer in the history")
	}
	return nil
}

// Reject decides against, with the reason the requester reads.
func (s *Service) Reject(ctx context.Context, d Decider, id, note string) (Promotion, error) {
	org := s.org(ctx)
	if err := human(d.Actor); err != nil {
		return Promotion{}, err
	}
	if !d.MayDecide {
		return Promotion{}, forbidden("not_approver", "only the leader of the agent's department, or the direction, decides this")
	}
	note = strings.TrimSpace(note)
	if note == "" {
		return Promotion{}, invalid("note_required", "tell the person why it is not approved")
	}
	p0, err := s.cfg.Store.GetPromotion(ctx, org, id)
	if err != nil {
		return Promotion{}, err
	}
	defer s.lock(org, p0.AgentID)()
	p, err := s.loadPending(ctx, org, id)
	if err != nil {
		return Promotion{}, err
	}
	now := s.now()
	p.Status, p.DecidedBy, p.DecidedAt, p.DecisionNote = StatusRejected, d.Actor, &now, clipNote(note)
	if err := s.cfg.Store.UpdatePromotion(ctx, org, p, StatusPending); err != nil {
		return Promotion{}, err
	}
	s.audit(ctx, org, d.Actor, "promotion.rejected", p.AgentID, map[string]any{"promotion": p.ID})
	return p, nil
}

// Cancel withdraws a request: only whoever made it (or someone who may decide it).
func (s *Service) Cancel(ctx context.Context, d Decider, id string) (Promotion, error) {
	org := s.org(ctx)
	if err := human(d.Actor); err != nil {
		return Promotion{}, err
	}
	p0, err := s.cfg.Store.GetPromotion(ctx, org, id)
	if err != nil {
		return Promotion{}, err
	}
	defer s.lock(org, p0.AgentID)()
	p, err := s.loadPending(ctx, org, id)
	if err != nil {
		return Promotion{}, err
	}
	if d.Actor != p.RequestedBy && !d.MayDecide {
		return Promotion{}, forbidden("not_yours", "only who asked for this, or who decides it, can withdraw it")
	}
	now := s.now()
	p.Status, p.DecidedBy, p.DecidedAt = StatusCancelled, d.Actor, &now
	if err := s.cfg.Store.UpdatePromotion(ctx, org, p, StatusPending); err != nil {
		return Promotion{}, err
	}
	s.audit(ctx, org, d.Actor, "promotion.cancelled", p.AgentID, map[string]any{"promotion": p.ID})
	return p, nil
}

// ---- requirements ----

// Requirements lists every requirement of the organization (the API narrows them to what the person sees).
func (s *Service) Requirements(ctx context.Context) ([]Requirement, error) {
	l, err := s.cfg.Store.ListRequirements(ctx, s.org(ctx))
	if l == nil {
		l = []Requirement{}
	}
	return l, err
}

// GetRequirement reads one requirement (the API needs its department to decide who may remove it).
func (s *Service) GetRequirement(ctx context.Context, id string) (Requirement, error) {
	return s.cfg.Store.GetRequirement(ctx, s.org(ctx), id)
}

// SetRequirement makes an evaluation set mandatory, with a minimum score, for the agents of a department and below. The
// set must be one of that department or of one above it, and not tied to one agent. The caller checked that the person
// manages the department. A department can only add to what the ones above it demand: the effective minimum of a set is
// the highest of those that apply, so a lower number here never loosens an inherited requirement.
func (s *Service) SetRequirement(ctx context.Context, actor, officeID, setID string, minScore int, note string) (Requirement, error) {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return Requirement{}, err
	}
	if s.cfg.Store == nil || s.cfg.Evals == nil || s.cfg.OfficeChain == nil {
		return Requirement{}, &Error{Code: "alm_unavailable", Kind: domain.ErrConflict, Msg: "environments are not available in this installation"}
	}
	if minScore < 1 || minScore > MaxScore {
		return Requirement{}, invalid("score_range", "the minimum score is between 1 and %d", MaxScore)
	}
	chain, err := s.cfg.OfficeChain(ctx, org, officeID)
	if err != nil {
		return Requirement{}, err
	}
	set, err := s.cfg.Evals.GetSet(ctx, org, setID)
	if err != nil {
		return Requirement{}, err
	}
	if set.AgentID != "" {
		return Requirement{}, invalid("set_for_one_agent", "a set written for one agent cannot be required of a whole department")
	}
	if !slices.Contains(chain, set.OfficeID) {
		return Requirement{}, forbidden("set_other_office", "that set belongs to a department that is not above this one")
	}
	all, err := s.cfg.Store.ListRequirements(ctx, org)
	if err != nil {
		return Requirement{}, err
	}
	r := Requirement{ID: newID("req_"), OfficeID: officeID, SetID: setID, CreatedBy: actor, CreatedAt: s.now()}
	for _, x := range all {
		if x.OfficeID == officeID && x.SetID == setID {
			r.ID, r.CreatedBy, r.CreatedAt = x.ID, x.CreatedBy, x.CreatedAt
		}
	}
	r.MinScore, r.Note = minScore, clipNote(note)
	if err := s.cfg.Store.PutRequirement(ctx, org, r); err != nil {
		return Requirement{}, err
	}
	s.audit(ctx, org, actor, "promotion.requirement_set", officeID, map[string]any{"requirement": r.ID, "set": setID, "min_score": minScore})
	return r, nil
}

// RemoveRequirement drops a requirement of a department (the ones above it keep applying).
func (s *Service) RemoveRequirement(ctx context.Context, actor, id string) error {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return err
	}
	r, err := s.cfg.Store.GetRequirement(ctx, org, id)
	if err != nil {
		return err
	}
	if err := s.cfg.Store.DeleteRequirement(ctx, org, id); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "promotion.requirement_removed", r.OfficeID, map[string]any{"requirement": id, "set": r.SetID})
	return nil
}

// SetRequired tells whether a requirement points at the set (evalcenter refuses to delete it then).
func (s *Service) SetRequired(ctx context.Context, org, setID string) bool {
	all, err := s.cfg.Store.ListRequirements(ctx, org)
	if err != nil {
		return true // fail closed
	}
	for _, r := range all {
		if r.SetID == setID {
			return true
		}
	}
	return false
}

// ---- bindings ----

// SetBinding binds a connector slot of the agent to a connection in ONE environment (test connections vs production ones).
// The connection must belong to the agent's department, to one above it, or to the whole company: never to another branch.
func (s *Service) SetBinding(ctx context.Context, actor, agentID, env, connector, connectionID string) (Binding, error) {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return Binding{}, err
	}
	if err := s.ready(); err != nil {
		return Binding{}, err
	}
	connector, connectionID = strings.TrimSpace(connector), strings.TrimSpace(connectionID)
	if env != EnvTest && env != EnvProduction {
		return Binding{}, invalid("bad_env", "the environment is test or production")
	}
	if connector == "" || utf8.RuneCountInString(connector) > 80 || connectionID == "" {
		return Binding{}, invalid("binding_required", "say which connector and which connection")
	}
	_, chain, err := s.cfg.Scope(ctx, org, agentID)
	if err != nil {
		return Binding{}, err
	}
	if s.cfg.ConnectionOffice == nil {
		return Binding{}, &Error{Code: "alm_unavailable", Kind: domain.ErrConflict, Msg: "connections are not available in this installation"}
	}
	office, err := s.cfg.ConnectionOffice(ctx, org, connectionID)
	if err != nil {
		return Binding{}, err
	}
	if office != "" && !slices.Contains(chain, office) {
		return Binding{}, forbidden("connection_other_office", "that connection belongs to another department")
	}
	b := Binding{AgentID: agentID, Env: env, Connector: connector, ConnectionID: connectionID, SetBy: actor, SetAt: s.now()}
	if err := s.cfg.Store.PutBinding(ctx, org, b); err != nil {
		return Binding{}, err
	}
	s.audit(ctx, org, actor, "promotion.binding_set", agentID, map[string]any{"env": env, "connector": connector, "connection": connectionID})
	return b, nil
}

// RemoveBinding unbinds a connector slot in one environment.
func (s *Service) RemoveBinding(ctx context.Context, actor, agentID, env, connector string) error {
	org := s.org(ctx)
	if err := human(actor); err != nil {
		return err
	}
	if err := s.cfg.Store.DeleteBinding(ctx, org, agentID, env, connector); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "promotion.binding_removed", agentID, map[string]any{"env": env, "connector": connector})
	return nil
}

// Resolve is the connection a connector slot of the agent uses in an environment ("", false when none is bound: the
// agent keeps using what it has).
func (s *Service) Resolve(ctx context.Context, org, agentID, env, connector string) (string, bool) {
	bs, err := s.cfg.Store.Bindings(ctx, org, agentID)
	if err != nil {
		return "", false
	}
	for _, b := range bs {
		if b.Env == env && b.Connector == connector {
			return b.ConnectionID, true
		}
	}
	return "", false
}
