package api

import (
	"context"
	"errors"
	"fmt"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/connections"
	"aiworkforce/backend/internal/domain"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/promotion"
)

// The adapters that connect the evaluation center and the environments (internal/evalcenter, internal/promotion) with the
// configuration history, the department tree and the connections. The server builds them from Deps (cmd/server/alm.go).

// ALMVersions is promotion.Versions over the configuration history of the agents.
func ALMVersions(h *agenthistory.Service) promotion.Versions { return almVersions{h: h} }

type almVersions struct{ h *agenthistory.Service }

func almInfo(v agenthistory.Version) promotion.VersionInfo {
	author := ""
	if v.ActorKind == agenthistory.ActorPerson {
		author = v.Actor
	}
	return promotion.VersionInfo{Version: v.Version, Hash: agenthistory.Hash(v.Config), Author: author}
}

// Current writes a version when the live configuration has none yet (the history hook records changes right after the
// request, so this is rare) and returns the newest one together with the fingerprint of the live configuration.
func (a almVersions) Current(ctx context.Context, org, agentID, actor string) (promotion.VersionInfo, error) {
	cfg, err := a.h.Capture(ctx, org, agentID)
	if err != nil {
		return promotion.VersionInfo{}, err
	}
	hash := agenthistory.Hash(cfg)
	last, had, err := a.h.Store.Last(ctx, org, agentID)
	if err != nil {
		return promotion.VersionInfo{}, err
	}
	if !had || agenthistory.Hash(last.Config) != hash {
		v, _, err := a.h.Record(ctx, org, agentID, agenthistory.Cause{Actor: actor, Source: "alm.snapshot"})
		if err != nil {
			return promotion.VersionInfo{}, err
		}
		last = v
	}
	info := almInfo(last)
	info.Hash = hash
	return info, nil
}

func (a almVersions) Live(ctx context.Context, org, agentID string) (string, error) {
	cfg, err := a.h.Capture(ctx, org, agentID)
	if err != nil {
		return "", err
	}
	return agenthistory.Hash(cfg), nil
}

func (a almVersions) Get(ctx context.Context, org, agentID string, n int) (promotion.VersionInfo, error) {
	v, err := a.h.Store.Get(ctx, org, agentID, n)
	if err != nil {
		return promotion.VersionInfo{}, err
	}
	return almInfo(v), nil
}

func (a almVersions) Diff(ctx context.Context, org, agentID string, from, to int) ([]promotion.Change, error) {
	t, err := a.h.Store.Get(ctx, org, agentID, to)
	if err != nil {
		return nil, err
	}
	var f agenthistory.Config
	if from > 0 {
		fv, err := a.h.Store.Get(ctx, org, agentID, from)
		if err != nil {
			return nil, err
		}
		f = fv.Config
	}
	out := []promotion.Change{}
	for _, c := range agenthistory.Diff(f, t.Config) {
		out = append(out, promotion.Change{Field: c.Field, From: c.From, To: c.To, Secret: c.Secret})
	}
	return out, nil
}

// officeChain is the office, the ones above it and General last.
func officeChain(m *offices.Model, office string) []string {
	if office == "" {
		office = offices.GeneralID
	}
	chain := []string{office}
	if m != nil {
		chain = append(chain, m.Ancestors(office)...)
	}
	if office != offices.GeneralID {
		chain = append(chain, offices.GeneralID)
	}
	return chain
}

// ALMScope says where an agent sits in the department tree: its office and the chain above it.
func ALMScope(d Deps) func(ctx context.Context, org, agentID string) (string, []string, error) {
	return func(ctx context.Context, org, agentID string) (string, []string, error) {
		if _, err := d.Store.GetAgent(ctx, org, agentID); err != nil {
			return "", nil, fmt.Errorf("%w: agent not found", domain.ErrNotFound)
		}
		if d.Offices == nil {
			return offices.GeneralID, []string{offices.GeneralID}, nil
		}
		m, err := d.Offices.Model(ctx, org)
		if err != nil {
			return "", nil, err
		}
		office := m.Agent(agentID).OfficeID
		return office, officeChain(m, office), nil
	}
}

// ALMOfficeChain is the same for an office: it must exist.
func ALMOfficeChain(d Deps) func(ctx context.Context, org, officeID string) ([]string, error) {
	return func(ctx context.Context, org, officeID string) ([]string, error) {
		if officeID == offices.GeneralID {
			return []string{offices.GeneralID}, nil
		}
		if d.Offices == nil {
			return nil, fmt.Errorf("%w: department not found", domain.ErrNotFound)
		}
		m, err := d.Offices.Model(ctx, org)
		if err != nil {
			return nil, err
		}
		if _, ok := m.Office(officeID); !ok {
			return nil, fmt.Errorf("%w: department not found", domain.ErrNotFound)
		}
		return officeChain(m, officeID), nil
	}
}

// ALMConnectionOffice is the department a connection belongs to ("" = the whole company).
func ALMConnectionOffice(d Deps) func(ctx context.Context, org, connectionID string) (string, error) {
	return func(ctx context.Context, org, connectionID string) (string, error) {
		if d.Conns == nil {
			return "", fmt.Errorf("%w: connection not found", domain.ErrNotFound)
		}
		c, err := d.Conns.Store.GetConnection(ctx, org, connectionID)
		if err != nil {
			if errors.Is(err, domain.ErrNotFound) || errors.Is(err, connections.ErrNotFound) {
				return "", fmt.Errorf("%w: connection not found", domain.ErrNotFound)
			}
			return "", err
		}
		return c.OfficeID, nil
	}
}

// Last is the newest recorded version without writing anything: a read of the screen never attributes an unrecorded edit.
func (a almVersions) Last(ctx context.Context, org, agentID string) (promotion.VersionInfo, bool, error) {
	v, had, err := a.h.Store.Last(ctx, org, agentID)
	if err != nil || !had {
		return promotion.VersionInfo{}, false, err
	}
	return almInfo(v), true, nil
}
