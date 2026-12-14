// Package directory brings the people directory of the company's identity provider into the offices: the department and
// the manager of each person come from the IdP (SCIM enterprise extension, or the claims of the OIDC sign-in), the
// IdP's department names are mapped by an administrator to the offices of the tree, and joiners, movers and leavers
// change what each person can reach, with everything audited. (Audit of business: estructura-y-personas.md #5 and
// adopcion-y-despliegue.md #4.)
//
// Rules this package keeps:
//   - A department the IdP sends that nobody mapped is NEVER turned into an office: the person waits in a review queue
//     with General only, until an administrator maps it (or marks it as ignored).
//   - What the directory granted is tracked per person (Person.OfficeID). A mover loses the old branch (the office and
//     the offices below it, and the agent shares given there) at the moment the IdP says so, before anything new is given.
//   - A leaver loses everything at once: leadership is handed to their manager, every office row and agent share goes,
//     the API tokens they created stop working, and the agents they answered for are listed in the audit.
//   - Everything is scoped to the organization of the caller; a manager reference that names someone of another
//     organization simply does not resolve.
//   - Repeating the same message changes nothing and writes no audit entry; a manager loop or a person who is their
//     own manager is refused and the previous manager stays.
package directory

import (
	"context"
	"errors"
	"slices"
	"strings"
	"sync"
	"time"
	"unicode"

	"aiworkforce/backend/internal/offices"
)

// Source says where an attribute came from.
const (
	SourceSCIM = "scim"
	SourceSSO  = "sso"
)

// maxManagerDepth bounds every walk up the manager chain (a loop that slipped in must not hang a request).
const maxManagerDepth = 32

// ErrInvalid is returned for an unusable input (the API maps it to 400).
var ErrInvalid = errors.New("directory: invalid")

// ErrNotFound is returned when a mapping or a person does not exist.
var ErrNotFound = errors.New("directory: not found")

// Settings holds the names of the OIDC claims that carry the department and the manager (empty = not used).
type Settings struct {
	DepartmentClaim string    `json:"department_claim"`
	ManagerClaim    string    `json:"manager_claim"`
	UpdatedBy       string    `json:"updated_by,omitempty"`
	UpdatedAt       time.Time `json:"updated_at"`
}

// Mapping sends one IdP department (by its normalized key) to an office, or marks it as ignored (no office access).
type Mapping struct {
	Key       string    `json:"key"`
	Label     string    `json:"label"`
	OfficeID  string    `json:"office_id"`
	Ignored   bool      `json:"ignored"`
	UpdatedBy string    `json:"updated_by,omitempty"`
	UpdatedAt time.Time `json:"updated_at"`
}

// Person is what the directory knows about one account of the organization.
type Person struct {
	UserID        string    `json:"user_id"`
	Source        string    `json:"source"`
	Department    string    `json:"department"`      // as the IdP wrote it
	DeptKey       string    `json:"dept_key"`        // normalized
	OfficeID      string    `json:"office_id"`       // the office the directory granted ("" = none)
	Review        bool      `json:"review"`          // the department is not mapped: waiting in the queue
	ManagerRef    string    `json:"manager_ref"`     // what the IdP sent
	ManagerUserID string    `json:"manager_user_id"` // resolved ("" = unknown yet, or none)
	UpdatedAt     time.Time `json:"updated_at"`
}

// Store is the persistence port (memory, or Postgres: migration 1230).
type Store interface {
	GetSettings(ctx context.Context, org string) (Settings, error)
	PutSettings(ctx context.Context, org string, s Settings) error
	ListMappings(ctx context.Context, org string) ([]Mapping, error)
	GetMapping(ctx context.Context, org, key string) (Mapping, bool, error)
	PutMapping(ctx context.Context, org string, m Mapping) error
	DeleteMapping(ctx context.Context, org, key string) error
	GetPerson(ctx context.Context, org, userID string) (Person, bool, error)
	PutPerson(ctx context.Context, org string, p Person) error
	DeletePerson(ctx context.Context, org, userID string) error
	ListPeople(ctx context.Context, org string) ([]Person, error)
	// Waiting lists the people whose manager the IdP named but did not resolve yet.
	Waiting(ctx context.Context, org string) ([]Person, error)
}

// Offices is what the service needs of the offices (offices.Service implements it).
type Offices interface {
	Fresh(ctx context.Context, org string) (*offices.Model, error)
	AddMember(ctx context.Context, org string, v offices.Viewer, id, user, role string) (offices.Office, error)
	RemoveMember(ctx context.Context, org string, v offices.Viewer, id, user string) (offices.Office, error)
	SetAgentAccess(ctx context.Context, org string, v offices.Viewer, agentID string, in offices.AccessInput) (offices.EffectiveAccess, error)
}

// Member is an account of the organization.
type Member struct{ UserID, Email string }

// Service holds the logic. Safe for concurrent use.
type Service struct {
	Store   Store
	Offices Offices
	// Members lists the accounts of the organization (the manager reference is looked up among them only).
	Members func(ctx context.Context, org string) ([]Member, error)
	// ExternalIDs maps the IdP's own ids (SCIM externalId) of the organization's provisioned users to their account id.
	ExternalIDs func(ctx context.Context, org string) (map[string]string, error)
	// RevokeCredentials ends what the person created that outlives a session (API tokens); it returns how many.
	RevokeCredentials func(ctx context.Context, org, userID string) (int, error)
	Audit             func(ctx context.Context, org, actor, action string, details map[string]any)
	// OnLeave (optional) is told of a completed departure: HR opens the offboarding checklist (internal/hrlegal). It must
	// not fail the departure.
	OnLeave func(ctx context.Context, org, actor, userID string, res LeaveResult)
	// OnMove (optional) is told when a person is put in a new office by the directory: from == "" is a joiner (their
	// first office), otherwise a mover. IT opens the access request from the template of the position. It runs while the
	// directory is locked: it must not call the directory back, and it must not fail the change.
	OnMove func(ctx context.Context, org, actor, userID, from, to string)
	Now     func() time.Time

	mu sync.Mutex // serializes the writes of one process (check then write)
}

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action string, d map[string]any) {
	if s.Audit != nil {
		s.Audit(ctx, org, actor, action, d)
	}
}

// system is the viewer the directory acts as: it changes structure on behalf of the IdP, so it is an administrator of
// the offices; who asked is in the audit.
func system(actor string) offices.Viewer { return offices.Viewer{UserID: actor, Admin: true} }

// NormKey is how IdP department names are compared: letters and digits only, lower case, spaces collapsed. «Cuentas
// por Pagar», «cuentas  por pagar » and «CUENTAS POR PAGAR» are the same department.
func NormKey(label string) string {
	var b strings.Builder
	space := false
	for _, r := range strings.TrimSpace(label) {
		switch {
		case unicode.IsLetter(r) || unicode.IsDigit(r):
			if space && b.Len() > 0 {
				b.WriteByte(' ')
			}
			space = false
			b.WriteRune(unicode.ToLower(r))
		default:
			space = true
		}
	}
	return b.String()
}

func normRef(ref string) string { return strings.ToLower(strings.TrimSpace(ref)) }

// Attrs is what an IdP says about one person. A nil field was not sent and changes nothing; an empty string clears.
type Attrs struct {
	UserID     string
	Source     string
	Department *string
	Manager    *string
}

// Outcome says what an Apply changed (for the tests and the audit).
type Outcome struct {
	Changed      bool
	AddedTo      string
	RemovedFrom  []string
	Review       bool
	ManagerError string // "self", "loop" or ""
}

// ---- manager ----

func (s *Service) resolve(ctx context.Context, org, ref string) string {
	ref = normRef(ref)
	if ref == "" {
		return ""
	}
	if s.Members != nil {
		ms, err := s.Members(ctx, org)
		if err == nil {
			for _, m := range ms {
				if m.UserID == ref || strings.EqualFold(m.Email, ref) {
					return m.UserID
				}
			}
		}
	}
	if s.ExternalIDs != nil {
		if ids, err := s.ExternalIDs(ctx, org); err == nil {
			for ext, uid := range ids {
				if strings.EqualFold(ext, ref) {
					// the account must belong to this organization (the map is the org's own, this is belt and braces)
					if s.Members != nil {
						if ms, err := s.Members(ctx, org); err == nil && !slices.ContainsFunc(ms, func(m Member) bool { return m.UserID == uid }) {
							return ""
						}
					}
					return uid
				}
			}
		}
	}
	return ""
}

// wouldLoop reports whether making mgr the manager of user closes a circle.
func (s *Service) wouldLoop(ctx context.Context, org, user, mgr string) bool {
	cur := mgr
	for i := 0; i < maxManagerDepth && cur != ""; i++ {
		if cur == user {
			return true
		}
		p, ok, err := s.Store.GetPerson(ctx, org, cur)
		if err != nil || !ok {
			return false
		}
		cur = p.ManagerUserID
	}
	return cur != "" // a chain this long is a loop for every practical purpose
}

// ManagerOf is the manager of a person ("" = none known).
func (s *Service) ManagerOf(ctx context.Context, org, user string) string {
	p, ok, err := s.Store.GetPerson(ctx, org, user)
	if err != nil || !ok {
		return ""
	}
	return p.ManagerUserID
}

// ManagerChain returns the managers above a person, nearest first (at most maxManagerDepth, never repeating anybody).
func (s *Service) ManagerChain(ctx context.Context, org, user string) []string {
	var out []string
	seen := map[string]bool{user: true}
	cur := user
	for i := 0; i < maxManagerDepth; i++ {
		m := s.ManagerOf(ctx, org, cur)
		if m == "" || seen[m] {
			break
		}
		seen[m] = true
		out = append(out, m)
		cur = m
	}
	return out
}

// setManager applies a manager reference to p (not stored yet) and says why it was refused ("" = fine). A reference
// that does not resolve yet is kept and tried again when new people arrive.
func (s *Service) setManager(ctx context.Context, org, actor string, p *Person, ref string) (changed bool, refused string) {
	ref = normRef(ref)
	mgr := s.resolve(ctx, org, ref)
	if ref == p.ManagerRef && mgr == p.ManagerUserID {
		return false, ""
	}
	if mgr == p.UserID && mgr != "" {
		s.audit(ctx, org, actor, "directory.manager_refused", map[string]any{"user_id": p.UserID, "reason": "self"})
		return false, "self"
	}
	if mgr != "" && s.wouldLoop(ctx, org, p.UserID, mgr) {
		s.audit(ctx, org, actor, "directory.manager_refused", map[string]any{"user_id": p.UserID, "manager_id": mgr, "reason": "loop"})
		return false, "loop"
	}
	old := p.ManagerUserID
	p.ManagerRef, p.ManagerUserID = ref, mgr
	s.audit(ctx, org, actor, "directory.manager_changed", map[string]any{"user_id": p.UserID, "from": old, "to": mgr, "resolved": mgr != "" || ref == ""})
	return true, ""
}

// resolveWaiting gives their manager to the people whose manager the IdP named before that manager existed here.
func (s *Service) resolveWaiting(ctx context.Context, org, actor string) {
	ws, err := s.Store.Waiting(ctx, org)
	if err != nil {
		return
	}
	for _, w := range ws {
		p := w
		if s.resolve(ctx, org, p.ManagerRef) == "" {
			continue
		}
		if ch, _ := s.setManager(ctx, org, actor, &p, p.ManagerRef); ch {
			p.UpdatedAt = s.now()
			_ = s.Store.PutPerson(ctx, org, p)
		}
	}
}

// ---- department ----

// Apply records what the IdP says about a person and brings their access in line with it. It is idempotent.
func (s *Service) Apply(ctx context.Context, org, actor string, a Attrs) (Outcome, error) {
	if org == "" || a.UserID == "" {
		return Outcome{}, ErrInvalid
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	p, found, err := s.Store.GetPerson(ctx, org, a.UserID)
	if err != nil {
		return Outcome{}, err
	}
	if !found {
		p = Person{UserID: a.UserID}
	}
	var out Outcome
	if a.Source != "" {
		p.Source = a.Source
	}
	if a.Manager != nil {
		ch, refused := s.setManager(ctx, org, actor, &p, *a.Manager)
		out.Changed = out.Changed || ch
		out.ManagerError = refused
	}
	if a.Department != nil {
		label := strings.TrimSpace(*a.Department)
		if len([]rune(label)) > 200 {
			label = string([]rune(label)[:200])
		}
		if key := NormKey(label); key != p.DeptKey {
			p.Department, p.DeptKey = label, key
			out.Changed = true
		} else if label != p.Department {
			p.Department = label // same department, other spelling: nothing to do but remember how it is written
		}
	}
	fromOffice := p.OfficeID
	rec, err := s.reconcile(ctx, org, actor, &p)
	if err != nil {
		return out, err
	}
	out.Changed = out.Changed || rec.Changed
	out.AddedTo, out.RemovedFrom, out.Review = rec.AddedTo, rec.RemovedFrom, p.Review
	if s.OnMove != nil && rec.AddedTo != "" {
		defer s.OnMove(ctx, org, actor, p.UserID, fromOffice, rec.AddedTo)
	}
	if out.Changed || !found {
		p.UpdatedAt = s.now()
		if err := s.Store.PutPerson(ctx, org, p); err != nil {
			return out, err
		}
	}
	s.resolveWaiting(ctx, org, actor)
	return out, nil
}

// desired is the office a department key maps to: ok false = no mapping (the review queue); "" with ok = ignored.
func (s *Service) desired(ctx context.Context, org string, m *offices.Model, key string) (office string, ok bool) {
	if key == "" {
		return "", true
	}
	mp, found, err := s.Store.GetMapping(ctx, org, key)
	if err != nil || !found {
		return "", false
	}
	if mp.Ignored {
		return "", true
	}
	if o, exists := m.Office(mp.OfficeID); !exists || o.General {
		return "", false // the office was deleted or is General: the mapping no longer points anywhere
	}
	return mp.OfficeID, true
}

// reconcile makes the person's directory-granted office equal what their department maps to now.
func (s *Service) reconcile(ctx context.Context, org, actor string, p *Person) (Outcome, error) {
	var out Outcome
	m, err := s.Offices.Fresh(ctx, org)
	if err != nil {
		return out, err
	}
	if _, member := m.Person(p.UserID); !member {
		return out, nil // not active here: nothing to grant; it is reconciled when they are activated
	}
	want, mapped := s.desired(ctx, org, m, p.DeptKey)
	review := !mapped
	if want == p.OfficeID && review == p.Review {
		return out, nil
	}
	v := system(actor)
	// 1. the old branch goes first: a mover is never in two departments' hands
	if p.OfficeID != "" && p.OfficeID != want {
		removed, err := s.revokeBranch(ctx, org, v, m, p.UserID, p.OfficeID)
		if err != nil {
			return out, err
		}
		out.RemovedFrom = removed
		out.Changed = true
	}
	// 2. the new one
	if want != "" && want != p.OfficeID {
		if _, err := s.Offices.AddMember(ctx, org, v, want, p.UserID, offices.RoleMember); err != nil {
			return out, err
		}
		out.AddedTo, out.Changed = want, true
	}
	led := ledOffices(m, p.UserID, out.RemovedFrom)
	from := p.OfficeID
	p.OfficeID, p.Review = want, review
	out.Changed = true
	d := map[string]any{"user_id": p.UserID, "department": p.Department, "from_office": from, "to_office": want, "removed_from": out.RemovedFrom, "review": review}
	if len(led) > 0 {
		d["leadership_vacated"] = led
	}
	s.audit(ctx, org, actor, "directory.department_changed", d)
	if review && p.DeptKey != "" {
		s.audit(ctx, org, actor, "directory.department_unmapped", map[string]any{"user_id": p.UserID, "department": p.Department})
	}
	return out, nil
}

func ledOffices(m *offices.Model, user string, among []string) []string {
	var out []string
	for _, id := range among {
		if slices.Contains(m.ExplicitLeads(id), user) {
			out = append(out, id)
		}
	}
	return out
}

// revokeBranch takes the person out of an office and every office below it, and removes the agent shares they were
// given in that branch. It returns the offices they were removed from.
func (s *Service) revokeBranch(ctx context.Context, org string, v offices.Viewer, m *offices.Model, user, root string) ([]string, error) {
	branch := append([]string{root}, m.Descendants(root)...)
	var removed []string
	for _, id := range branch {
		if !slices.Contains(m.MemberOfficesOf(user), id) {
			continue
		}
		if _, err := s.Offices.RemoveMember(ctx, org, v, id, user); err != nil {
			return removed, err
		}
		removed = append(removed, id)
	}
	if err := s.dropShares(ctx, org, v, m, user, branch); err != nil {
		return removed, err
	}
	return removed, nil
}

// dropShares removes the person from the share lists of the agents of the given offices.
func (s *Service) dropShares(ctx context.Context, org string, v offices.Viewer, m *offices.Model, user string, among []string) error {
	for _, ag := range m.Agents() {
		ea := m.Agent(ag.ID)
		if !slices.Contains(among, ea.OfficeID) || ea.OwnerKind == offices.OwnerPerson && ea.OwnerID == user {
			continue
		}
		i := slices.IndexFunc(ea.Shares, func(sh offices.Share) bool { return sh.UserID == user })
		if i < 0 {
			continue
		}
		keep := []offices.Share{}
		for _, sh := range ea.Shares {
			if _, here := m.Person(sh.UserID); here && sh.UserID != user { // the shares of people who left earlier go too
				keep = append(keep, sh)
			}
		}
		if _, err := s.Offices.SetAgentAccess(ctx, org, v, ag.ID, offices.AccessInput{Shares: keep}); err != nil {
			return err
		}
	}
	return nil
}

// Reconcile re-reads the mapping for one person (used when they are activated, and when a mapping changes).
func (s *Service) Reconcile(ctx context.Context, org, actor, userID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	p, found, err := s.Store.GetPerson(ctx, org, userID)
	if err != nil || !found {
		return err
	}
	if _, err := s.reconcile(ctx, org, actor, &p); err != nil {
		return err
	}
	p.UpdatedAt = s.now()
	return s.Store.PutPerson(ctx, org, p)
}

// Purge removes whatever access rows a previous stay of the person left behind (they are invisible while the person is
// not a member, and would come back to life on re-activation). It runs right after the account became a member again.
func (s *Service) Purge(ctx context.Context, org, actor, userID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.purge(ctx, org, actor, userID)
}

func (s *Service) purge(ctx context.Context, org, actor, userID string) error {
	m, err := s.Offices.Fresh(ctx, org)
	if err != nil {
		return err
	}
	v := system(actor)
	stale := m.MemberOfficesOf(userID)
	for _, id := range stale {
		if _, err := s.Offices.RemoveMember(ctx, org, v, id, userID); err != nil {
			return err
		}
	}
	if len(stale) > 0 {
		if err := s.dropShares(ctx, org, v, m, userID, allOffices(m)); err != nil {
			return err
		}
		s.audit(ctx, org, actor, "directory.stale_access_removed", map[string]any{"user_id": userID, "offices": stale})
	}
	if p, found, err := s.Store.GetPerson(ctx, org, userID); err == nil && found && p.OfficeID != "" {
		p.OfficeID, p.Review = "", false // everything was taken away: the next reconcile grants again from the mapping
		return s.Store.PutPerson(ctx, org, p)
	}
	return nil
}

// Joined runs when an existing account becomes active again in the organization (SCIM re-activates it): the old rows
// go (Purge) and the person gets exactly what their department maps to today.
func (s *Service) Joined(ctx context.Context, org, actor, userID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err := s.purge(ctx, org, actor, userID); err != nil {
		return err
	}
	p, found, err := s.Store.GetPerson(ctx, org, userID)
	if err != nil || !found {
		return err
	}
	if _, err := s.reconcile(ctx, org, actor, &p); err != nil {
		return err
	}
	p.UpdatedAt = s.now()
	return s.Store.PutPerson(ctx, org, p)
}

func allOffices(m *offices.Model) []string {
	out := make([]string, 0, len(m.Offices()))
	for _, o := range m.Offices() {
		out = append(out, o.ID)
	}
	return out
}

// LeaveResult says what a departure took away (the audit carries the same).
type LeaveResult struct {
	Offices         []string
	HandedTo        string   // the manager who took the leadership ("" = none)
	LedOffices      []string // offices the person led
	Agents          []string // agents they answered for or owned
	Credentials     int
	SharesDropped   bool
	NoManagerToLead bool
}

// Leave takes everything from a person who is leaving (deactivated, deleted at the IdP): it must run while they are
// still a member, before their membership is removed. It never fails halfway silently: an error is returned and the
// caller must not complete the departure without retrying.
func (s *Service) Leave(ctx context.Context, org, actor, userID string) (LeaveResult, error) {
	var res LeaveResult
	s.mu.Lock()
	defer s.mu.Unlock()
	m, err := s.Offices.Fresh(ctx, org)
	if err != nil {
		return res, err
	}
	v := system(actor)
	res.Offices = m.MemberOfficesOf(userID)
	// agents that answer to this person: found now, while the model still knows them
	for _, ag := range m.Agents() {
		ea := m.Agent(ag.ID)
		if ea.OwnerKind == offices.OwnerPerson && ea.OwnerID == userID || m.ResponsibleOf(ag.ID).UserID == userID && !m.ResponsibleOf(ag.ID).Implicit {
			res.Agents = append(res.Agents, ag.ID)
		}
	}
	// leadership: handed to the nearest manager who is still here, so what waits for the leader keeps an owner
	var mgr string
	for _, id := range res.Offices {
		if slices.Contains(m.ExplicitLeads(id), userID) {
			res.LedOffices = append(res.LedOffices, id)
		}
	}
	if len(res.LedOffices) > 0 {
		for _, c := range s.ManagerChain(ctx, org, userID) {
			if _, ok := m.Person(c); ok && c != userID {
				mgr = c
				break
			}
		}
		if mgr == "" {
			res.NoManagerToLead = true
		} else {
			for _, id := range res.LedOffices {
				if _, err := s.Offices.AddMember(ctx, org, v, id, mgr, offices.RoleLead); err != nil {
					return res, err
				}
			}
			res.HandedTo = mgr
		}
	}
	for _, id := range res.Offices {
		if _, err := s.Offices.RemoveMember(ctx, org, v, id, userID); err != nil {
			return res, err
		}
	}
	if err := s.dropShares(ctx, org, v, m, userID, allOffices(m)); err != nil {
		return res, err
	}
	res.SharesDropped = true
	if s.RevokeCredentials != nil {
		n, err := s.RevokeCredentials(ctx, org, userID)
		if err != nil {
			return res, err
		}
		res.Credentials = n
	}
	// the people who reported to them now have no manager: the next message of the IdP names the new one
	if all, err := s.Store.ListPeople(ctx, org); err == nil {
		for _, q := range all {
			if q.ManagerUserID == userID {
				q.ManagerUserID = ""
				q.UpdatedAt = s.now()
				_ = s.Store.PutPerson(ctx, org, q)
			}
		}
	}
	if p, ok, _ := s.Store.GetPerson(ctx, org, userID); ok {
		p.OfficeID, p.UpdatedAt = "", s.now()
		_ = s.Store.PutPerson(ctx, org, p)
	}
	s.audit(ctx, org, actor, "directory.leaver", map[string]any{"user_id": userID, "offices": res.Offices, "led": res.LedOffices,
		"leadership_handed_to": res.HandedTo, "no_manager": res.NoManagerToLead, "agents_without_responsible": res.Agents, "api_tokens_revoked": res.Credentials})
	if s.OnLeave != nil {
		s.OnLeave(ctx, org, actor, userID, res)
	}
	return res, nil
}

// ---- administration ----

// GetSettings returns the claim names.
func (s *Service) GetSettings(ctx context.Context, org string) (Settings, error) {
	return s.Store.GetSettings(ctx, org)
}

var claimName = func(c string) bool {
	if c == "" {
		return true
	}
	if len(c) > 80 {
		return false
	}
	for _, r := range c {
		if !(unicode.IsLetter(r) || unicode.IsDigit(r) || strings.ContainsRune("_-.:/", r)) {
			return false
		}
	}
	return true
}

// PutSettings stores the OIDC claim names.
func (s *Service) PutSettings(ctx context.Context, org, actor string, in Settings) (Settings, error) {
	in.DepartmentClaim, in.ManagerClaim = strings.TrimSpace(in.DepartmentClaim), strings.TrimSpace(in.ManagerClaim)
	if !claimName(in.DepartmentClaim) || !claimName(in.ManagerClaim) {
		return Settings{}, ErrInvalid
	}
	in.UpdatedBy, in.UpdatedAt = actor, s.now()
	if err := s.Store.PutSettings(ctx, org, in); err != nil {
		return Settings{}, err
	}
	s.audit(ctx, org, actor, "directory.settings_changed", map[string]any{"department_claim": in.DepartmentClaim, "manager_claim": in.ManagerClaim})
	return in, nil
}

// QueueItem is one department the IdP sent that nobody mapped, with the people waiting.
type QueueItem struct {
	Key    string   `json:"key"`
	Label  string   `json:"label"`
	People []string `json:"people"`
}

// Queue lists the unmapped departments, most people first.
func (s *Service) Queue(ctx context.Context, org string) ([]QueueItem, error) {
	ps, err := s.Store.ListPeople(ctx, org)
	if err != nil {
		return nil, err
	}
	by := map[string]*QueueItem{}
	var order []string
	for _, p := range ps {
		if !p.Review || p.DeptKey == "" {
			continue
		}
		it := by[p.DeptKey]
		if it == nil {
			it = &QueueItem{Key: p.DeptKey, Label: p.Department}
			by[p.DeptKey] = it
			order = append(order, p.DeptKey)
		}
		it.People = append(it.People, p.UserID)
	}
	out := make([]QueueItem, 0, len(order))
	for _, k := range order {
		out = append(out, *by[k])
	}
	slices.SortFunc(out, func(a, b QueueItem) int {
		if len(a.People) != len(b.People) {
			return len(b.People) - len(a.People)
		}
		return strings.Compare(a.Key, b.Key)
	})
	return out, nil
}

// Mappings lists the mappings.
func (s *Service) Mappings(ctx context.Context, org string) ([]Mapping, error) {
	return s.Store.ListMappings(ctx, org)
}

// Map sends an IdP department to an office (officeID) or ignores it (ignored); the people waiting in the queue and
// the ones already placed by an older mapping are reconciled at once. The office must exist and not be General.
func (s *Service) Map(ctx context.Context, org, actor, label, officeID string, ignored bool) (Mapping, error) {
	key := NormKey(label)
	if key == "" || len([]rune(label)) > 200 {
		return Mapping{}, ErrInvalid
	}
	if !ignored {
		m, err := s.Offices.Fresh(ctx, org)
		if err != nil {
			return Mapping{}, err
		}
		if o, ok := m.Office(officeID); !ok || o.General {
			return Mapping{}, ErrInvalid
		}
	} else {
		officeID = ""
	}
	mp := Mapping{Key: key, Label: strings.TrimSpace(label), OfficeID: officeID, Ignored: ignored, UpdatedBy: actor, UpdatedAt: s.now()}
	if err := s.Store.PutMapping(ctx, org, mp); err != nil {
		return Mapping{}, err
	}
	s.audit(ctx, org, actor, "directory.mapping_set", map[string]any{"department": mp.Label, "office_id": officeID, "ignored": ignored})
	return mp, s.reconcileKey(ctx, org, actor, key)
}

// Unmap removes a mapping; its people go back to the queue and lose the office the mapping gave them.
func (s *Service) Unmap(ctx context.Context, org, actor, key string) error {
	if _, ok, err := s.Store.GetMapping(ctx, org, key); err != nil {
		return err
	} else if !ok {
		return ErrNotFound
	}
	if err := s.Store.DeleteMapping(ctx, org, key); err != nil {
		return err
	}
	s.audit(ctx, org, actor, "directory.mapping_removed", map[string]any{"key": key})
	return s.reconcileKey(ctx, org, actor, key)
}

func (s *Service) reconcileKey(ctx context.Context, org, actor, key string) error {
	ps, err := s.Store.ListPeople(ctx, org)
	if err != nil {
		return err
	}
	for _, p := range ps {
		if p.DeptKey == key {
			if err := s.Reconcile(ctx, org, actor, p.UserID); err != nil {
				return err
			}
		}
	}
	return nil
}

// People lists what the directory knows of everybody (the administration screen).
func (s *Service) People(ctx context.Context, org string) ([]Person, error) {
	return s.Store.ListPeople(ctx, org)
}

// Refresh drops what the offices cached about the organization: a person joined or left, or moved.
func (s *Service) Refresh(org string) {
	if r, ok := s.Offices.(interface{ Invalidate(org string) }); ok {
		r.Invalidate(org)
	}
}

// Person returns what the directory knows about one account.
func (s *Service) Person(ctx context.Context, org, userID string) (Person, bool) {
	p, ok, err := s.Store.GetPerson(ctx, org, userID)
	return p, ok && err == nil
}

// FromFederated is the hook of the OIDC sign-in: the department and manager the token carried (when the organization
// maps those claims) are applied like the ones SCIM sends. It never fails the sign-in; a problem is audited.
func (s *Service) FromFederated(ctx context.Context, org, userID string, department, manager *string) {
	if department == nil && manager == nil {
		return
	}
	if _, err := s.Apply(ctx, org, "sso", Attrs{UserID: userID, Source: SourceSSO, Department: department, Manager: manager}); err != nil {
		s.audit(ctx, org, "sso", "directory.sync_failed", map[string]any{"user_id": userID, "step": "apply"})
	}
	s.Refresh(org)
}
