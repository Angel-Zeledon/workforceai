// Package membership is "Tipos de persona" and "Pertenencias secundarias": who a person is for the company and until
// when (docs/auditoria-negocio/estructura-y-personas.md #6 and #8).
//
//   - Kind: employee, contractor, external (guest) or auditor. Everybody who is not an employee has a SPONSOR (an
//     internal person who answers for them) and an END DATE. An external and an auditor are guests: they are in no
//     department by default and see only what was explicitly shared with them; they never lead a department and never
//     decide an approval (an auditor reads). A contractor works like an employee but cannot decide a financial step.
//   - The end date holds by itself: Check is the gate in front of every request, login and refresh (it reads the clock,
//     so the access is closed the second the date passes), and Sweep then cleans up behind it: sessions, the
//     membership, the offices and teams, and it tells the sponsor which approvals changed hands.
//   - Matrix: a person has one primary department and any number of secondary ones, each with its own role and an
//     optional end date. The access is still the explicit office membership; a secondary membership opens that office
//     and nothing else.
//
// Time is injected (Service.Now); nothing here sleeps. Sweep is what a loop calls.
package membership

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"time"

	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/domain"
)

// Kinds of person.
const (
	KindEmployee   = "employee"
	KindContractor = "contractor"
	KindExternal   = "external"
	KindAuditor    = "auditor"
)

// Limits.
const (
	// NoticeDays is how many days before the end the sponsor is told.
	NoticeDays = 7
	// MaxDays is the longest access of a non-employee in one go: it is renewed on purpose, never forgotten.
	MaxDays = 365
	// MaxTitle bounds the free text of a role.
	MaxTitle = 120
)

// KindValid reports whether k is a known kind.
func KindValid(k string) bool {
	return k == KindEmployee || k == KindContractor || k == KindExternal || k == KindAuditor
}

// Guest reports whether the kind is one that sees only what was explicitly shared with it (external and auditor).
func Guest(kind string) bool { return kind == KindExternal || kind == KindAuditor }

// MayLead reports whether a person of the kind can lead a department.
func MayLead(kind string) bool { return !Guest(kind) }

// MayDecideFinancial reports whether a person of the kind can decide an approval about money (a payment, an invoice, a
// transfer, a payroll): only an employee. The business may still give the others the rest of the approvals.
func MayDecideFinancial(kind string) bool { return kind == "" || kind == KindEmployee }

// MayDecide reports whether a person of the kind can decide approvals at all (an auditor and an external cannot).
func MayDecide(kind string) bool { return !Guest(kind) }

// Error carries a stable code and a plain sentence (in Spanish) the screen can show as is.
type Error struct {
	Code string
	Msg  string
	Kind error // domain.ErrInvalid, ErrNotFound, ErrForbidden, ErrConflict
}

func (e *Error) Error() string { return e.Msg }
func (e *Error) Unwrap() error { return e.Kind }

func invalid(code, msg string) error { return &Error{Code: code, Msg: msg, Kind: domain.ErrInvalid} }
func forbidden(code, msg string) error {
	return &Error{Code: code, Msg: msg, Kind: domain.ErrForbidden}
}
func notFound(msg string) error { return &Error{Code: "not_found", Msg: msg, Kind: domain.ErrNotFound} }

// Is reports whether err is an *Error with the code.
func Is(err error, code string) bool {
	var e *Error
	return errors.As(err, &e) && e.Code == code
}

// Profile is what the company knows about a person beyond their role: the kind, the sponsor and the end date.
type Profile struct {
	UserID    string     `json:"user_id"`
	Kind      string     `json:"kind"`
	SponsorID string     `json:"sponsor_id,omitempty"`
	Company   string     `json:"company,omitempty"` // the contractor's or guest's own company
	EndsAt    *time.Time `json:"ends_at,omitempty"`
	NoticeAt  *time.Time `json:"notice_at,omitempty"`  // when the sponsor was told it ends soon
	CleanedAt *time.Time `json:"cleaned_at,omitempty"` // when the sweep closed everything behind the ended access
	UpdatedBy string     `json:"updated_by,omitempty"`
	UpdatedAt time.Time  `json:"updated_at"`
}

// Ended reports whether the access is over at now.
func (p Profile) Ended(now time.Time) bool { return p.EndsAt != nil && !now.Before(*p.EndsAt) }

// DaysLeft is how many whole days are left (0 = ends today, negative = ended); -1 when there is no end date.
func (p Profile) DaysLeft(now time.Time) int {
	if p.EndsAt == nil {
		return -1
	}
	return int(p.EndsAt.Sub(now).Hours() / 24)
}

// Affiliation is a secondary membership: the person works for another department besides their own.
type Affiliation struct {
	UserID    string     `json:"user_id"`
	OfficeID  string     `json:"office_id"`
	Role      string     `json:"role"` // lead | member
	Title     string     `json:"title,omitempty"`
	EndsAt    *time.Time `json:"ends_at,omitempty"`
	CreatedBy string     `json:"created_by,omitempty"`
	CreatedAt time.Time  `json:"created_at"`
}

// Store is the persistence (memory for tests and the demo, Postgres in production).
type Store interface {
	PutProfile(ctx context.Context, org string, p Profile) error
	// GetProfile: ok false = no row (a plain employee).
	GetProfile(ctx context.Context, org, user string) (p Profile, ok bool, err error)
	ListProfiles(ctx context.Context, org string) ([]Profile, error)
	DeleteProfile(ctx context.Context, org, user string) error
	MarkNotice(ctx context.Context, org, user string, at time.Time) error
	MarkCleaned(ctx context.Context, org, user string, at time.Time) error

	PutAffiliation(ctx context.Context, org string, a Affiliation) error
	DeleteAffiliation(ctx context.Context, org, user, office string) error
	ListAffiliations(ctx context.Context, org string) ([]Affiliation, error)
}

// Hooks connect the rules to the rest of the product. Every one is optional (nil = nothing to do).
type Hooks struct {
	// Role is the person's role in the organization ("" = not a member).
	Role func(ctx context.Context, org, user string) (string, error)
	// OfficeExists says whether the office can take members.
	OfficeExists func(ctx context.Context, org, office string) bool
	// MakeViewer gives the person the read-only role (an auditor reads; it never writes).
	MakeViewer func(ctx context.Context, org, user string) error
	// DemoteLeads turns the person's lead roles into plain memberships (a guest cannot lead).
	DemoteLeads func(ctx context.Context, org, user string) error
	// AddToOffice / RemoveFromOffice change the explicit office membership (role lead | member).
	AddToOffice      func(ctx context.Context, org, user, office, role string) error
	RemoveFromOffice func(ctx context.Context, org, user, office string) error
	// PendingFor lists the approvals that wait on the person (ids), read before the offboarding changes who decides.
	PendingFor func(ctx context.Context, org, user string) []string
	// Offboard closes what the end date leaves behind: sessions, the membership, the offices and the teams.
	Offboard func(ctx context.Context, org, user string) error
	// Notify tells a person something (the sponsor): kind "ending" (n = days left) or "ended" (n = approvals that changed
	// hands), about the subject.
	Notify func(ctx context.Context, org, to, subject, kind string, n int)
	// LeadersOf lists who can answer for a person when their sponsor leaves, best first: the leader of the person's
	// department, then the leaders above, then the leader of the leaving sponsor's own department. nil = no reassignment.
	LeadersOf func(ctx context.Context, org, person, leaver string) []string
	// Audit records an event (metadata only).
	Audit func(ctx context.Context, org, actor, action, id string, details map[string]any)
}

// Service holds the rules.
type Service struct {
	Store Store
	Hooks Hooks
	Now   func() time.Time

	mu    sync.Mutex
	cache map[string]cachedProfile
}

type cachedProfile struct {
	p  Profile
	ok bool
	at time.Time
}

// cacheTTL is how long the gate trusts a read. Writes through this service drop it at once; another instance's write is
// seen within this time (an end date is compared with the clock on every request, so it never lags).
const cacheTTL = 10 * time.Second

func (s *Service) now() time.Time {
	if s.Now != nil {
		return s.Now().UTC()
	}
	return time.Now().UTC()
}

func (s *Service) audit(ctx context.Context, org, actor, action, id string, d map[string]any) {
	if s.Hooks.Audit != nil {
		s.Hooks.Audit(ctx, org, actor, action, id, d)
	}
}

func (s *Service) forget(org, user string) {
	s.mu.Lock()
	delete(s.cache, org+"\x00"+user)
	s.mu.Unlock()
}

// Profile returns the profile of a person (an employee with no end date when none was set).
func (s *Service) Profile(ctx context.Context, org, user string) (Profile, error) {
	key := org + "\x00" + user
	s.mu.Lock()
	if c, ok := s.cache[key]; ok && time.Since(c.at) < cacheTTL {
		s.mu.Unlock()
		if !c.ok {
			return Profile{UserID: user, Kind: KindEmployee}, nil
		}
		return c.p, nil
	}
	s.mu.Unlock()
	p, ok, err := s.Store.GetProfile(ctx, org, user)
	if err != nil {
		return Profile{}, err
	}
	s.mu.Lock()
	if s.cache == nil {
		s.cache = map[string]cachedProfile{}
	}
	s.cache[key] = cachedProfile{p: p, ok: ok, at: time.Now()}
	s.mu.Unlock()
	if !ok {
		return Profile{UserID: user, Kind: KindEmployee}, nil
	}
	return p, nil
}

// KindOf is the kind of a person ("" and unknown read as employee). An error fails closed in the callers.
func (s *Service) KindOf(ctx context.Context, org, user string) (string, error) {
	p, err := s.Profile(ctx, org, user)
	if err != nil {
		return "", err
	}
	return p.Kind, nil
}

// Check is the auth.AccessGate: it closes the access of a person whose end date passed, at the instant it passes.
func (s *Service) Check(ctx context.Context, org, user string) error {
	p, err := s.Profile(ctx, org, user)
	if err != nil {
		return err // fail closed: a profile that cannot be read does not become "no end date"
	}
	if p.Ended(s.now()) {
		return auth.ErrAccessEnded
	}
	return nil
}

// Input is what the administrator of the platform sets about a person.
type Input struct {
	UserID    string
	Kind      string
	SponsorID string
	Company   string
	EndsAt    *time.Time
}

// Set records the kind, the sponsor and the end date of a person. A non-employee needs both a sponsor (an active
// internal person other than themself) and an end date within MaxDays; an owner or an administrator is always an
// employee; a guest loses every lead role at once. Setting a new end date on an ended person gives the access back (their
// offices and teams are given again on purpose: the sweep took them out).
func (s *Service) Set(ctx context.Context, org, by string, in Input) (Profile, error) {
	return s.set(ctx, org, by, in, "", false)
}

// Provision records the kind of a person who is ABOUT to join (an accepted invitation), before their membership exists, with the
// role they will have: the same rules as Set, and the gate already knows them on their first request. It does not touch the
// roles or the offices (the person has none yet; an auditor is born read-only in the membership itself).
func (s *Service) Provision(ctx context.Context, org, by string, in Input, role string) (Profile, error) {
	return s.set(ctx, org, by, in, role, true)
}

// CheckSponsorFor says in a sentence why somebody cannot be a sponsor ("" = they can): the invitation asks it before it is created.
func (s *Service) CheckSponsorFor(ctx context.Context, org, sponsor string) string {
	if err := s.checkSponsor(ctx, org, sponsor); err != nil {
		var e *Error
		if errors.As(err, &e) {
			return e.Msg
		}
		return "No se pudo comprobar a esa persona."
	}
	return ""
}

func (s *Service) set(ctx context.Context, org, by string, in Input, knownRole string, provisioning bool) (Profile, error) {
	in.UserID, in.SponsorID, in.Company = strings.TrimSpace(in.UserID), strings.TrimSpace(in.SponsorID), strings.TrimSpace(in.Company)
	if in.Kind == "" {
		in.Kind = KindEmployee
	}
	if !KindValid(in.Kind) {
		return Profile{}, invalid("kind_invalid", "Elige si la persona es empleada, contratista, externa o auditora.")
	}
	if len([]rune(in.Company)) > 160 {
		return Profile{}, invalid("company_long", "El nombre de la empresa es demasiado largo.")
	}
	if in.UserID == "" {
		return Profile{}, invalid("user_required", "Falta indicar la persona.")
	}
	role := knownRole
	if s.Hooks.Role != nil && !provisioning {
		r, err := s.Hooks.Role(ctx, org, in.UserID)
		if err != nil {
			return Profile{}, err
		}
		if r == "" {
			return Profile{}, notFound("Esa persona no es parte de la empresa.")
		}
		role = r
	}
	now := s.now()
	p := Profile{UserID: in.UserID, Kind: in.Kind, Company: in.Company, UpdatedBy: by, UpdatedAt: now}
	if in.Kind == KindEmployee {
		// an employee may have a fixed term (a fixed-term contract) but needs no sponsor
		if in.EndsAt != nil {
			if !in.EndsAt.After(now) {
				return Profile{}, invalid("end_past", "La fecha de fin tiene que ser futura.")
			}
			e := in.EndsAt.UTC()
			p.EndsAt = &e
		}
		p.SponsorID, p.Company = "", ""
	} else {
		if role == string(auth.RoleOwner) || role == string(auth.RoleAdmin) {
			return Profile{}, forbidden("admin_not_guest", "Una persona dueña o administradora de la plataforma no puede ser contratista, externa ni auditora.")
		}
		if in.SponsorID == "" {
			return Profile{}, invalid("sponsor_required", "Indica quién responde por esta persona dentro de la empresa.")
		}
		if in.SponsorID == in.UserID {
			return Profile{}, invalid("sponsor_self", "Quien responde por la persona no puede ser ella misma.")
		}
		if err := s.checkSponsor(ctx, org, in.SponsorID); err != nil {
			return Profile{}, err
		}
		if in.EndsAt == nil {
			return Profile{}, invalid("end_required", "Indica hasta cuándo tiene acceso.")
		}
		if !in.EndsAt.After(now) {
			return Profile{}, invalid("end_past", "La fecha de fin tiene que ser futura.")
		}
		if in.EndsAt.After(now.AddDate(0, 0, MaxDays)) {
			return Profile{}, invalid("end_far", fmt.Sprintf("El acceso puede durar como máximo %d días; se renueva a propósito.", MaxDays))
		}
		e := in.EndsAt.UTC()
		p.EndsAt, p.SponsorID = &e, in.SponsorID
	}
	if err := s.Store.PutProfile(ctx, org, p); err != nil { // a new row clears notice_at and cleaned_at
		return Profile{}, err
	}
	s.forget(org, in.UserID)
	if provisioning {
		d := map[string]any{"user": in.UserID, "kind": in.Kind, "sponsor": p.SponsorID, "via": "invitation"}
		if p.EndsAt != nil {
			d["ends_at"] = p.EndsAt.Format(time.RFC3339)
		}
		s.audit(ctx, org, by, "member.kind_set", in.UserID, d)
		return p, nil
	}
	if Guest(in.Kind) && s.Hooks.DemoteLeads != nil {
		if err := s.Hooks.DemoteLeads(ctx, org, in.UserID); err != nil {
			return p, err
		}
	}
	if in.Kind == KindAuditor && s.Hooks.MakeViewer != nil {
		if err := s.Hooks.MakeViewer(ctx, org, in.UserID); err != nil {
			return p, err
		}
	}
	d := map[string]any{"user": in.UserID, "kind": in.Kind, "sponsor": p.SponsorID}
	if p.EndsAt != nil {
		d["ends_at"] = p.EndsAt.Format(time.RFC3339)
	}
	s.audit(ctx, org, by, "member.kind_set", in.UserID, d)
	return p, nil
}

// checkSponsor: the sponsor is an internal person (an employee, never a guest or a contractor) whose access is alive.
func (s *Service) checkSponsor(ctx context.Context, org, sponsor string) error {
	if s.Hooks.Role != nil {
		r, err := s.Hooks.Role(ctx, org, sponsor)
		if err != nil {
			return err
		}
		if r == "" {
			return invalid("sponsor_unknown", "Quien responde por la persona tiene que ser parte de la empresa.")
		}
	}
	sp, err := s.Profile(ctx, org, sponsor)
	if err != nil {
		return err
	}
	if sp.Kind != KindEmployee || sp.Ended(s.now()) {
		return invalid("sponsor_internal", "Quien responde por la persona tiene que ser un empleado de la empresa.")
	}
	return nil
}

// Remove drops the profile of a person (they read as an employee with no end date again).
func (s *Service) Remove(ctx context.Context, org, by, user string) error {
	if err := s.Store.DeleteProfile(ctx, org, user); err != nil {
		return err
	}
	s.forget(org, user)
	s.audit(ctx, org, by, "member.kind_removed", user, map[string]any{"user": user})
	return nil
}

// List returns the profiles of the organization (people that are not plain employees, and employees with a term).
func (s *Service) List(ctx context.Context, org string) ([]Profile, error) {
	return s.Store.ListProfiles(ctx, org)
}

// SponsoredBy lists the people a sponsor answers for.
func (s *Service) SponsoredBy(ctx context.Context, org, sponsor string) ([]Profile, error) {
	all, err := s.Store.ListProfiles(ctx, org)
	if err != nil {
		return nil, err
	}
	var out []Profile
	for _, p := range all {
		if p.SponsorID == sponsor {
			out = append(out, p)
		}
	}
	return out, nil
}

// Extend gives the person more time (their sponsor or the administrator, before or after the end): it is a new end date
// within MaxDays. An ended person is brought back; their offices and teams are given again on purpose.
func (s *Service) Extend(ctx context.Context, org, by, user string, until time.Time) (Profile, error) {
	p, ok, err := s.Store.GetProfile(ctx, org, user)
	if err != nil {
		return Profile{}, err
	}
	if !ok {
		return Profile{}, notFound("Esa persona no tiene fecha de fin.")
	}
	return s.Set(ctx, org, by, Input{UserID: user, Kind: p.Kind, SponsorID: p.SponsorID, Company: p.Company, EndsAt: &until})
}

// ---- secondary memberships (matrix) ----

// Secondary gives a person a secondary membership of an office: the explicit office membership, with the role and an
// optional end date. The primary department is not touched, and the person gets nothing but this office. A guest
// cannot lead; a person cannot have a secondary membership in an office they already belong to as primary: callers
// pass primary (the office of their placement, "" when unknown) so the two are never the same row.
func (s *Service) Secondary(ctx context.Context, org, by string, a Affiliation, primary string) (Affiliation, error) {
	a.Title = strings.TrimSpace(a.Title)
	if a.UserID == "" || a.OfficeID == "" {
		return Affiliation{}, invalid("affiliation_required", "Indica la persona y el departamento.")
	}
	if a.Role == "" {
		a.Role = "member"
	}
	if a.Role != "member" && a.Role != "lead" {
		return Affiliation{}, invalid("role_invalid", "El cargo en el departamento es responsable o miembro.")
	}
	if len([]rune(a.Title)) > MaxTitle {
		return Affiliation{}, invalid("title_long", "El cargo es demasiado largo.")
	}
	if primary != "" && primary == a.OfficeID {
		return Affiliation{}, invalid("affiliation_primary", "Ese es el departamento principal de la persona: la pertenencia secundaria es para otro.")
	}
	if a.OfficeID == "general" {
		return Affiliation{}, invalid("affiliation_general", "General es de toda la empresa: no hace falta una pertenencia.")
	}
	if s.Hooks.OfficeExists != nil && !s.Hooks.OfficeExists(ctx, org, a.OfficeID) {
		return Affiliation{}, notFound("Ese departamento no existe.")
	}
	kind, err := s.KindOf(ctx, org, a.UserID)
	if err != nil {
		return Affiliation{}, err
	}
	if a.Role == "lead" && !MayLead(kind) {
		return Affiliation{}, forbidden("guest_cannot_lead", "Una persona externa o auditora no puede ser responsable de un departamento.")
	}
	now := s.now()
	if a.EndsAt != nil {
		if !a.EndsAt.After(now) {
			return Affiliation{}, invalid("end_past", "La fecha de fin tiene que ser futura.")
		}
		e := a.EndsAt.UTC()
		a.EndsAt = &e
		// a person's own end date also ends the secondary membership: it cannot outlive them
		if p, ok, err := s.Store.GetProfile(ctx, org, a.UserID); err == nil && ok && p.EndsAt != nil && a.EndsAt.After(*p.EndsAt) {
			a.EndsAt = p.EndsAt
		}
	}
	a.CreatedBy, a.CreatedAt = by, now
	if s.Hooks.AddToOffice != nil {
		if err := s.Hooks.AddToOffice(ctx, org, a.UserID, a.OfficeID, a.Role); err != nil {
			return Affiliation{}, err
		}
	}
	if err := s.Store.PutAffiliation(ctx, org, a); err != nil {
		return Affiliation{}, err
	}
	s.audit(ctx, org, by, "member.secondary_set", a.UserID, map[string]any{"office": a.OfficeID, "role": a.Role})
	return a, nil
}

// EndSecondary takes the person out of the secondary office.
func (s *Service) EndSecondary(ctx context.Context, org, by, user, office string) error {
	if s.Hooks.RemoveFromOffice != nil {
		if err := s.Hooks.RemoveFromOffice(ctx, org, user, office); err != nil {
			return err
		}
	}
	if err := s.Store.DeleteAffiliation(ctx, org, user, office); err != nil {
		return err
	}
	s.audit(ctx, org, by, "member.secondary_ended", user, map[string]any{"office": office})
	return nil
}

// Affiliations lists the secondary memberships of a person ("" = everybody).
func (s *Service) Affiliations(ctx context.Context, org, user string) ([]Affiliation, error) {
	all, err := s.Store.ListAffiliations(ctx, org)
	if err != nil {
		return nil, err
	}
	if user == "" {
		return all, nil
	}
	var out []Affiliation
	for _, a := range all {
		if a.UserID == user {
			out = append(out, a)
		}
	}
	return out, nil
}

// ---- the sweep ----

// SweepResult counts what a sweep did.
type SweepResult struct {
	Ended, Warned, Secondaries, Reassigned int
	// SponsorsMoved counts the people whose sponsor left and now answer to the leader of their department.
	SponsorsMoved int
}

// Sweep closes what end dates left open: it tells the sponsor of an access that ends within NoticeDays, cleans up behind
// every access whose date passed (sessions, membership, offices, teams; the approvals that waited on the person now go
// to whoever the rules name, and the sponsor is told how many) and ends the secondary memberships that reached
// their date. It is idempotent: an access already cleaned is not touched again, one whose cleaning failed is retried.
func (s *Service) Sweep(ctx context.Context, org string) (SweepResult, error) {
	var res SweepResult
	now := s.now()
	var firstErr error
	// first, whoever answers for someone and left: the sponsorship goes to the leader of the department, so the notices
	// below reach a person who is still here
	moved, err := s.reassignSponsors(ctx, org)
	res.SponsorsMoved = moved
	if err != nil {
		firstErr = err
	}
	all, err := s.Store.ListProfiles(ctx, org)
	if err != nil {
		return res, err
	}
	for _, p := range all {
		if p.EndsAt == nil {
			continue
		}
		switch {
		case p.Ended(now):
			if p.CleanedAt != nil {
				continue
			}
			s.forget(org, p.UserID)
			n, err := s.offboard(ctx, org, p)
			if err != nil {
				if firstErr == nil {
					firstErr = err
				}
				continue
			}
			res.Ended++
			res.Reassigned += n
		case p.NoticeAt == nil && p.DaysLeft(now) < NoticeDays && p.SponsorID != "":
			if s.Hooks.Notify != nil {
				s.Hooks.Notify(ctx, org, p.SponsorID, p.UserID, "ending", max(p.DaysLeft(now), 0))
			}
			if err := s.Store.MarkNotice(ctx, org, p.UserID, now); err == nil {
				res.Warned++
			}
		}
	}
	affs, err := s.Store.ListAffiliations(ctx, org)
	if err != nil {
		return res, err
	}
	for _, a := range affs {
		if a.EndsAt == nil || now.Before(*a.EndsAt) {
			continue
		}
		if err := s.EndSecondary(ctx, org, "system", a.UserID, a.OfficeID); err != nil {
			if firstErr == nil {
				firstErr = err
			}
			continue
		}
		res.Secondaries++
	}
	return res, firstErr
}

// reassignSponsors moves every sponsored person whose sponsor is no longer in the company (or whose own access ended)
// to the leader of their department, with an audit event. A person with no one to take it stays as is and is retried on
// the next sweep. It never touches a person whose own access already ended.
func (s *Service) reassignSponsors(ctx context.Context, org string) (int, error) {
	if s.Hooks.Role == nil || s.Hooks.LeadersOf == nil {
		return 0, nil
	}
	all, err := s.Store.ListProfiles(ctx, org)
	if err != nil {
		return 0, err
	}
	now := s.now()
	gone := map[string]bool{} // sponsor -> has left
	n := 0
	var firstErr error
	for _, p := range all {
		if p.SponsorID == "" || p.Ended(now) {
			continue
		}
		left, seen := gone[p.SponsorID]
		if !seen {
			r, err := s.Hooks.Role(ctx, org, p.SponsorID)
			if err != nil {
				if firstErr == nil {
					firstErr = err
				}
				continue
			}
			sp, err := s.Profile(ctx, org, p.SponsorID)
			if err != nil {
				if firstErr == nil {
					firstErr = err
				}
				continue
			}
			left = r == "" || sp.Ended(now)
			gone[p.SponsorID] = left
		}
		if !left {
			continue
		}
		for _, cand := range s.Hooks.LeadersOf(ctx, org, p.UserID, p.SponsorID) {
			if cand == "" || cand == p.UserID || cand == p.SponsorID || s.checkSponsor(ctx, org, cand) != nil {
				continue
			}
			old := p.SponsorID
			np := p
			np.SponsorID, np.UpdatedBy, np.UpdatedAt = cand, "system", now
			if err := s.Store.PutProfile(ctx, org, np); err != nil {
				if firstErr == nil {
					firstErr = err
				}
				break
			}
			s.forget(org, p.UserID)
			s.audit(ctx, org, "system", "member.sponsor_reassigned", p.UserID, map[string]any{"user": p.UserID, "from": old, "to": cand})
			if s.Hooks.Notify != nil {
				s.Hooks.Notify(ctx, org, cand, p.UserID, "sponsor_assigned", 0)
			}
			n++
			break
		}
	}
	return n, firstErr
}

// offboard cleans up behind one ended access and tells the sponsor. Returns how many approvals changed hands.
func (s *Service) offboard(ctx context.Context, org string, p Profile) (int, error) {
	var pending []string
	if s.Hooks.PendingFor != nil {
		pending = s.Hooks.PendingFor(ctx, org, p.UserID)
	}
	if s.Hooks.Offboard != nil {
		if err := s.Hooks.Offboard(ctx, org, p.UserID); err != nil {
			return 0, err
		}
	}
	// their secondary memberships go with them
	affs, _ := s.Store.ListAffiliations(ctx, org)
	for _, a := range affs {
		if a.UserID == p.UserID {
			_ = s.Store.DeleteAffiliation(ctx, org, p.UserID, a.OfficeID)
		}
	}
	if err := s.Store.MarkCleaned(ctx, org, p.UserID, s.now()); err != nil {
		return 0, err
	}
	slices.Sort(pending)
	s.audit(ctx, org, "system", "member.access_ended", p.UserID, map[string]any{"user": p.UserID, "kind": p.Kind, "sponsor": p.SponsorID, "approvals_reassigned": len(pending)})
	if s.Hooks.Notify != nil && p.SponsorID != "" {
		s.Hooks.Notify(ctx, org, p.SponsorID, p.UserID, "ended", len(pending))
	}
	return len(pending), nil
}
