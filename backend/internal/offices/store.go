package offices

import (
	"context"
	"time"
)

// Store persists offices, memberships, agent access and notes. Every method is scoped to one organization
// (Row-Level Security in Postgres). The 3D layout of each office lives with the other layouts (internal/rewards).
type Store interface {
	ListOffices(ctx context.Context, org string) ([]OfficeRow, error)
	PutOffice(ctx context.Context, org string, o OfficeRow) error
	DeleteOffice(ctx context.Context, org, id string) error // also its members

	ListMembers(ctx context.Context, org string) ([]MemberRow, error)
	PutMember(ctx context.Context, org string, m MemberRow) error
	DeleteMember(ctx context.Context, org, office, user string) error

	ListAgentAccess(ctx context.Context, org string) ([]AgentAccess, error)
	PutAgentAccess(ctx context.Context, org string, a AgentAccess) error
	DeleteAgentAccess(ctx context.Context, org, agentID string) error

	// Extra offices of the agents (migration 832). Put is an upsert; Delete of a missing row is not an error.
	ListAgentOffices(ctx context.Context, org string) ([]AgentOffice, error)
	PutAgentOffice(ctx context.Context, org string, a AgentOffice) error
	DeleteAgentOffice(ctx context.Context, org, agentID, officeID string) error

	// Who answers for each agent (migration 920). Put is an upsert; Delete of a missing row is not an error.
	ListResponsible(ctx context.Context, org string) ([]Responsible, error)
	PutResponsible(ctx context.Context, org string, r Responsible) error
	DeleteResponsible(ctx context.Context, org, agentID string) error

	ListNotes(ctx context.Context, org, scope, ref string) ([]Note, error) // scope "" = every scope; ref "" = every owner
	PutNote(ctx context.Context, org string, n Note) error
	DeleteNote(ctx context.Context, org, id, by string) error // soft: hidden from every list
	// UpdateNote corrects the text of a note (migration 841); a missing or deleted note is ErrNotFound.
	UpdateNote(ctx context.Context, org, id, text string, at time.Time) error
	// MoveNotes gives the notes of an office (scope office) to another one and returns how many moved (reorganisations).
	MoveNotes(ctx context.Context, org, from, to string) (int, error)
	// DeletePersonNotes soft-deletes every personal note of a person and returns how many.
	DeletePersonNotes(ctx context.Context, org, user, by string) (int, error)
	// PersonMemoryOn says whether the agents may remember things about the person (default: yes).
	PersonMemoryOn(ctx context.Context, org, user string) (bool, error)
	SetPersonMemory(ctx context.Context, org, user string, on bool) error
}
