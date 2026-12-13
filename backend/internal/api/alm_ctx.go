package api

import (
	"context"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
)

// ALMReader is the context in which a batch evaluation running in the background reads the configuration of the agent
// (its history sources need to know who is asking): the person who started it, with the role they had. The requests of
// the batch themselves are submitted in the plain background context, as the employee test does.
func ALMReader(parent, base context.Context) context.Context {
	if p, ok := auth.PrincipalFrom(parent); ok {
		base = auth.WithPrincipal(base, p)
	}
	if r := application.ActorRoleFrom(parent, ""); r != "" {
		base = application.WithActorRole(base, r)
	}
	return base
}
