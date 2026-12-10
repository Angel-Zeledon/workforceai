package main

import (
	"context"
	"crypto/rand"
	"log/slog"
	"os"
	"strings"
	"time"

	"aiworkforce/backend/internal/application"
	"aiworkforce/backend/internal/auth"
	"aiworkforce/backend/internal/byok"
	"aiworkforce/backend/internal/channels"
	"aiworkforce/backend/internal/dataguard"
	"aiworkforce/backend/internal/extagents"
	"aiworkforce/backend/internal/holding"
	"aiworkforce/backend/internal/infrastructure/postgres"
	"aiworkforce/backend/internal/infrastructure/runtime"
	"aiworkforce/backend/internal/legalhold"
	"aiworkforce/backend/internal/objstore"
	"aiworkforce/backend/internal/offices"
	"aiworkforce/backend/internal/vault"
)

// dataProtect groups what Ola C/D adds around the company's data: where it may go (dataguard), who holds its keys (byok), the
// groups of companies (holding) and the other doors in (channels).
type dataProtect struct {
	guard    *dataguard.Service
	byok     *byok.Manager
	holding  *holding.Service
	channels *channels.Service
}

// wireDataProtect builds them and hooks them into what already exists:
//   - every runtime call carries the company's zero-retention and region rules (the runtime applies them to every candidate);
//   - the company's own key wraps the vault's data keys and seals the drive's files;
//   - the holding's floor (zero retention, regions) binds its companies' rules.
//
// Without Postgres the stores are in memory, so nothing survives a restart (the demo).
func wireDataProtect(log *slog.Logger, pg *postgres.Store, store application.Store, authStore auth.Store, officesSvc *offices.Service,
	extAgents *extagents.Service, rt *runtime.Client, v *vault.Vault, orgID string) *dataProtect {

	var gst dataguard.Store = dataguard.NewMemStore()
	var bst byok.Store = byok.NewMemStore()
	var hst holding.Store = holding.NewMemStore()
	var cst channels.Store = channels.NewMemStore()
	if pg != nil {
		gst, bst, hst, cst = pg.DataGuard(), pg.BYOK(), pg.Holdings(), pg.Channels()
	}
	dp := &dataProtect{}
	dp.guard = &dataguard.Service{Store: gst, Offices: officesSvc}
	rt.WithDataGuard(func(ctx context.Context) map[string]any {
		return dp.guard.RuntimeFields(ctx, application.OrgFrom(ctx, orgID), application.RequestOfficeFrom(ctx))
	})

	// The company's own key. "local" keeps keys in this process's memory: only for demos and tests (BYOK_LOCAL_KMS=on); a real
	// key service (AWS KMS, Google Cloud KMS, Azure Key Vault) is a new entry of this map implementing byok.KMS.
	dp.byok = &byok.Manager{Store: bst, KMS: map[string]byok.KMS{}}
	if envOn("BYOK_LOCAL_KMS") {
		log.Warn("BYOK_LOCAL_KMS is on: customer keys live in this process's memory (demo only)")
		dp.byok.KMS["local"] = byok.NewLocalKMS()
	}
	if v != nil {
		v.Org = dp.byok
	}
	if driveSeal != nil {
		driveSeal.M = dp.byok
	}

	dp.holding = &holding.Service{Store: hst, Users: userDirectory{authStore}, Figures: companyFigures{store: store, authStore: authStore, guard: dp.guard,
		byok: dp.byok, holds: legalHolds(pg), ext: extAgents}}
	dp.guard.Floor = func(ctx context.Context, org string) (bool, []string, error) {
		p, err := dp.holding.FloorFor(ctx, org)
		return p.ZeroRetention, p.DataRegions, err
	}

	key := []byte(strings.TrimSpace(os.Getenv("CHANNEL_SIGNING_KEY")))
	if len(key) < 32 {
		key = make([]byte, 32) // a per-process key: widget sessions do not survive a restart or span several instances
		_, _ = rand.Read(key)
		log.Info("CHANNEL_SIGNING_KEY not set (32+ chars): widget sessions use a key of this process only")
	}
	dp.channels = &channels.Service{Store: cst, InboundDomain: strings.TrimSpace(os.Getenv("CHANNEL_INBOUND_DOMAIN")), SigningKey: key}
	return dp
}

// driveSeal is the object store the drive writes to: it seals the files of the companies that have their own key and passes the
// others through untouched. The drive is built before the key manager exists, so the manager is attached later (wireDataProtect);
// until then nothing is sealed, and nothing can have a key yet.
var driveSeal *byok.EncryptedStore

func sealedObjects(o objstore.Store) objstore.Store {
	driveSeal = &byok.EncryptedStore{Inner: o}
	return driveSeal
}

// embeddingsBlocked is the check docindex makes before sending text to an embeddings provider.
func (dp *dataProtect) embeddingsBlocked(ctx context.Context, org, provider string) bool {
	return dp != nil && dp.guard != nil && dp.guard.Block(ctx, org, provider) != ""
}

func legalHolds(pg *postgres.Store) *legalhold.Service {
	if pg == nil {
		return nil
	}
	lh := &legalhold.PgStore{DB: pg}
	return &legalhold.Service{Store: lh, Expand: lh, Resolver: lh}
}

type userDirectory struct{ s auth.Store }

func (u userDirectory) UserIDByEmail(ctx context.Context, email string) (string, bool, error) {
	if u.s == nil {
		return "", false, nil
	}
	usr, err := u.s.UserByEmail(ctx, email)
	if err != nil {
		if err == auth.ErrNotFound {
			return "", false, nil
		}
		return "", false, err
	}
	return usr.ID, true, nil
}

// companyFigures reads the counters of one company for the holding's direction. Counters only: no name of a person, no file, no
// message, no memory.
type companyFigures struct {
	store     application.Store
	authStore auth.Store
	guard     *dataguard.Service
	byok      *byok.Manager
	holds     *legalhold.Service
	ext       *extagents.Service
}

func (c companyFigures) Company(ctx context.Context, org string) (holding.CompanyFigures, error) {
	f := holding.CompanyFigures{OrgID: org, Name: org}
	if c.authStore != nil {
		if n, err := c.authStore.OrgName(ctx, org); err == nil && n != "" {
			f.Name = n
		}
	}
	octx := application.WithOrg(ctx, org)
	agents, err := c.store.ListAgents(octx, org)
	if err != nil {
		return f, err
	}
	f.Agents = len(agents)
	now := time.Now().UTC()
	start := time.Date(now.Year(), now.Month(), 1, 0, 0, 0, 0, time.UTC)
	if us, err := c.store.ListUsage(octx, org); err == nil {
		for _, u := range us {
			if !u.TS.Before(start) {
				f.MonthSpendUSD += u.CostUSD
			}
		}
	} else {
		return f, err
	}
	if rs, err := c.store.ListRequests(octx, org); err == nil {
		for _, r := range rs {
			if !r.CreatedAt.Before(start) {
				f.Tasks++
			}
		}
	}
	if c.holds != nil {
		if hs, err := c.holds.List(octx, org, true); err == nil {
			f.LegalHolds = len(hs)
		}
	}
	if c.ext != nil {
		if xs, err := c.ext.List(octx, org); err == nil {
			f.ExternalAgents = len(xs)
		}
	}
	o, err := c.guard.GetOrg(octx, org)
	if err != nil {
		return f, err
	}
	f.ZeroRetention = c.guard.Effective(octx, org, "").ZeroRetentionRequired
	f.HomeRegion = o.HomeRegion
	f.OwnKey = c.byok.Enabled(octx, org)
	return f, nil
}
