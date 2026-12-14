package main

import (
	"context"
	"log/slog"
	"sync"
	"time"

	"aiworkforce/backend/internal/agenthistory"
	"aiworkforce/backend/internal/api"
	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/promotion"
)

// envCacheTTL is how long the pointer of an environment is remembered: a chat turn reads it for every agent in the
// office, and a promotion shows in live traffic within this time. The versions themselves never change.
const envCacheTTL = 2 * time.Second

type envKey struct{ org, agent, env string }

type envPtr struct {
	version int
	has     bool
	at      time.Time
}

// wireEnvironments makes the environments real: live traffic runs the production snapshot of each agent that has one
// (application.EnvPinner) and the Tool Gateway reaches the connections of the environment the call runs in
// (gateway.EnvBindings). An agent with no production pointer and no binding works as before.
func wireEnvironments(log *slog.Logger, orch *application.Orchestrator, deps api.Deps, ps promotion.Store) {
	var mu sync.Mutex
	ptrs := map[envKey]envPtr{}
	pointer := func(ctx context.Context, org, agent, env string) (envPtr, error) {
		k := envKey{org, agent, env}
		mu.Lock()
		c, ok := ptrs[k]
		mu.Unlock()
		if ok && time.Since(c.at) < envCacheTTL {
			return c, nil
		}
		l, err := ps.Pointers(ctx, org, agent)
		if err != nil {
			return envPtr{}, err
		}
		c = envPtr{at: time.Now()}
		for _, p := range l {
			if p.Env == env {
				c.version, c.has = p.Version, true
			}
		}
		mu.Lock()
		if len(ptrs) > 20000 {
			ptrs = map[envKey]envPtr{}
		}
		ptrs[k] = c
		mu.Unlock()
		return c, nil
	}
	orch.SetEnvPinner(func(ctx context.Context, org, agentID, env string) (*application.EnvPin, error) {
		p, err := pointer(ctx, org, agentID, env)
		if err != nil || !p.has {
			return nil, err
		}
		v, err := deps.History.Store.Get(ctx, org, agentID, p.version)
		if err != nil {
			return nil, err
		}
		return pinOf(v), nil
	})
	if deps.Gateway != nil {
		deps.Gateway.EnvBindings = func(ctx context.Context, org, agentID string) (map[string]map[string]string, bool, error) {
			bs, err := ps.Bindings(ctx, org, agentID)
			if err != nil {
				return nil, false, err
			}
			out := map[string]map[string]string{promotion.EnvTest: {}, promotion.EnvProduction: {}}
			for _, b := range bs {
				if out[b.Env] != nil {
					out[b.Env][b.Connector] = b.ConnectionID
				}
			}
			prod, err := pointer(ctx, org, agentID, promotion.EnvProduction)
			if err != nil {
				return nil, false, err
			}
			return out, prod.has || len(bs) > 0, nil
		}
		deps.Gateway.RequestEnv = orch.EnvOfRequest
	}
	log.Info("environments: live traffic runs the production snapshot")
}

func pinOf(v agenthistory.Version) *application.EnvPin {
	c := v.Config
	p := &application.EnvPin{Version: v.Version, Name: c.Name, Title: c.Title, Role: c.Role, Tools: c.Tools, Skills: c.Tags,
		Instructions: c.Instructions, Creativity: c.Creativity, Tone: c.Tone,
		CapabilitiesOff: c.CapabilitiesOff, CapabilitiesOn: c.CapabilitiesOn}
	if c.Job != nil {
		p.HasJob, p.Responsibilities = true, c.Job.Responsibilities
	}
	return p
}
