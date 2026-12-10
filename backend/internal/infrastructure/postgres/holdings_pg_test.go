package postgres

import (
	"context"
	"testing"

	"aiworkforce/backend/internal/holding/holdingtest"
)

// Integration test of migration 1281: the same contract as the memory store.
func TestHoldingsPostgres(t *testing.T) {
	env := testStore(t)
	ctx := context.Background()
	users := [3]string{"u-h1", "u-h2", "u-h3"}
	orgs := [3]string{"org-h1", "org-h2", "org-h3"}
	for i, u := range users {
		if _, err := env.Pool().Exec(ctx, `INSERT INTO users (id, email, name, password_hash) VALUES ($1,$2,$3,'x')`, u, u+"@x.com", u); err != nil {
			t.Fatal(err)
		}
		seedOrg(t, env.Store, orgs[i])
	}
	holdingtest.Run(t, env.Store.Holdings(), users, orgs)

}
