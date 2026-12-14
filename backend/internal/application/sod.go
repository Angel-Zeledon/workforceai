package application

import (
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/counters"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/finrules"
	"aiworkforce/backend/internal/policy"
)

// Incompatible functions across requests, and the lock of closed periods (audit 2026-12-09, «Segregación de
// funciones» and «Cierre de mes»).
//
// «The one who asks does not approve» looks at one approval. The same person can ask the operations agent to
// register a supplier on Monday and approve its first payment on Friday: two requests, so it passes. SoD keeps a
// ledger per organization of what each person did (registered or changed a supplier, changed a bank account,
// prepared an entry) and of what approving each later action means (approving a payment, reviewing an entry), and
// refuses — or asks for a second approver, by configuration — when a person's earlier work is incompatible with the
// approval they are asked for on the same subject (the same supplier, account, entry or period). The ledger is
// per person, not per department: changing department changes nothing. A substitute who decides for an absent
// responsible carries that person's earlier work too.
//
// The same ledger remembers which period a sign-off closes. A closed period takes no new entries (tool calls
// that post to it are denied, and the steps that prepare adjustments for it do not run) until an authorized
// person reopens it with a written reason; every change is audited.

const (
	scopeSoDDuties  = "sod.duties"
	scopePeriodLock = "period.locks"
	maxDutyRecords  = 20000
	// MinReopenNote is the shortest written reason to reopen a closed period.
	MinReopenNote = 10
)

// DutyRecord is one entry of the ledger: a person did Duty (or approving Action means Approves) on Subjects.
type DutyRecord struct {
	Duty     policy.Duty `json:"duty,omitempty"`
	Approves policy.Duty `json:"approves,omitempty"`
	Subjects []string    `json:"subjects,omitempty"`
	Person   string      `json:"person"`
	TaskID   string      `json:"task_id,omitempty"`
	Action   string      `json:"action,omitempty"`
	At       time.Time   `json:"at"`
}

// PeriodLock is the state of one accounting period.
type PeriodLock struct {
	Period     string     `json:"period"`
	Closed     bool       `json:"closed"`
	ClosedAt   time.Time  `json:"closed_at"`
	ClosedBy   []string   `json:"closed_by,omitempty"`
	ReopenedAt *time.Time `json:"reopened_at,omitempty"`
	ReopenedBy string     `json:"reopened_by,omitempty"`
	Reason     string     `json:"reason,omitempty"`
}

// SoDConflict is a refused or conditioned approval.
type SoDConflict struct {
	Mode   string
	Person string
	Prior  policy.Duty
	Now    policy.Duty
}

// DutyGuard is what Approvals asks before a person approves.
type DutyGuard interface {
	Conflict(ctx context.Context, org string, ap domain.Approval, persons []string) (SoDConflict, bool)
}

// SoD keeps the ledger of duties and the lock of periods.
type SoD struct {
	Store    ConfigStore    // organization rules (the mode)
	Counters counters.Store // persistence; nil keeps everything in memory
	Rec      *Recorder
	// Policy (optional) keeps the ledger of commitments the authority matrix adds up; «¿quién aprobaría esto?» reads it.
	Policy *PolicyService

	// Screener answers the sanctions and PEP screening of a new client; nil serves the lists the company loaded
	// (fin_onboarding.go). A connector of the company implements finrules.Screener.
	Screener finrules.Screener

	// Canon maps a user id to the identity of the human behind it (the same person with two accounts, ana@acme.com and
	// ana+compras@acme.com, must be one in the ledger). nil or "" keeps the id.
	Canon func(ctx context.Context, org, person string) string

	mu      sync.Mutex
	mem     map[string][]byte
	OrgID   string
	nowFunc func() time.Time
}

// SetNow replaces the clock (tests of the periodic reviews and of promises to pay).
func (s *SoD) SetNow(f func() time.Time) {
	s.mu.Lock()
	s.nowFunc = f
	s.mu.Unlock()
}

func (s *SoD) now() time.Time {
	if s.nowFunc != nil {
		return s.nowFunc()
	}
	return time.Now().UTC()
}

func (s *SoD) org(ctx context.Context) string { return OrgFrom(ctx, s.OrgID) }

// canon is the identity of the human behind a user id: two accounts of one person are one in the ledger.
func (s *SoD) canon(ctx context.Context, org, person string) string {
	if s == nil || s.Canon == nil || person == "" {
		return person
	}
	if c := s.Canon(ctx, org, person); c != "" {
		return c
	}
	return person
}

func (s *SoD) canonAll(ctx context.Context, org string, persons []string) []string {
	out := make([]string, 0, len(persons)*2)
	for _, p := range persons {
		out = append(out, p)
		if c := s.canon(ctx, org, p); c != p {
			out = append(out, c)
		}
	}
	return out
}

func (s *SoD) load(ctx context.Context, org, scope string, into any) error {
	var b []byte
	var err error
	if s.Counters != nil {
		b, err = s.Counters.LoadCounters(ctx, org, scope)
		if err != nil {
			return err
		}
	} else {
		b = s.mem[org+"\x00"+scope]
	}
	if len(b) == 0 {
		return nil
	}
	return json.Unmarshal(b, into)
}

func (s *SoD) save(ctx context.Context, org, scope string, v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	if s.Counters != nil {
		return s.Counters.SaveCounters(context.WithoutCancel(ctx), org, scope, b)
	}
	if s.mem == nil {
		s.mem = map[string][]byte{}
	}
	s.mem[org+"\x00"+scope] = b
	return nil
}

type dutyState struct {
	Records []DutyRecord `json:"records"`
}

// Note records what a person does (or what approving it will mean). A person that is not one (a system, a link)
// leaves nothing.
func (s *SoD) Note(ctx context.Context, person string, c policy.Classification, taskID, action string) {
	person = PersonID(person)
	if s == nil || person == "" || c.IsZero() {
		return
	}
	org := s.org(ctx)
	person = s.canon(ctx, org, person)
	s.mu.Lock()
	defer s.mu.Unlock()
	var st dutyState
	if err := s.load(ctx, org, scopeSoDDuties, &st); err != nil {
		return
	}
	for _, r := range st.Records { // the same task and action noted twice (a restart) is one entry
		if r.Person == person && r.TaskID == taskID && r.Action == action && r.TaskID != "" && r.Duty == c.Duty && r.Approves == c.Approves {
			return
		}
	}
	st.Records = append(st.Records, DutyRecord{Duty: c.Duty, Approves: c.Approves, Subjects: c.Subjects, Person: person, TaskID: taskID, Action: action, At: s.now()})
	if len(st.Records) > maxDutyRecords {
		st.Records = st.Records[len(st.Records)-maxDutyRecords:]
	}
	_ = s.save(ctx, org, scopeSoDDuties, st)
}

func (s *SoD) mode(ctx context.Context, org string) string {
	if s.Store == nil {
		return policy.SoDBlock
	}
	st, err := s.Store.GetOrgSettings(ctx, org)
	if err != nil {
		return policy.SoDBlock // rules that cannot be read fail towards the strict side
	}
	return st.Rules.Governance.SoDMode()
}

// Conflict implements DutyGuard: it reports the earlier work of any of the persons that is incompatible with the
// approval of ap (what approving it means is the record noted for its task and action).
func (s *SoD) Conflict(ctx context.Context, org string, ap domain.Approval, persons []string) (SoDConflict, bool) {
	if s == nil || len(persons) == 0 {
		return SoDConflict{}, false
	}
	mode := s.mode(ctx, org)
	if mode == policy.SoDOff {
		return SoDConflict{}, false
	}
	persons = s.canonAll(ctx, org, persons)
	s.mu.Lock()
	defer s.mu.Unlock()
	var st dutyState
	if err := s.load(ctx, org, scopeSoDDuties, &st); err != nil {
		return SoDConflict{}, false
	}
	var cur *DutyRecord
	for i := len(st.Records) - 1; i >= 0; i-- {
		r := st.Records[i]
		if r.TaskID != "" && r.TaskID == ap.TaskID && r.Action == ap.Action && r.Approves != "" {
			cur = &st.Records[i]
			break
		}
	}
	if cur == nil || len(cur.Subjects) == 0 {
		return SoDConflict{}, false
	}
	for _, r := range st.Records {
		if r.Duty == "" || (r.TaskID == cur.TaskID && r.Action == cur.Action) {
			continue
		}
		if slices.Contains(persons, r.Person) && policy.Incompatible(r.Duty, cur.Approves) && policy.OverlapSubjects(r.Subjects, cur.Subjects) {
			return SoDConflict{Mode: mode, Person: r.Person, Prior: r.Duty, Now: cur.Approves}, true
		}
	}
	return SoDConflict{}, false
}

// ApprovalResolved is told when an approval was approved: whoever decided it (and those they decided for) did the
// function that approving it means (approving a supplier or a bank change) on its subjects, so the ledger carries
// it and they cannot later approve, for instance, a payment to that supplier.
func (s *SoD) ApprovalResolved(ctx context.Context, org string, ap domain.Approval) {
	if s == nil || ap.TaskID == "" {
		return
	}
	s.mu.Lock()
	var st dutyState
	if err := s.load(ctx, org, scopeSoDDuties, &st); err != nil {
		s.mu.Unlock()
		return
	}
	var cur *DutyRecord
	for i := len(st.Records) - 1; i >= 0; i-- {
		r := st.Records[i]
		if r.TaskID == ap.TaskID && r.Action == ap.Action && r.Approves != "" {
			cur = &st.Records[i]
			break
		}
	}
	s.mu.Unlock()
	if cur == nil || len(cur.Subjects) == 0 || !policy.IsPriorDuty(cur.Approves) {
		return
	}
	seen := map[string]bool{}
	for _, d := range ap.Decisions {
		who := []string{d.By}
		for _, o := range d.OnBehalfOf {
			who = append(who, o.ID)
		}
		for _, w := range who {
			if p := PersonID(w); p != "" && !seen[p] {
				seen[p] = true
				s.Note(ctx, p, policy.Classification{Duty: cur.Approves, Subjects: cur.Subjects}, ap.TaskID, ap.Action+"#approved")
			}
		}
	}
}

// dutyWords are the plain words the person reads when the matrix refuses them.
var dutyWords = map[policy.Duty]string{
	policy.DutySupplierMaster:  "dar de alta o cambiar a este proveedor",
	policy.DutyBankData:        "registrar o cambiar sus datos bancarios",
	policy.DutyJournalPrepare:  "preparar este asiento",
	policy.DutyPaymentApprove:  "aprobar sus pagos",
	policy.DutyBankApprove:     "aprobar el cambio de datos bancarios",
	policy.DutySupplierApprove: "aprobar el alta o el cambio de este proveedor",
	policy.DutyBankVerify:      "verificar el cambio de datos bancarios",
	policy.DutyJournalReview:   "revisar el asiento",
	policy.DutyPeriodClose:     "firmar el cierre del periodo",

	policy.DutyCustomerMaster:     "dar de alta o cambiar a este cliente",
	policy.DutyCreditApprove:      "aprobar su límite de crédito",
	policy.DutyExpenseRecord:      "registrar estos gastos",
	policy.DutyExpenseAudit:       "hacer la auditoría de estos gastos",
	policy.DutyExpenseAuditReview: "aprobar los hallazgos de su auditoría",

	policy.DutyRequisition:     "pedir esta compra o preparar su orden",
	policy.DutyPOApprove:       "aprobar o liberar la orden de compra",
	policy.DutyGoodsReceipt:    "confirmar la recepción de lo comprado",
	policy.DutyInvoiceRegister: "registrar la factura del proveedor",
	policy.DutyMatchOverride:   "aprobar una factura que no cuadraba",
}

// Words is the sentence of a conflict, for the person (no codes).
func (c SoDConflict) Words() string {
	return fmt.Sprintf("Quien tuvo que ver con %s no puede %s: son funciones incompatibles. Lo debe decidir otra persona.",
		dutyWords[c.Prior], dutyWords[c.Now])
}

// ---- tools ----

// NoteTool records what a tool request means for the matrix (before it runs or asks for approval).
func (s *SoD) NoteTool(ctx context.Context, requestedBy string, tr ToolRequest, taskID string) {
	if s == nil {
		return
	}
	s.Note(ctx, requestedBy, policy.Classify(tr.Tool, tr.Action, tr.Args), taskID, tr.Action)
}

// ToolBlocked says whether a tool request posts an entry to a closed period.
func (s *SoD) ToolBlocked(ctx context.Context, tr ToolRequest) (string, bool) {
	if s == nil {
		return "", false
	}
	c := policy.Classify(tr.Tool, tr.Action, tr.Args)
	if c.Duty != policy.DutyJournalPrepare {
		return "", false
	}
	period := policy.PeriodOf(tr.Args)
	if period == "" {
		return "", false
	}
	return period, s.IsClosed(ctx, period)
}

// ---- workflow steps ----

// NotePlanned records the duty a template step carries (set by the catalog, never by the runtime) for the person
// who asked for the work.
func (s *SoD) NotePlanned(ctx context.Context, requestedBy string, t domain.Task, pt PlannedTask) {
	if s == nil || (pt.Duty == "" && pt.Approves == "") {
		return
	}
	s.noteAuditStep(ctx, t.ID, pt) // the audit of expenses is independent of whoever asked for it (fin_independence.go)
	c := policy.Classification{Duty: policy.Duty(pt.Duty), Approves: policy.Duty(pt.Approves), Subjects: plannedSubjects(pt.Subject)}
	if !policy.ValidDuty(c.Duty) && c.Duty != "" || !policy.ValidDuty(c.Approves) && c.Approves != "" {
		return
	}
	action := ""
	if pt.SignOff {
		action = SignOffAction
	}
	s.Note(ctx, requestedBy, c, t.ID, action)
}

func plannedSubjects(subject string) []string {
	subject = strings.TrimSpace(subject)
	if subject == "" {
		return nil
	}
	kind, v, ok := strings.Cut(subject, ":")
	if !ok {
		return []string{"subject:" + policy.NormalizeKey(subject)}
	}
	switch kind {
	case "period":
		return []string{"period:" + policy.NormalizePeriod(v)}
	case "supplier":
		return []string{"supplier:" + policy.SupplierKey(v)}
	case "customer":
		return []string{"customer:" + policy.SupplierKey(v)} // the same key as the customer named in a tool call
	case "po":
		return []string{"po:" + policy.PurchaseKey(v)} // the same key as the order named in a tool call
	}
	return []string{kind + ":" + policy.NormalizeKey(v)}
}

// taskRecord is the most recent record noted for a task.
func (s *SoD) taskRecords(ctx context.Context, taskID string) []DutyRecord {
	var st dutyState
	if err := s.load(ctx, s.org(ctx), scopeSoDDuties, &st); err != nil {
		return nil
	}
	var out []DutyRecord
	for _, r := range st.Records {
		if r.TaskID == taskID {
			out = append(out, r)
		}
	}
	return out
}

// PlannedBlocked says whether a step that prepares entries is for a closed period.
func (s *SoD) PlannedBlocked(ctx context.Context, taskID string) (string, bool) {
	if s == nil {
		return "", false
	}
	s.mu.Lock()
	recs := s.taskRecords(ctx, taskID)
	s.mu.Unlock()
	for _, r := range recs {
		if r.Duty != policy.DutyJournalPrepare {
			continue
		}
		for _, sub := range r.Subjects {
			if p, ok := strings.CutPrefix(sub, "period:"); ok && s.IsClosed(ctx, p) {
				return p, true
			}
		}
	}
	return "", false
}

// SignedOff is told when a sign-off step was signed: a signature that closes a period locks it.
func (s *SoD) SignedOff(ctx context.Context, taskID string, by []string) {
	if s == nil {
		return
	}
	s.mu.Lock()
	recs := s.taskRecords(ctx, taskID)
	s.mu.Unlock()
	for _, r := range recs {
		if r.Approves != policy.DutyPeriodClose {
			continue
		}
		for _, sub := range r.Subjects {
			if p, ok := strings.CutPrefix(sub, "period:"); ok {
				s.Close(ctx, p, by)
			}
		}
	}
}

// ---- periods ----

func (s *SoD) locks(ctx context.Context, org string) map[string]PeriodLock {
	m := map[string]PeriodLock{}
	_ = s.load(ctx, org, scopePeriodLock, &m)
	if m == nil {
		m = map[string]PeriodLock{}
	}
	return m
}

// IsClosed reports whether the period takes no new entries.
func (s *SoD) IsClosed(ctx context.Context, period string) bool {
	if s == nil {
		return false
	}
	period = policy.NormalizePeriod(period)
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.locks(ctx, s.org(ctx))[period].Closed
}

// Close locks a period (the sign-off of the close).
func (s *SoD) Close(ctx context.Context, period string, by []string) {
	period = policy.NormalizePeriod(period)
	if s == nil || period == "" {
		return
	}
	org := s.org(ctx)
	s.mu.Lock()
	m := s.locks(ctx, org)
	m[period] = PeriodLock{Period: period, Closed: true, ClosedAt: s.now(), ClosedBy: by}
	_ = s.save(ctx, org, scopePeriodLock, m)
	s.mu.Unlock()
	if s.Rec != nil {
		s.Rec.Audit(ctx, domain.AuditLog{Actor: "system", Action: "period.closed", Entity: "period", EntityID: period, Details: map[string]any{"by": by}})
	}
}

// Reopen opens a closed period again. Only a person authorized by the caller (the API checks the function of
// finance) may, with a written reason; the attempt is audited either way.
func (s *SoD) Reopen(ctx context.Context, period, by, reason string, authorized bool) error {
	period = policy.NormalizePeriod(period)
	reason = strings.TrimSpace(reason)
	audit := func(action string, d map[string]any) {
		if s.Rec != nil {
			s.Rec.Audit(ctx, domain.AuditLog{Actor: by, Action: action, Entity: "period", EntityID: period, Details: d})
		}
	}
	if !authorized {
		audit("period.reopen_refused", map[string]any{"reason": "not_authorized"})
		return fmt.Errorf("%w: solo quien tiene la función de finanzas puede reabrir un periodo cerrado", domain.ErrForbidden)
	}
	if len([]rune(reason)) < MinReopenNote {
		return fmt.Errorf("%w: para reabrir un periodo hay que dejar el motivo por escrito (al menos %d letras)", domain.ErrInvalid, MinReopenNote)
	}
	org := s.org(ctx)
	s.mu.Lock()
	m := s.locks(ctx, org)
	l, ok := m[period]
	if !ok || !l.Closed {
		s.mu.Unlock()
		return fmt.Errorf("%w: ese periodo no está cerrado", domain.ErrNotFound)
	}
	now := s.now()
	l.Closed, l.ReopenedAt, l.ReopenedBy, l.Reason = false, &now, by, reason
	m[period] = l
	err := s.save(ctx, org, scopePeriodLock, m)
	s.mu.Unlock()
	if err != nil {
		return err
	}
	audit("period.reopened", map[string]any{"note": reason})
	return nil
}

// Periods lists the periods that were ever closed, newest first.
func (s *SoD) Periods(ctx context.Context) []PeriodLock {
	s.mu.Lock()
	m := s.locks(ctx, s.org(ctx))
	s.mu.Unlock()
	out := make([]PeriodLock, 0, len(m))
	for _, l := range m {
		out = append(out, l)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Period > out[j].Period })
	return out
}

// ApprovalEndedWithout is called when an approval ends without being approved: its commitment leaves the window.
func (s *SoD) ApprovalEndedWithout(ctx context.Context, org string, ap domain.Approval) {
	if s == nil || s.Policy == nil {
		return
	}
	s.Policy.ForgetCommitments(ctx, org, ap.TaskID)
}
